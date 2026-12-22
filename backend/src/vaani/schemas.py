"""What the HTTP API returns."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

LANGUAGES = [
    "unknown",
    "as-IN",
    "bn-IN",
    "brx-IN",
    "doi-IN",
    "en-IN",
    "gu-IN",
    "hi-IN",
    "kn-IN",
    "kok-IN",
    "ks-IN",
    "mai-IN",
    "ml-IN",
    "mni-IN",
    "mr-IN",
    "ne-IN",
    "od-IN",
    "pa-IN",
    "sa-IN",
    "sat-IN",
    "sd-IN",
    "ta-IN",
    "te-IN",
    "ur-IN",
]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class JobSummary(_Out):
    id: uuid.UUID
    filename: str
    language: str
    detected_language: str | None
    route: str
    state: str
    duration_seconds: float
    size_bytes: int
    retry_count: int
    recovery_count: int
    remote_restarts: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class JobCreated(JobSummary):
    deduplicated: bool


class JobList(BaseModel):
    items: list[JobSummary]
    total: int
    counts: dict[str, int]


class EventOut(_Out):
    id: int
    at: datetime
    kind: str
    state: str
    message: str
    data: dict[str, Any]


class PauseWindow(_Out):
    reason: str
    detail: str
    raised_at: datetime
    resolved_at: datetime | None


class JobDetail(JobSummary):
    mime_type: str
    content_sha256: str
    sarvam_job_id: str | None
    request_id: str | None
    next_run_at: datetime
    transcript: str | None
    words: list[dict[str, Any]] | None
    events: list[EventOut]
    pauses: list[PauseWindow]


class BudgetOut(_Out):
    bucket: str
    per_minute: int
    burst: int
    available: float
    blocked_seconds: float


class LatencyOut(BaseModel):
    endpoint: str
    calls: int
    errors: int
    p50_ms: float
    p95_ms: float


class SystemOut(BaseModel):
    mode: str
    paused: bool
    pause_reason: str | None
    pause_detail: str | None
    paused_at: datetime | None
    counts: dict[str, int]
    due_now: int
    oldest_due_seconds: float | None
    budgets: list[BudgetOut] | None
    latency: list[LatencyOut]
    real_minutes_used: float
    real_minutes_cap: float
    alerts: list[PauseWindow]
