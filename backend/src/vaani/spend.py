"""Hard cap on audio sent to the real API."""

import math

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from vaani.db import SessionFactory
from vaani.models import SpendEntry

_LOCK_ID = 7_261_001


class SpendCapReachedError(Exception):
    pass


class SpendGuard:
    """Reserve before sending, give back only when Sarvam clearly did not process the audio.

    A timeout keeps its reservation, because the request may have been billed.
    """

    def __init__(self, sessions: SessionFactory, max_minutes: float) -> None:
        self._sessions = sessions
        self._max_seconds = max_minutes * 60

    def reserve(self, job_ref: str, duration_seconds: float) -> int:
        needed = max(1, math.ceil(duration_seconds))  # billed per second, rounded up
        with self._sessions.begin() as session:
            session.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _LOCK_ID})
            used = used_seconds(session)
            if used + needed > self._max_seconds:
                raise SpendCapReachedError(
                    f"{used / 60:.2f} of {self._max_seconds / 60:.2f} minutes used; "
                    f"this file needs {needed / 60:.2f}"
                )
            entry = SpendEntry(job_ref=job_ref, seconds=needed)
            session.add(entry)
            session.flush()
            return entry.id

    def give_back(self, entry_id: int) -> None:
        with self._sessions.begin() as session:
            session.execute(delete(SpendEntry).where(SpendEntry.id == entry_id))


def used_seconds(session: Session) -> int:
    return int(session.scalar(select(func.coalesce(func.sum(SpendEntry.seconds), 0))) or 0)
