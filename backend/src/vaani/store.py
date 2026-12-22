"""Reads and writes on jobs that must be atomic: create, claim, transition, release."""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from vaani.models import Job, JobEvent, QueueControl
from vaani.states import ACTIVE, HELD_BY_PAUSE, TERMINAL, JobState, check_transition


class LeaseLostError(Exception):
    """Another worker owns this job now, so this one must stop without writing."""


@dataclass(frozen=True)
class Lease:
    job_id: uuid.UUID
    token: uuid.UUID


def seconds(value: float) -> timedelta:
    return timedelta(seconds=value)


def add_event(
    session: Session, job_id: uuid.UUID, kind: str, state: str, message: str, **data: Any
) -> None:
    session.add(JobEvent(job_id=job_id, kind=kind, state=state, message=message, data=data))


def create_job(session: Session, values: dict[str, Any]) -> tuple[Job, bool]:
    """Insert, or return the job that already holds this dedupe key.

    The unique index decides the winner, so two identical requests arriving together cannot both
    insert.
    """
    statement = (
        insert(Job)
        .values(id=uuid.uuid4(), **values)
        .on_conflict_do_nothing(index_elements=[Job.dedupe_key])
        .returning(Job.id)
    )
    new_id = session.scalar(statement)
    if new_id is not None:
        add_event(session, new_id, "transition", JobState.QUEUED, "File stored, job accepted")
    session.flush()
    job = session.scalars(select(Job).where(Job.dedupe_key == values["dedupe_key"])).one()
    return job, new_id is not None


def is_paused(session: Session) -> bool:
    return bool(session.scalar(select(QueueControl.paused).where(QueueControl.id == 1)))


def _runnable() -> ColumnElement[bool]:
    return and_(
        Job.state.in_(ACTIVE),
        Job.next_run_at <= func.now(),
        or_(Job.lease_expires_at.is_(None), Job.lease_expires_at < func.now()),
    )


def claim(session: Session, job_id: uuid.UUID, lease_seconds: float) -> tuple[Lease, bool] | None:
    """Take the lease if the job is due and free. The flag says a worker died holding it."""
    job = session.scalars(
        select(Job).where(Job.id == job_id, _runnable()).with_for_update(skip_locked=True)
    ).one_or_none()
    if job is None:
        return None
    abandoned = job.lease_token is not None
    lease = Lease(job_id, uuid.uuid4())
    session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(
            lease_token=lease.token,
            lease_expires_at=func.now() + seconds(lease_seconds),
            dispatched_at=None,
            wake_requested=False,
        )
    )
    return lease, abandoned


def _update_leased(
    session: Session, lease: Lease, expected: JobState | None = None, **values: Any
) -> None:
    """The lease token is a fence: a worker that lost its lease changes nothing."""
    statement = update(Job).where(Job.id == lease.job_id, Job.lease_token == lease.token)
    if expected is not None:
        statement = statement.where(Job.state == expected)
    result = session.execute(statement.values(updated_at=func.now(), **values))
    if not isinstance(result, CursorResult) or result.rowcount != 1:
        raise LeaseLostError(str(lease.job_id))


def renew(session: Session, lease: Lease, lease_seconds: float) -> None:
    _update_leased(session, lease, lease_expires_at=func.now() + seconds(lease_seconds))


def update_job(session: Session, lease: Lease, **values: Any) -> None:
    _update_leased(session, lease, **values)


def transition(
    session: Session, lease: Lease, current: JobState, target: JobState, message: str, **values: Any
) -> None:
    check_transition(current, target)
    if target in TERMINAL:
        values |= {"finished_at": func.now(), "lease_token": None, "lease_expires_at": None}
    # Any forward move is progress, so the retry budget starts again.
    changes = {"state": target, "attempt": 0, "call_in_doubt": False} | values
    _update_leased(session, lease, current, **changes)
    add_event(session, lease.job_id, "transition", target, message, previous=current)


def release(session: Session, lease: Lease, delay_seconds: float, **values: Any) -> None:
    """Give the job back, due after a delay, or now if a webhook arrived while we held it."""
    _update_leased(
        session,
        lease,
        next_run_at=case(
            (Job.wake_requested, func.now()), else_=func.now() + seconds(delay_seconds)
        ),
        lease_token=None,
        lease_expires_at=None,
        **values,
    )


def take_due(session: Session, redispatch_seconds: float, limit: int = 500) -> list[uuid.UUID]:
    """Pick jobs that need a worker and mark them dispatched, so one sweep does not repeat another.

    A mark older than `redispatch_seconds` is ignored: the message is assumed lost.
    """
    conditions = [
        _runnable(),
        or_(
            Job.dispatched_at.is_(None),
            Job.dispatched_at < func.now() - seconds(redispatch_seconds),
        ),
    ]
    if is_paused(session):
        conditions.append(Job.state.not_in(HELD_BY_PAUSE))
    ids = list(
        session.scalars(
            select(Job.id)
            .where(*conditions)
            .order_by(Job.next_run_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    if ids:
        session.execute(update(Job).where(Job.id.in_(ids)).values(dispatched_at=func.now()))
    return ids


def retry_dead_letter(session: Session, job_id: uuid.UUID) -> bool:
    """Send a dead-lettered job back to the state it stopped in, with fresh budgets."""
    job = session.scalars(select(Job).where(Job.id == job_id).with_for_update()).one_or_none()
    if job is None or job.state != JobState.DEAD_LETTER:
        return False
    target = JobState(job.resume_state or JobState.QUEUED)
    check_transition(JobState.DEAD_LETTER, target)
    job.state = target
    job.resume_state = None
    job.attempt = 0
    job.remote_restarts = 0
    job.processing_since = func.now()
    job.next_run_at = func.now()
    job.dispatched_at = None
    job.finished_at = None
    job.updated_at = func.now()
    add_event(session, job_id, "manual_retry", target, "Retried by an operator")
    return True


def wake(session: Session, sarvam_job_id: str, message: str, **data: Any) -> uuid.UUID | None:
    """Make the job due now. Returns None when no unfinished job is waiting on this Sarvam job."""
    job = session.scalars(
        select(Job).where(Job.sarvam_job_id == sarvam_job_id).with_for_update()
    ).one_or_none()
    if job is None:
        return None
    add_event(session, job.id, "webhook", job.state, message, **data)
    if job.state != JobState.BATCH_PROCESSING:
        return None
    job.next_run_at = func.now()
    job.dispatched_at = None
    job.wake_requested = True
    return job.id
