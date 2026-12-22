"""The job state machine. Every state change in the service goes through `check_transition`."""

from enum import StrEnum


class Route(StrEnum):
    REST = "rest"
    BATCH = "batch"


class JobState(StrEnum):
    QUEUED = "queued"
    REST_SENDING = "rest_sending"
    BATCH_CREATING = "batch_creating"
    BATCH_CREATED = "batch_created"
    BATCH_UPLOADED = "batch_uploaded"
    BATCH_STARTING = "batch_starting"
    BATCH_PROCESSING = "batch_processing"
    BATCH_DOWNLOADING = "batch_downloading"
    COMPLETED = "completed"
    REJECTED = "rejected"
    DEAD_LETTER = "dead_letter"


S = JobState

TERMINAL = frozenset({S.COMPLETED, S.REJECTED, S.DEAD_LETTER})
ACTIVE = frozenset(JobState) - TERMINAL

# States that lead to new billable work. A pause holds these. Work Sarvam has already accepted keeps
# moving, because its result is paid for.
HELD_BY_PAUSE = ACTIVE - {S.BATCH_PROCESSING, S.BATCH_DOWNLOADING}

_FORWARD: dict[JobState, frozenset[JobState]] = {
    S.QUEUED: frozenset({S.REST_SENDING, S.BATCH_CREATING}),
    S.REST_SENDING: frozenset({S.COMPLETED, S.REJECTED}),
    S.BATCH_CREATING: frozenset({S.BATCH_CREATED, S.REJECTED}),
    S.BATCH_CREATED: frozenset({S.BATCH_UPLOADED, S.QUEUED}),
    S.BATCH_UPLOADED: frozenset({S.BATCH_STARTING}),
    S.BATCH_STARTING: frozenset({S.BATCH_PROCESSING, S.QUEUED}),
    S.BATCH_PROCESSING: frozenset({S.BATCH_DOWNLOADING, S.QUEUED}),
    S.BATCH_DOWNLOADING: frozenset({S.COMPLETED, S.QUEUED}),
    S.COMPLETED: frozenset(),
    S.REJECTED: frozenset(),
    # Manual retry resumes where the job stopped, so a stored Sarvam job id is reused.
    S.DEAD_LETTER: ACTIVE,
}

TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    state: targets | ({S.DEAD_LETTER} if state in ACTIVE else frozenset())
    for state, targets in _FORWARD.items()
}


class InvalidTransitionError(Exception):
    def __init__(self, current: JobState, target: JobState) -> None:
        super().__init__(f"{current} -> {target} is not allowed")


def check_transition(current: JobState, target: JobState) -> None:
    if target not in TRANSITIONS[current]:
        raise InvalidTransitionError(current, target)
