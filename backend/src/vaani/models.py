"""Database schema. PostgreSQL is the only source of truth for jobs."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from vaani.states import JobState


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy reads this as a plain attribute
        str: Text,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[dict[str, Any]]: JSONB,
    }


_STATES = ", ".join(f"'{state}'" for state in JobState)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(f"state IN ({_STATES})", name="state_known"),
        CheckConstraint("route IN ('rest', 'batch')", name="route_known"),
        Index(
            "ix_jobs_due",
            "next_run_at",
            postgresql_where=text("state NOT IN ('completed', 'rejected', 'dead_letter')"),
        ),
        Index("ix_jobs_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    dedupe_key: Mapped[str] = mapped_column(unique=True)
    content_sha256: Mapped[str]
    filename: Mapped[str]
    mime_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    duration_seconds: Mapped[float]
    language: Mapped[str]
    route: Mapped[str]

    state: Mapped[str] = mapped_column(default=JobState.QUEUED)
    # Where a manual retry picks up; set when the job is dead-lettered.
    resume_state: Mapped[str | None]
    # True from just before a remote call until its answer is saved. If a worker finds it already
    # set, an earlier call may have reached Sarvam without us learning the result.
    call_in_doubt: Mapped[bool] = mapped_column(default=False)
    sarvam_job_id: Mapped[str | None] = mapped_column(index=True)
    output_file: Mapped[str | None]
    processing_since: Mapped[datetime | None]
    poll_count: Mapped[int] = mapped_column(default=0)

    next_run_at: Mapped[datetime] = mapped_column(server_default=func.now())
    dispatched_at: Mapped[datetime | None]
    lease_token: Mapped[uuid.UUID | None]
    lease_expires_at: Mapped[datetime | None]
    # Set by a webhook so a wake-up is not lost while a worker holds the job.
    wake_requested: Mapped[bool] = mapped_column(default=False)

    attempt: Mapped[int] = mapped_column(default=0)
    remote_restarts: Mapped[int] = mapped_column(default=0)
    retry_count: Mapped[int] = mapped_column(default=0)
    recovery_count: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]

    transcript: Mapped[str | None]
    detected_language: Mapped[str | None]
    words: Mapped[list[dict[str, Any]] | None]
    request_id: Mapped[str | None]

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class JobEvent(Base):
    __tablename__ = "job_events"
    __table_args__ = (
        Index("ix_job_events_job_id_id", "job_id", "id"),
        Index("ix_job_events_kind_at", "kind", "at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    kind: Mapped[str]
    state: Mapped[str]
    message: Mapped[str]
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    fingerprint: Mapped[str] = mapped_column(primary_key=True)
    sarvam_job_id: Mapped[str] = mapped_column(index=True)
    job_state: Mapped[str]
    times_received: Mapped[int] = mapped_column(default=1)
    first_received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_received_at: Mapped[datetime] = mapped_column(server_default=func.now())


class QueueControl(Base):
    """One row. Paused in PostgreSQL rather than Redis so a Redis restart cannot unpause it."""

    __tablename__ = "queue_control"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    paused: Mapped[bool] = mapped_column(default=False)
    reason: Mapped[str | None]
    detail: Mapped[str | None]
    paused_at: Mapped[datetime | None]


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    reason: Mapped[str]
    detail: Mapped[str]
    raised_at: Mapped[datetime] = mapped_column(server_default=func.now())
    resolved_at: Mapped[datetime | None]


class SpendEntry(Base):
    """Audio seconds sent to the real API. Written before the call, removed if it was not billed."""

    __tablename__ = "spend_entries"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    job_ref: Mapped[str]
    seconds: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
