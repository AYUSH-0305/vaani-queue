"""Pausing and resuming the queue, with an alert for each pause."""

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from vaani.models import Alert, QueueControl
from vaani.states import HELD_BY_PAUSE, JobState

log = structlog.get_logger()


def pause(session: Session, reason: str, detail: str) -> bool:
    """Pause once. Many workers can hit a 402 together; only the first raises the alert."""
    paused_now = session.scalar(
        update(QueueControl)
        .where(QueueControl.id == 1, QueueControl.paused.is_(False))
        .values(paused=True, reason=reason, detail=detail, paused_at=func.now())
        .returning(QueueControl.id)
    )
    if paused_now is None:
        return False
    session.add(Alert(reason=reason, detail=detail))
    log.error("queue_paused", reason=reason, detail=detail)
    return True


def resume(session: Session) -> bool:
    resumed = session.scalar(
        update(QueueControl)
        .where(QueueControl.id == 1, QueueControl.paused.is_(True))
        .values(paused=False, reason=None, detail=None, paused_at=None)
        .returning(QueueControl.id)
    )
    if resumed is None:
        return False
    session.execute(update(Alert).where(Alert.resolved_at.is_(None)).values(resolved_at=func.now()))
    log.info("queue_resumed")
    return True


def get_control(session: Session) -> QueueControl:
    return session.scalars(select(QueueControl).where(QueueControl.id == 1)).one()


def is_held(session: Session, state: JobState) -> bool:
    return state in HELD_BY_PAUSE and get_control(session).paused
