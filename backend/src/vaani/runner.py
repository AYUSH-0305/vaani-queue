"""Moves one job through its states.

The pattern for every remote call is the same: save the intent, call, save the answer. A worker can
die between any two of those, so each step is written to be run again.
"""

import random
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePath
from types import TracebackType
from typing import Any, Self

import structlog
from redis.exceptions import RedisError
from sqlalchemy import select

from vaani import metrics
from vaani.backoff import retry_delay
from vaani.config import Settings
from vaani.control import is_held, pause
from vaani.crash import CrashSwitch
from vaani.db import SessionFactory
from vaani.limiter import Bucket, RateLimiter
from vaani.models import Job, JobEvent
from vaani.sarvam import Call, Failure, SarvamClient, SarvamError, SarvamHttp, Transcript
from vaani.spend import SpendCapReachedError, SpendGuard
from vaani.states import TERMINAL, JobState, Route
from vaani.storage import AudioStore
from vaani.store import (
    Lease,
    LeaseLostError,
    add_event,
    claim,
    release,
    renew,
    transition,
    update_job,
)

log = structlog.get_logger()
S = JobState


@dataclass(frozen=True)
class Next:
    """The step succeeded; move on."""

    state: JobState
    message: str
    values: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Wait:
    """Nothing went wrong, but come back later."""

    seconds: float
    values: dict[str, Any] = field(default_factory=dict)


class RemoteJobGoneError(Exception):
    """The Sarvam job failed or no longer exists, so a new one is needed."""


class RemoteTooSlowError(Exception):
    pass


class _Heartbeat:
    """Keeps the lease alive during long calls. It stops with the process, which is the point."""

    def __init__(self, sessions: SessionFactory, lease: Lease, lease_seconds: float) -> None:
        self._sessions = sessions
        self._lease = lease
        self._lease_seconds = lease_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._beat, daemon=True)

    def _beat(self) -> None:
        while not self._stop.wait(self._lease_seconds / 3):
            try:
                with self._sessions.begin() as session:
                    renew(session, self._lease, self._lease_seconds)
            except LeaseLostError:
                return
            except Exception:
                # The next beat may work. If none does, the lease expires and the fence protects
                # the job from this worker.
                log.exception("lease_renewal_failed")

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._stop.set()
        self._thread.join()


class JobRunner:
    def __init__(
        self,
        settings: Settings,
        sessions: SessionFactory,
        limiter: RateLimiter,
        audio: AudioStore,
        crash: CrashSwitch,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._limiter = limiter
        self._audio = audio
        self._crash = crash
        self._http = SarvamHttp(settings.base_url, settings.api_key, settings.http_timeout_seconds)
        self._spend = SpendGuard(sessions, settings.max_real_audio_minutes)
        self._steps: dict[JobState, Callable[[_Run], Next | Wait]] = {
            S.QUEUED: self._choose_route,
            S.REST_SENDING: self._send_rest,
            S.BATCH_CREATING: self._create,
            S.BATCH_CREATED: self._upload,
            S.BATCH_UPLOADED: self._intend_start,
            S.BATCH_STARTING: self._start,
            S.BATCH_PROCESSING: self._poll,
            S.BATCH_DOWNLOADING: self._download,
        }

    def run(self, job_id: uuid.UUID) -> None:
        """Advance the job until it finishes, has to wait, or another worker owns it."""
        with self._sessions.begin() as session:
            claimed = claim(session, job_id, self._settings.lease_seconds)
        if claimed is None:
            return
        lease, abandoned = claimed
        with (
            structlog.contextvars.bound_contextvars(job_id=str(job_id)),
            _Heartbeat(self._sessions, lease, self._settings.lease_seconds),
        ):
            run = _Run(self, lease)
            try:
                if abandoned and not run.recover():
                    return
                while run.advance():
                    pass
            except LeaseLostError:
                log.warning("lease_lost")

    # --- steps ---

    def _choose_route(self, run: "_Run") -> Next:
        self._crash.check(S.QUEUED, "before")
        if run.job.route == Route.REST:
            return Next(S.REST_SENDING, "Short clip, sending it in one request")
        return Next(S.BATCH_CREATING, "Long file, opening a Sarvam batch job")

    def _send_rest(self, run: "_Run") -> Next | Wait:
        job = run.job
        if job.call_in_doubt:
            run.note("in_doubt", "An earlier request may have been processed. Sending it again.")
        path = self._audio.path_for(job.content_sha256)
        result = run.call(
            Bucket.REST,
            lambda client: client.transcribe(path, _wire_name(job), job.mime_type, job.language),
            new_work=True,
            billable=True,
        )
        if isinstance(result, Wait):
            return result
        return Next(S.COMPLETED, "Transcript received", _result_values(result))

    def _create(self, run: "_Run") -> Next | Wait:
        if run.job.call_in_doubt:
            run.note(
                "in_doubt",
                "An earlier Sarvam job may exist that we have no id for. "
                "It has no audio and was never started. Opening a new one.",
            )
        callback = None
        if self._settings.webhook_url:
            callback = {
                "url": self._settings.webhook_url,
                "auth_token": self._settings.webhook_token.get_secret_value(),
            }
        result = run.call(
            Bucket.BATCH,
            lambda client: client.create_job(run.job.language, callback),
            new_work=True,
        )
        if isinstance(result, Wait):
            return result
        return Next(S.BATCH_CREATED, "Sarvam job opened", {"sarvam_job_id": result.job_id})

    def _upload(self, run: "_Run") -> Next | Wait:
        job, name = run.job, _wire_name(run.job)
        path = self._audio.path_for(job.content_sha256)

        def upload(client: SarvamClient) -> None:
            # Uploading twice overwrites the same object, so a repeat is harmless.
            client.put_audio(client.upload_link(run.remote_id, name), path, job.mime_type)

        result = run.call(Bucket.BATCH, upload)
        if isinstance(result, Wait):
            return result
        return Next(S.BATCH_UPLOADED, "Audio uploaded")

    def _intend_start(self, _: "_Run") -> Next:
        self._crash.check(S.BATCH_UPLOADED, "before")
        return Next(S.BATCH_STARTING, "Asking Sarvam to start")

    def _start(self, run: "_Run") -> Next | Wait:
        started = Next(
            S.BATCH_PROCESSING,
            "Sarvam is transcribing",
            {"processing_since": datetime.now(UTC), "poll_count": 0},
        )
        if run.job.call_in_doubt:
            # The docs do not say a second start is safe, so ask before repeating it.
            status = run.call(Bucket.BATCH, lambda client: client.job_status(run.remote_id))
            if isinstance(status, Wait):
                return status
            if not status.not_started:
                # If it has also finished, skip the wait a fresh start gets before its first poll.
                values = started.values | {"poll_count": int(status.finished)}
                return Next(started.state, "It had already started", values)
            run.note("in_doubt", "The earlier start did not reach Sarvam. Starting now.")
        result = run.call(
            Bucket.BATCH, lambda client: client.start_job(run.remote_id), billable=True
        )
        return result if isinstance(result, Wait) else started

    def _poll(self, run: "_Run") -> Next | Wait:
        job, settings = run.job, self._settings
        if job.poll_count == 0:
            return Wait(settings.poll_first_seconds, {"poll_count": 1})
        status = run.call(Bucket.BATCH, lambda client: client.job_status(run.remote_id))
        if isinstance(status, Wait):
            return status
        if status.finished:
            output = status.output_file()
            if output is None:
                raise RemoteJobGoneError(f"Sarvam could not process it: {status.failure_reason()}")
            return Next(S.BATCH_DOWNLOADING, "Sarvam finished", {"output_file": output})
        since = job.processing_since or job.updated_at
        if (datetime.now(UTC) - since).total_seconds() > settings.processing_deadline_seconds:
            raise RemoteTooSlowError
        delay = min(settings.poll_max_seconds, settings.poll_first_seconds * 1.5**job.poll_count)
        # An answer, even "not yet", means Sarvam is reachable: the retry budget starts again.
        return Wait(delay, {"poll_count": job.poll_count + 1, "attempt": 0})

    def _download(self, run: "_Run") -> Next | Wait:
        output = run.job.output_file or ""
        result = run.call(
            Bucket.BATCH,
            lambda client: client.fetch_result(client.download_link(run.remote_id, output)),
        )
        if isinstance(result, Wait):
            return result
        return Next(S.COMPLETED, "Transcript received", _result_values(result))


def _wire_name(job: Job) -> str:
    """The name Sarvam sees. The original may hold personal details or odd characters."""
    return f"{job.content_sha256[:16]}{PurePath(job.filename).suffix.lower()[:6]}"


def _result_values(result: Transcript) -> dict[str, Any]:
    return {
        "transcript": result.transcript,
        "detected_language": result.language_code,
        "request_id": result.request_id,
        "words": [word.model_dump() for word in result.words] if result.words else None,
        "error_code": None,
        "error_message": None,
    }


class _Run:
    """One worker holding one job: the lease, the loaded row, and what happens when a step fails."""

    def __init__(self, runner: JobRunner, lease: Lease) -> None:
        self._runner = runner
        self._settings = runner._settings
        self._sessions = runner._sessions
        self._lease = lease
        self._client = SarvamClient(runner._http, self._settings.sarvam_model, self._observe)
        self.job = self._load()

    @property
    def state(self) -> JobState:
        return JobState(self.job.state)

    @property
    def remote_id(self) -> str:
        if self.job.sarvam_job_id is None:
            raise RemoteJobGoneError("No Sarvam job id is stored")
        return self.job.sarvam_job_id

    def _load(self) -> Job:
        with self._sessions() as session:
            return session.scalars(select(Job).where(Job.id == self._lease.job_id)).one()

    def note(self, kind: str, message: str, **data: Any) -> None:
        with self._sessions.begin() as session:
            add_event(session, self.job.id, kind, self.job.state, message, **data)

    def _observe(self, call: Call) -> None:
        status = str(call.status or "none")
        metrics.SARVAM_CALLS.labels(call.endpoint, status).inc()
        metrics.SARVAM_LATENCY.labels(call.endpoint).observe(call.latency_ms / 1000)
        log.info("sarvam_call", endpoint=call.endpoint, status=status, ms=round(call.latency_ms, 1))
        self.note(
            "call",
            f"{call.endpoint} answered {call.status}" if call.status else f"{call.endpoint} failed",
            endpoint=call.endpoint,
            status=call.status,
            latency_ms=round(call.latency_ms, 1),
        )

    def recover(self) -> bool:
        """Take over from a worker that died. Counted as an attempt, or a file that crashes workers
        would do so forever."""
        metrics.RECOVERIES.labels(self.job.state).inc()
        log.warning("recovered_from_dead_worker", state=self.job.state)
        with self._sessions.begin() as session:
            update_job(
                session,
                self._lease,
                attempt=self.job.attempt + 1,
                recovery_count=self.job.recovery_count + 1,
            )
            add_event(
                session,
                self.job.id,
                "recovered",
                self.job.state,
                "The worker holding this job stopped responding. Another worker took over.",
            )
        self.job = self._load()
        if self.job.attempt >= self._settings.max_attempts:
            self._bury("worker_crashes", "Workers kept dying on this job")
            return False
        return True

    def call[T](
        self,
        bucket: Bucket,
        action: Callable[[SarvamClient], T],
        *,
        new_work: bool = False,
        billable: bool = False,
    ) -> T | Wait:
        """Rate limit, save the intent, reserve spend, then call."""
        runner, state = self._runner, self.state
        wait = runner._limiter.acquire(bucket, new_work=new_work)
        if wait > 0:
            metrics.RATE_LIMIT_WAITS.labels(bucket).inc()
            self._note_throttled(bucket)
            return Wait(wait + random.uniform(0, wait))
        reservation = (
            runner._spend.reserve(str(self.job.id), self.job.duration_seconds)
            if billable and self._settings.real_mode
            else None
        )
        with self._sessions.begin() as session:
            update_job(session, self._lease, call_in_doubt=True)
        runner._crash.check(state, "before")
        try:
            result = action(self._client)
        except SarvamError as error:
            if reservation is not None and not error.maybe_processed:
                runner._spend.give_back(reservation)
            if error.status == 429:
                pause_for = error.retry_after or self._settings.backoff_base_seconds
                runner._limiter.block(bucket, pause_for)
            raise
        runner._crash.check(state, "after")
        return result

    def _note_throttled(self, bucket: Bucket) -> None:
        """One line per stretch of waiting, or a busy queue would bury the timeline."""
        with self._sessions.begin() as session:
            last = session.scalar(
                select(JobEvent.kind)
                .where(JobEvent.job_id == self.job.id)
                .order_by(JobEvent.id.desc())
                .limit(1)
            )
            if last != "throttled":
                add_event(
                    session,
                    self.job.id,
                    "throttled",
                    self.job.state,
                    f"Waiting for the shared {bucket} rate limit",
                )

    def advance(self) -> bool:
        """Run one step. Returns False when this worker is done with the job for now."""
        with self._sessions() as session:
            if is_held(session, self.state):
                return self._release(0)
        try:
            outcome = self._runner._steps[self.state](self)
        except SarvamError as error:
            return self._handle(error)
        except RemoteJobGoneError as error:
            return self._restart_remote(str(error))
        except RemoteTooSlowError:
            return self._bury("remote_timeout", "Sarvam did not finish before the deadline")
        except SpendCapReachedError as error:
            return self._pause("spend_cap", str(error))
        except RedisError as error:
            # Without the limiter we could break the account's limit, so wait. Not the job's fault,
            # so it does not use up an attempt.
            log.warning("redis_unavailable", error=str(error))
            return self._release(2)
        except LeaseLostError:
            raise
        except Exception as error:
            log.exception("step_failed")
            return self._retry("internal_error", f"{type(error).__name__}: {error}", None)
        if isinstance(outcome, Wait):
            return self._release(outcome.seconds, **outcome.values)
        return self._move(outcome.state, outcome.message, **outcome.values)

    # --- outcomes ---

    def _move(self, target: JobState, message: str, **values: Any) -> bool:
        with self._sessions.begin() as session:
            transition(session, self._lease, self.state, target, message, **values)
        metrics.TRANSITIONS.labels(target).inc()
        log.info("job_moved", previous=self.job.state, state=target)
        self.job = self._load()
        return target not in TERMINAL

    def _release(self, delay: float, **values: Any) -> bool:
        with self._sessions.begin() as session:
            release(session, self._lease, delay, **values)
        return False

    def _handle(self, error: SarvamError) -> bool:
        if error.failure is Failure.PAUSE:
            reason = "no_credits" if error.status == 402 else error.code
            return self._pause(reason, error.message)
        if error.failure is Failure.RETRY:
            return self._retry(
                error.code, error.message, error.retry_after, in_doubt=error.maybe_processed
            )
        if self.state in {S.REST_SENDING, S.BATCH_CREATING}:
            return self._move(
                S.REJECTED,
                f"Sarvam rejected the input: {error.message}",
                error_code=error.code,
                error_message=error.message,
            )
        # The STT job endpoints answer 400 for an id they do not know.
        return self._restart_remote(f"Sarvam refused the job id: {error.message}")

    def _retry(
        self, code: str, message: str, retry_after: float | None, *, in_doubt: bool = True
    ) -> bool:
        attempt = self.job.attempt + 1
        if attempt >= self._settings.max_attempts:
            return self._bury(
                code, f"Gave up after {attempt} attempts: {message}", in_doubt=in_doubt
            )
        delay = retry_delay(
            attempt,
            self._settings.backoff_base_seconds,
            self._settings.backoff_max_seconds,
            retry_after,
        )
        metrics.RETRIES.labels(code).inc()
        log.warning("retry_scheduled", code=code, attempt=attempt, delay=round(delay, 2))
        with self._sessions.begin() as session:
            add_event(
                session,
                self.job.id,
                "retry",
                self.job.state,
                message,
                code=code,
                attempt=attempt,
                delay_seconds=round(delay, 2),
                retry_after=retry_after,
            )
            release(
                session,
                self._lease,
                delay,
                attempt=attempt,
                retry_count=self.job.retry_count + 1,
                # Doubt is only cleared by moving on. The call that just failed may have been the
                # check itself, which says nothing about the call in question.
                call_in_doubt=self.job.call_in_doubt or in_doubt,
                error_code=code,
                error_message=message,
            )
        return False

    def _pause(self, reason: str, detail: str) -> bool:
        with self._sessions.begin() as session:
            pause(session, reason, detail)
            add_event(session, self.job.id, "paused", self.job.state, detail, reason=reason)
            # The refused call did not happen, so any doubt is only what we had before it. Waiting
            # for credits is not a failed attempt either.
            release(session, self._lease, 0, call_in_doubt=self.job.call_in_doubt)
        return False

    def _bury(self, code: str, message: str, *, in_doubt: bool = False) -> bool:
        return self._move(
            S.DEAD_LETTER,
            message,
            resume_state=self.job.state,
            # Kept for a manual retry, which must know whether to check before repeating the call.
            call_in_doubt=self.job.call_in_doubt or in_doubt,
            error_code=code,
            error_message=message,
        )

    def _restart_remote(self, reason: str) -> bool:
        if self.job.remote_restarts >= self._settings.max_remote_restarts:
            with self._sessions.begin() as session:
                update_job(session, self._lease, sarvam_job_id=None)
            return self._move(
                S.DEAD_LETTER,
                f"Gave up after {self.job.remote_restarts + 1} Sarvam jobs: {reason}",
                resume_state=S.QUEUED,
                error_code="remote_job_failed",
                error_message=reason,
            )
        return self._move(
            S.QUEUED,
            f"{reason}. Starting over with a new Sarvam job.",
            sarvam_job_id=None,
            output_file=None,
            remote_restarts=self.job.remote_restarts + 1,
            error_code="remote_job_failed",
            error_message=reason,
        )
