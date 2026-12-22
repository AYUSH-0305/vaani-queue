"""Kill this worker on purpose, at a named point. Works in mock mode only.

Used by the crash tests and by the console's fault panel. The process exits the way a power cut
would: no cleanup, no commit, lease still held.
"""

import os

import redis
import structlog

from vaani.states import ACTIVE, HELD_BY_PAUSE, JobState

log = structlog.get_logger()

_NO_REMOTE_CALL = {JobState.QUEUED, JobState.BATCH_UPLOADED}

# before = intent saved, call not sent. after = call answered, answer not saved.
CRASH_POINTS = tuple(
    f"{state}:{moment}"
    for state in JobState
    if state in ACTIVE | HELD_BY_PAUSE
    for moment in (("before",) if state in _NO_REMOTE_CALL else ("before", "after"))
)


class CrashSwitch:
    def __init__(self, client: "redis.Redis", enabled: bool) -> None:
        self._redis = client
        self._enabled = enabled

    def arm(self, point: str) -> None:
        if point not in CRASH_POINTS:
            raise ValueError(f"unknown crash point {point}")
        self._redis.set(f"vaani:crash:{point}", "1", ex=600)

    def disarm_all(self) -> None:
        self._redis.delete(*(f"vaani:crash:{point}" for point in CRASH_POINTS))

    def armed(self) -> list[str]:
        values = self._redis.mget([f"vaani:crash:{point}" for point in CRASH_POINTS])
        return [point for point, value in zip(CRASH_POINTS, values, strict=True) if value]

    def check(self, state: JobState, moment: str) -> None:
        if self._enabled and self._redis.getdel(f"vaani:crash:{state}:{moment}"):
            log.error("worker_killed_on_purpose", at=f"{state}:{moment}")
            os._exit(137)
