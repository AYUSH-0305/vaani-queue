"""A real Celery worker process is killed at each point of each state. Another one must finish."""

import time

import pytest

from mock_sarvam.transcripts import transcript_for
from vaani.crash import CRASH_POINTS
from vaani.worker import sweep


def _wait(condition, timeout=45):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not reached in time"
        sweep()
        time.sleep(0.1)


@pytest.mark.parametrize("point", CRASH_POINTS)
def test_worker_killed(point, service, container, mock, start_worker):
    seconds = 3 if point.startswith("rest") else 40
    container.crash.arm(point)
    job_id = service.submit(seconds=seconds)["id"]

    doomed = start_worker()
    _wait(lambda: doomed.poll() is not None)
    assert doomed.returncode == 137
    crashed = service.job(job_id)
    assert crashed["state"] == point.split(":")[0]

    start_worker()
    _wait(lambda: service.job(job_id)["state"] == "completed")

    job = service.job(job_id)
    assert job["recovery_count"] == 1
    assert job["transcript"] == transcript_for(job["content_sha256"], "hi-IN", seconds)[1]
    stats = mock.stats()
    if seconds == 40:
        started = [remote["starts"] for remote in stats["jobs"] if remote["starts"]]
        assert started == [1], "the audio must be transcribed exactly once"
        # An id that was never saved is lost for good. Every other crash reuses the stored id.
        assert len(stats["jobs"]) == (2 if point == "batch_creating:after" else 1)
        if crashed["sarvam_job_id"]:
            assert job["sarvam_job_id"] == crashed["sarvam_job_id"]
    else:
        # REST has no job to look up, so a lost answer means asking, and paying, again.
        assert sum(stats["rest_processed"].values()) == (2 if point == "rest_sending:after" else 1)
