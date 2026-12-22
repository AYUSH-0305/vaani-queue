"""HTTP client for Sarvam speech-to-text. One method per endpoint, no retries in here.

Retrying is the runner's job: it needs every attempt on the timeline and in the shared rate budget.
"""

import email.utils
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Failure(StrEnum):
    RETRY = "retry"  # may work later
    PAUSE = "pause"  # nothing will work until a person acts
    INVALID = "invalid"  # this request will never work


class SarvamError(Exception):
    def __init__(
        self,
        failure: Failure,
        code: str,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
        maybe_processed: bool = False,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.failure = failure
        self.code = code
        self.message = message
        self.status = status
        self.retry_after = retry_after
        # True when Sarvam may have done the work even though we got no usable answer.
        self.maybe_processed = maybe_processed


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Word(_Wire):
    text: str
    start: float | None = None
    end: float | None = None


class Transcript(_Wire):
    transcript: str
    language_code: str | None = None
    request_id: str | None = None
    words: list[Word] | None = None


class CreatedJob(_Wire):
    job_id: str
    job_state: str


class FileRef(_Wire):
    file_name: str


class FileResult(_Wire):
    inputs: list[FileRef] = Field(default_factory=list)
    outputs: list[FileRef] = Field(default_factory=list)
    state: str | None = None
    error_message: str | None = None


class JobStatus(_Wire):
    job_id: str
    job_state: str
    updated_at: str = ""
    error_message: str | None = None
    job_details: list[FileResult] = Field(default_factory=list)

    @property
    def finished(self) -> bool:
        # PartiallyCompleted appears on one doc page only; see docs/sarvam-api-notes.md.
        return self.job_state in {"Completed", "PartiallyCompleted", "Failed"}

    @property
    def not_started(self) -> bool:
        return self.job_state == "Accepted"

    def output_file(self) -> str | None:
        """The result file, or None if the file failed. We send one file per job."""
        for detail in self.job_details:
            if detail.state == "Success" and detail.outputs:
                return detail.outputs[0].file_name
        return None

    def failure_reason(self) -> str:
        reasons = [d.error_message for d in self.job_details if d.error_message]
        return "; ".join(reasons) or self.error_message or "Sarvam reported no reason"


@dataclass(frozen=True)
class Call:
    endpoint: str
    status: int | None
    latency_ms: float


CallObserver = Callable[[Call], None]

# 429 codes that waiting will not clear.
_NEEDS_TOP_UP = {"seat_budget_exhausted_error"}


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """Retry-After is either seconds or an HTTP date."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value).timestamp()
    except ValueError:
        return None
    return max(0.0, when - (time.time() if now is None else now))


def _error_from(response: httpx.Response) -> SarvamError:
    code, message = f"http_{response.status_code}", response.text[:300]
    try:
        body = response.json()
        error = body.get("error") or {}
        code = error.get("code") or code
        message = error.get("message") or body.get("detail") or message
    except (ValueError, AttributeError):
        pass
    status = response.status_code
    if status in {402, 403} or code in _NEEDS_TOP_UP:
        failure = Failure.PAUSE
    elif status in {408, 429} or status >= 500:
        failure = Failure.RETRY
    else:
        failure = Failure.INVALID
    return SarvamError(
        failure,
        code,
        str(message),
        status=status,
        retry_after=parse_retry_after(response.headers.get("retry-after")),
        # 503 is documented as "overloaded" before work starts. Other 5xx say nothing either way.
        maybe_processed=status >= 500 and status != 503,
    )


class SarvamHttp:
    """Connections, shared by all threads of a worker."""

    def __init__(self, base_url: str, api_key: str, timeout: float) -> None:
        self.api = httpx.Client(
            base_url=base_url, headers={"api-subscription-key": api_key}, timeout=timeout
        )
        # Presigned storage URLs are another host and must never see the API key.
        self.storage = httpx.Client(timeout=timeout)


class SarvamClient:
    def __init__(self, http: SarvamHttp, model: str, observer: CallObserver) -> None:
        self._api = http.api
        self._storage = http.storage
        self._model = model
        self._observer = observer

    def _send(
        self, endpoint: str, client: httpx.Client, method: str, url: str, **kwargs: Any
    ) -> httpx.Response:
        started = time.perf_counter()
        status: int | None = None
        try:
            response = client.request(method, url, **kwargs)
            status = response.status_code
        except httpx.ConnectError as error:
            raise SarvamError(Failure.RETRY, "connect_error", str(error)) from error
        except httpx.TimeoutException as error:
            raise SarvamError(
                Failure.RETRY, "timeout", "No answer in time", maybe_processed=True
            ) from error
        except httpx.HTTPError as error:
            raise SarvamError(
                Failure.RETRY, "network_error", str(error), maybe_processed=True
            ) from error
        finally:
            self._observer(Call(endpoint, status, (time.perf_counter() - started) * 1000))
        if response.is_success:
            return response
        failure = _error_from(response)
        if client is self._storage:
            # A 403 from storage is an expired link, not a bad API key. Retrying fetches a new link.
            raise SarvamError(
                Failure.RETRY, f"storage_http_{status}", "Storage refused the request"
            )
        raise failure

    def _parse[M: BaseModel](self, model: type[M], response: httpx.Response) -> M:
        try:
            return model.model_validate_json(response.content)
        except ValidationError as error:
            raise SarvamError(
                Failure.RETRY,
                "unexpected_response",
                f"Reply did not match {model.__name__}",
                status=response.status_code,
                maybe_processed=True,
            ) from error

    def transcribe(self, audio: Path, filename: str, mime_type: str, language: str) -> Transcript:
        with audio.open("rb") as handle:
            response = self._send(
                "transcribe",
                self._api,
                "POST",
                "/speech-to-text",
                files={"file": (filename, handle, mime_type)},
                data={
                    "model": self._model,
                    "mode": "transcribe",
                    "language_code": language,
                    "timestamp_granularity": "word",
                },
            )
        return self._parse(Transcript, response)

    def create_job(self, language: str, callback: dict[str, str] | None) -> CreatedJob:
        body: dict[str, Any] = {
            "job_parameters": {
                "model": self._model,
                "mode": "transcribe",
                "language_code": language,
                "timestamp_granularity": "word",
            }
        }
        if callback:
            body["callback"] = callback
        response = self._send("create", self._api, "POST", "/speech-to-text/job/v1", json=body)
        return self._parse(CreatedJob, response)

    def upload_link(self, job_id: str, name: str) -> str:
        return self._link("upload", "upload_urls", job_id, name)

    def download_link(self, job_id: str, name: str) -> str:
        return self._link("download", "download_urls", job_id, name)

    def _link(self, action: str, field: str, job_id: str, name: str) -> str:
        response = self._send(
            f"{action}_link",
            self._api,
            "POST",
            f"/speech-to-text/job/v1/{action}-files",
            json={"job_id": job_id, "files": [name]},
        )
        try:
            return str(response.json()[field][name]["file_url"])
        except (ValueError, KeyError, TypeError) as error:
            raise SarvamError(
                Failure.RETRY, "unexpected_response", f"No link for {name} in the reply"
            ) from error

    def put_audio(self, url: str, audio: Path, mime_type: str) -> None:
        with audio.open("rb") as handle:
            self._send(
                "upload",
                self._storage,
                "PUT",
                url,
                content=handle,
                headers={
                    "Content-Type": mime_type,
                    "Content-Length": str(audio.stat().st_size),
                },
            )

    def start_job(self, job_id: str) -> JobStatus:
        response = self._send("start", self._api, "POST", f"/speech-to-text/job/v1/{job_id}/start")
        return self._parse(JobStatus, response)

    def job_status(self, job_id: str) -> JobStatus:
        response = self._send("status", self._api, "GET", f"/speech-to-text/job/v1/{job_id}/status")
        return self._parse(JobStatus, response)

    def fetch_result(self, url: str) -> Transcript:
        return self._parse(Transcript, self._send("download", self._storage, "GET", url))
