"""Mock Sarvam: the endpoints and response shapes in docs/sarvam-api-notes.md, state in memory."""

import asyncio
import hashlib
import json
import tempfile
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Form, Header, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from mock_sarvam.faults import Faults, happens
from mock_sarvam.transcripts import transcript_for, word_timings
from vaani.audio import UnsupportedAudioError, probe

REST_LIMIT_SECONDS = 30


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.retry_after = retry_after


@dataclass
class RemoteJob:
    id: str
    parameters: dict[str, Any]
    callback: dict[str, str] | None
    will_fail: bool
    state: str = "Accepted"
    created_at: str = field(default_factory=lambda: _now())
    updated_at: str = field(default_factory=lambda: _now())
    file_name: str | None = None
    audio: bytes = b""
    starts: int = 0
    result: dict[str, Any] | None = None
    error: str = ""


@dataclass
class World:
    faults: Faults = field(default_factory=Faults)
    jobs: dict[str, RemoteJob] = field(default_factory=dict)
    calls: Counter[str] = field(default_factory=Counter)
    rest_processed: Counter[str] = field(default_factory=Counter)
    tasks: set["asyncio.Task[None]"] = field(default_factory=set)

    def spawn(self, coroutine: Any) -> None:
        task = asyncio.get_running_loop().create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


world = World()


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    for task in world.tasks:
        task.cancel()


app = FastAPI(title="mock-sarvam", lifespan=_lifespan)


@app.exception_handler(ApiError)
async def _api_error(_: Request, error: ApiError) -> JSONResponse:
    headers = {} if error.retry_after is None else {"Retry-After": f"{error.retry_after:g}"}
    body = {"message": str(error), "code": error.code, "request_id": str(uuid.uuid4())}
    return JSONResponse({"error": body}, error.status, headers)


async def _gate(
    request: Request, api_subscription_key: Annotated[str | None, Header()] = None
) -> None:
    """Faults that apply before any work is done."""
    faults = world.faults
    world.calls[request.url.path.split("/")[-1]] += 1
    if not api_subscription_key:
        raise ApiError(
            403, "invalid_api_key_error", "Invalid or missing authentication credentials"
        )
    if happens(faults.rate_limited):
        raise ApiError(
            429, "rate_limit_exceeded_error", "Rate limit exceeded", faults.retry_after_seconds
        )
    if happens(faults.overloaded):
        raise ApiError(503, "model_overloaded", "The model is overloaded")


async def _wallet() -> None:
    """Only the endpoints that document a 402 return one."""
    if world.faults.no_credits:
        raise ApiError(402, "insufficient_quota_error", "No credits available.")


async def _maybe_slow(endpoint: str) -> None:
    """Runs after the work is done, so a client that times out has still been served."""
    faults = world.faults
    if faults.slow_only in {None, endpoint} and happens(faults.slow):
        await asyncio.sleep(faults.slow_seconds)


def _measure(audio: bytes) -> float:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "audio"
        path.write_bytes(audio)
        return probe(path, max_seconds=7200).duration_seconds


async def _recognise(audio: bytes, language: str, max_seconds: float) -> dict[str, Any]:
    try:
        duration = await asyncio.to_thread(_measure, audio)
    except UnsupportedAudioError:
        raise ApiError(
            400,
            "invalid_request_error",
            "Failed to read the file, please check the audio format.",
        ) from None
    if duration > max_seconds:
        raise ApiError(
            400,
            "invalid_request_error",
            f"Audio duration exceeds the maximum limit of {max_seconds:g} seconds",
        )
    spoken, text = transcript_for(hashlib.sha256(audio).hexdigest(), language, duration)
    result = {
        "request_id": f"mock_{uuid.uuid4()}",
        "transcript": text,
        "language_code": spoken,
        "words": word_timings(text, duration),
    }
    return result | ({"language_probability": 0.9} if language == "unknown" else {})


# --- REST ---


@app.post("/speech-to-text", dependencies=[Depends(_gate), Depends(_wallet)])
async def transcribe(
    file: UploadFile, language_code: Annotated[str, Form()] = "unknown"
) -> dict[str, Any]:
    audio = await file.read()
    result = await _recognise(audio, language_code, REST_LIMIT_SECONDS)
    world.rest_processed[hashlib.sha256(audio).hexdigest()] += 1
    await asyncio.sleep(world.faults.rest_seconds)
    await _maybe_slow("transcribe")
    return result


# --- Batch ---


def _find(job_id: str) -> RemoteJob:
    job = world.jobs.get(job_id)
    if job is None:
        raise ApiError(400, "invalid_request_error", f"Job {job_id} not found")
    return job


def _status(job: RemoteJob) -> dict[str, Any]:
    done, failed = job.state == "Completed", job.state == "Failed"
    details = []
    if done or failed:
        details = [
            {
                "inputs": [{"file_name": job.file_name, "file_id": "0"}],
                "outputs": [{"file_name": "0.json", "file_id": "0.json"}] if done else [],
                "state": "Success" if done else "Internal Server Error",
                "error_message": job.error,
                "exception_name": None,
            }
        ]
    return {
        "job_id": job.id,
        "job_state": job.state,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "total_files": 1 if job.audio else 0,
        "successful_files_count": int(done),
        "failed_files_count": int(failed),
        "storage_container_type": "Local",
        "error_message": job.error,
        "job_details": details,
    }


@app.post(
    "/speech-to-text/job/v1", status_code=202, dependencies=[Depends(_gate), Depends(_wallet)]
)
async def initiate(body: dict[str, Any]) -> dict[str, Any]:
    job = RemoteJob(
        id=f"mock_{uuid.uuid4()}",
        parameters=body.get("job_parameters") or {},
        callback=body.get("callback"),
        will_fail=happens(world.faults.job_fails),
    )
    world.jobs[job.id] = job
    await _maybe_slow("create")
    return {
        "job_id": job.id,
        "storage_container_type": "Local",
        "job_parameters": job.parameters,
        "job_state": job.state,
    }


def _links(request: Request, field_name: str, body: dict[str, Any]) -> dict[str, Any]:
    job = _find(body["job_id"])
    links = {
        name: {"file_url": f"{request.base_url}__storage/{job.id}/{name}", "file_metadata": None}
        for name in body["files"]
    }
    return {
        "job_id": job.id,
        "job_state": job.state,
        field_name: links,
        "storage_container_type": "Local",
    }


@app.post("/speech-to-text/job/v1/upload-files", dependencies=[Depends(_gate)])
async def upload_files(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    return _links(request, "upload_urls", body)


@app.post("/speech-to-text/job/v1/download-files", dependencies=[Depends(_gate)])
async def download_files(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    return _links(request, "download_urls", body)


@app.put("/__storage/{job_id}/{name}", status_code=201)
async def put_blob(job_id: str, name: str, request: Request) -> None:
    job = _find(job_id)
    job.audio = await request.body()
    job.file_name = name


@app.get("/__storage/{job_id}/{name}")
async def get_blob(job_id: str, name: str) -> Response:
    job = _find(job_id)
    if name != "0.json" or job.result is None:
        return Response(status_code=404)
    return Response(json.dumps(job.result, ensure_ascii=False), media_type="application/json")


@app.post("/speech-to-text/job/v1/{job_id}/start", dependencies=[Depends(_gate), Depends(_wallet)])
async def start(job_id: str) -> dict[str, Any]:
    job = _find(job_id)
    if not job.audio:
        raise ApiError(400, "invalid_request_error", "No files were uploaded")
    job.starts += 1
    if job.state == "Accepted":
        job.state = "Running"
        job.updated_at = _now()
        world.spawn(_process(job))
    await _maybe_slow("start")
    return _status(job)


@app.get("/speech-to-text/job/v1/{job_id}/status", dependencies=[Depends(_gate)])
async def status(job_id: str) -> dict[str, Any]:
    job = _find(job_id)
    await _maybe_slow("status")
    return _status(job)


async def _process(job: RemoteJob) -> None:
    await asyncio.sleep(world.faults.processing_seconds)
    running = _status(job)
    language = job.parameters.get("language_code") or "unknown"
    try:
        if job.will_fail:
            raise ApiError(500, "internal_server_error", "Transcription failed on the server")
        job.result = await _recognise(job.audio, language, max_seconds=7200)
        job.state = "Completed"
    except ApiError as error:
        job.state, job.error = "Failed", str(error)
    job.updated_at = _now()
    if job.callback:
        await _notify(job.callback, _status(job), running)


async def _notify(callback: dict[str, str], final: dict[str, Any], stale: dict[str, Any]) -> None:
    faults = world.faults
    if happens(faults.webhook_missing):
        return
    if happens(faults.webhook_late):
        await asyncio.sleep(faults.webhook_late_seconds)
    bodies = [final]
    if happens(faults.webhook_duplicate):
        bodies.append(final)
    if happens(faults.webhook_out_of_order):
        bodies.append(stale)
    headers = {"X-SARVAM-JOB-CALLBACK-TOKEN": callback.get("auth_token", "")}
    async with httpx.AsyncClient(timeout=30) as client:
        for body in bodies:
            try:
                await client.post(callback["url"], json=body, headers=headers)
            except httpx.HTTPError:
                continue  # Redelivery is not documented, so the mock does not retry.


# --- controls ---


@app.get("/__mock/faults")
async def get_faults() -> Faults:
    return world.faults


@app.put("/__mock/faults")
async def set_faults(faults: Faults) -> Faults:
    world.faults = faults
    return faults


@app.get("/__mock/stats")
async def stats() -> dict[str, Any]:
    return {
        "calls": dict(world.calls),
        "rest_processed": dict(world.rest_processed),
        "jobs": [
            {
                "id": job.id,
                "state": job.state,
                "starts": job.starts,
                "audio_sha256": hashlib.sha256(job.audio).hexdigest() if job.audio else None,
            }
            for job in world.jobs.values()
        ],
    }


@app.post("/__mock/reset", status_code=204)
async def reset() -> None:
    for task in world.tasks:
        task.cancel()
    world.jobs.clear()
    world.calls.clear()
    world.rest_processed.clear()
    world.faults = Faults()


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
