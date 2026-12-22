"""HTTP API and, when built, the console's static files."""

import hashlib
import json
import uuid
from collections.abc import Iterator
from functools import lru_cache
from pathlib import PurePath
from typing import Annotated, Any

import httpx
import structlog
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from prometheus_client.core import REGISTRY, GaugeMetricFamily
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.staticfiles import StaticFiles

from vaani import metrics, queries, webhooks
from vaani.audio import UnsupportedAudioError, probe
from vaani.config import get_settings
from vaani.container import Container, build
from vaani.control import get_control, resume
from vaani.crash import CRASH_POINTS
from vaani.limiter import Bucket
from vaani.logs import configure_logging
from vaani.models import Job
from vaani.schemas import (
    LANGUAGES,
    BudgetOut,
    EventOut,
    JobCreated,
    JobDetail,
    JobList,
    JobSummary,
    PauseWindow,
    SystemOut,
)
from vaani.spend import used_seconds
from vaani.states import JobState, Route
from vaani.storage import FileTooLargeError
from vaani.store import create_job, retry_dead_letter
from vaani.worker import dispatch

log = structlog.get_logger()
app = FastAPI(title="vaani-queue", version="0.1.0")
configure_logging(get_settings().log_level)


@lru_cache
def get_container() -> Container:
    return build(get_settings())


def get_session(container: Annotated[Container, Depends(get_container)]) -> Iterator[Session]:
    with container.sessions.begin() as session:
        yield session


ContainerDep = Annotated[Container, Depends(get_container)]
# "function" scope commits before the response is sent, so a 201 always means the row is durable.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]


def mock_only(container: ContainerDep) -> Container:
    if container.settings.real_mode:
        raise HTTPException(404, "Fault injection exists only in mock mode")
    return container


MockDep = Annotated[Container, Depends(mock_only)]


# --- jobs ---


@app.post("/jobs", status_code=201)
def submit_job(
    response: Response,
    container: ContainerDep,
    file: UploadFile,
    language: Annotated[str, Form()] = "unknown",
) -> JobCreated:
    """Accept audio. Answers 201 for a new job and 200 for one that already exists."""
    settings = container.settings
    if language not in LANGUAGES:
        raise HTTPException(
            422, f"Unknown language '{language}'. Use one of: {', '.join(LANGUAGES)}"
        )
    try:
        incoming = container.audio.receive(file.file, settings.max_upload_mb * 1024 * 1024)
    except FileTooLargeError:
        raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB") from None
    try:
        info = probe(incoming.path, settings.batch_max_seconds)
    except UnsupportedAudioError as error:
        container.audio.discard(incoming)
        raise HTTPException(422, str(error)) from None
    container.audio.keep(incoming)

    params = {"language": language, "model": settings.sarvam_model, "mode": "transcribe"}
    canonical = json.dumps({"sha256": incoming.sha256, **params}, sort_keys=True)
    short = info.duration_seconds <= settings.rest_max_seconds
    with container.sessions.begin() as session:
        job, created = create_job(
            session,
            {
                "dedupe_key": hashlib.sha256(canonical.encode()).hexdigest(),
                "content_sha256": incoming.sha256,
                "filename": PurePath(file.filename or "audio").name[:255],
                "mime_type": info.mime_type,
                "size_bytes": incoming.size_bytes,
                "duration_seconds": info.duration_seconds,
                "language": language,
                "route": Route.REST if short else Route.BATCH,
            },
        )
        result = JobCreated.model_validate({**_columns(job), "deduplicated": not created})
    if created:
        dispatch(job.id)
    else:
        response.status_code = 200
    log.info("job_submitted", job_id=str(job.id), created=created)
    return result


def _columns(job: Job) -> dict[str, Any]:
    return {column.key: getattr(job, column.key) for column in Job.__table__.columns}


@app.get("/jobs")
def list_jobs(
    session: SessionDep,
    state: Annotated[list[JobState] | None, Query()] = None,
    route: Route | None = None,
    language: str | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobList:
    states = [str(item) for item in state or []]
    items, total = queries.list_jobs(session, states, route, language, q, limit, offset)
    return JobList(
        items=[JobSummary.model_validate(job) for job in items],
        total=total,
        counts=queries.counts_by_state(session),
    )


def _find(session: Session, job_id: uuid.UUID) -> Job:
    job = session.scalars(select(Job).where(Job.id == job_id)).one_or_none()
    if job is None:
        raise HTTPException(404, "No job has this id")
    return job


@app.get("/jobs/{job_id}")
def get_job(job_id: uuid.UUID, session: SessionDep) -> JobDetail:
    job = _find(session, job_id)
    return JobDetail.model_validate(
        {
            **_columns(job),
            "events": [EventOut.model_validate(e) for e in queries.events_for(session, job_id)],
            "pauses": [PauseWindow.model_validate(p) for p in queries.pauses_during(session, job)],
        }
    )


@app.get("/jobs/{job_id}/audio")
def get_audio(job_id: uuid.UUID, session: SessionDep, container: ContainerDep) -> FileResponse:
    job = _find(session, job_id)
    # nosniff: the bytes come from whoever uploaded them and must only ever be treated as audio.
    return FileResponse(
        container.audio.path_for(job.content_sha256),
        media_type=job.mime_type,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.post("/jobs/{job_id}/retry")
def retry_job(job_id: uuid.UUID, container: ContainerDep) -> JobSummary:
    with container.sessions.begin() as session:
        _find(session, job_id)
        if not retry_dead_letter(session, job_id):
            raise HTTPException(409, "Only a dead-lettered job can be retried")
    dispatch(job_id)
    with container.sessions() as session:
        return JobSummary.model_validate(_find(session, job_id))


# --- webhooks ---


@app.post("/webhooks/sarvam")
def receive_webhook(
    body: webhooks.WebhookBody,
    container: ContainerDep,
    x_sarvam_job_callback_token: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    expected = container.settings.webhook_token.get_secret_value()
    if not webhooks.token_is_valid(x_sarvam_job_callback_token, expected):
        metrics.WEBHOOKS.labels("bad_token").inc()
        raise HTTPException(403, "Invalid callback token")
    with container.sessions.begin() as session:
        outcome, job_id = webhooks.record(session, body)
    metrics.WEBHOOKS.labels(outcome).inc()
    log.info("webhook", outcome=outcome, sarvam_job_id=body.job_id, job_state=body.job_state)
    if job_id is not None:
        dispatch(job_id)
    # Unknown ids get a 200 too. An error would only invite redelivery of something we cannot use.
    return {"outcome": outcome}


# --- system ---


@app.get("/system")
def get_system(session: SessionDep, container: ContainerDep) -> SystemOut:
    settings = container.settings
    control = get_control(session)
    due, oldest = queries.backlog(session)
    try:
        budgets = [BudgetOut.model_validate(container.limiter.budget(b)) for b in Bucket]
    except RedisError:
        budgets = None
    return SystemOut(
        mode="real" if settings.real_mode else "mock",
        paused=control.paused,
        pause_reason=control.reason,
        pause_detail=control.detail,
        paused_at=control.paused_at,
        counts=queries.counts_by_state(session),
        due_now=due,
        oldest_due_seconds=oldest,
        budgets=budgets,
        latency=queries.latency_last_hour(session),
        real_minutes_used=used_seconds(session) / 60,
        real_minutes_cap=settings.max_real_audio_minutes,
        alerts=[PauseWindow.model_validate(alert) for alert in queries.recent_alerts(session)],
    )


@app.post("/system/resume")
def resume_queue(session: SessionDep) -> dict[str, bool]:
    return {"resumed": resume(session)}


# --- fault injection, mock mode only ---


class CrashRequest(BaseModel):
    point: str


def _mock_request(container: Container, method: str, path: str, body: Any = None) -> Any:
    try:
        reply = httpx.request(method, f"{container.settings.mock_base_url}{path}", json=body)
        reply.raise_for_status()
    except httpx.HTTPStatusError as error:
        raise HTTPException(error.response.status_code, error.response.text) from None
    except httpx.HTTPError:
        raise HTTPException(502, "The mock Sarvam server is not answering") from None
    return reply.json()


@app.get("/mock/faults")
def get_faults(container: MockDep) -> dict[str, Any]:
    return {
        "faults": _mock_request(container, "GET", "/__mock/faults"),
        "crash_points": list(CRASH_POINTS),
        "armed": container.crash.armed(),
    }


@app.put("/mock/faults")
def set_faults(container: MockDep, faults: dict[str, Any]) -> Any:
    return _mock_request(container, "PUT", "/__mock/faults", faults)


@app.post("/mock/crash", status_code=202)
def arm_crash(container: MockDep, request: CrashRequest) -> dict[str, str]:
    try:
        container.crash.arm(request.point)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return {"armed": request.point}


# --- health and metrics ---


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """The process is up. Says nothing about its dependencies, so a database blip does not cause a
    restart loop."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz(container: ContainerDep, response: Response) -> dict[str, str]:
    checks = {"postgres": "ok", "redis": "ok"}
    try:
        with container.sessions() as session:
            session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        checks["postgres"] = "down"
    try:
        container.redis.ping()
    except RedisError:
        checks["redis"] = "down"
    if "down" in checks.values():
        response.status_code = 503
    return checks


class _QueueCollector:
    """Queue state is read from PostgreSQL at scrape time, so it survives restarts."""

    def describe(self) -> list[GaugeMetricFamily]:
        return []

    def collect(self) -> Iterator[GaugeMetricFamily]:
        container = get_container()
        jobs = GaugeMetricFamily("vaani_jobs", "Jobs in each state", labels=["state"])
        paused = GaugeMetricFamily("vaani_queue_paused", "1 when the queue is paused")
        try:
            with container.sessions() as session:
                for state, count in queries.counts_by_state(session).items():
                    jobs.add_metric([state], count)
                paused.add_metric([], int(get_control(session).paused))
        except SQLAlchemyError:
            log.warning("metrics_database_unavailable")
            return
        yield jobs
        yield paused


REGISTRY.register(_QueueCollector())


@app.get("/metrics")
def get_metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# --- console ---


class _Console(StaticFiles):
    """Unknown paths return the app, which has its own router."""

    def lookup_path(self, path: str) -> Any:
        full_path, stat = super().lookup_path(path)
        return (full_path, stat) if stat else super().lookup_path("index.html")


console_dir = get_settings().console_dir
if console_dir is not None:
    app.mount("/console", _Console(directory=console_dir, html=True), name="console")

    @app.get("/", include_in_schema=False)
    def open_console() -> RedirectResponse:
        return RedirectResponse("/console/")
