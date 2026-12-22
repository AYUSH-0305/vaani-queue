import time
from datetime import datetime

import pytest

from mock_sarvam.transcripts import transcript_for


def test_short_clip_uses_rest(service, mock):
    job = service.finish(service.submit(seconds=3)["id"])
    assert job["route"] == "rest"
    assert job["transcript"] == transcript_for(job["content_sha256"], "hi-IN", 3)[1]
    assert job["words"][0]["start"] == 0
    assert service.states(job["id"]) == ["queued", "rest_sending", "completed"]
    assert mock.stats()["jobs"] == []


def test_long_file_uses_batch(service, mock):
    job = service.finish(service.submit(seconds=40, language="ta-IN")["id"])
    assert job["route"] == "batch"
    assert job["transcript"] == transcript_for(job["content_sha256"], "ta-IN", 40)[1]
    assert service.states(job["id"]) == [
        "queued",
        "batch_creating",
        "batch_created",
        "batch_uploaded",
        "batch_starting",
        "batch_processing",
        "batch_downloading",
        "completed",
    ]
    assert [remote["starts"] for remote in mock.stats()["jobs"]] == [1]


@pytest.mark.parametrize(("seconds", "route"), [(29.5, "rest"), (29.6, "batch")])
def test_route_boundary(service, seconds, route):
    assert service.submit(seconds=seconds)["route"] == route


def test_retry_after_is_honoured(service, mock):
    mock.set(rate_limited=1, retry_after_seconds=1)
    job_id = service.submit()["id"]
    service.pump(lambda: bool(service.events(job_id, "retry")))
    mock.set()
    service.finish(job_id)
    first_call, second_call = service.events(job_id, "call")[:2]
    assert first_call["data"]["status"] == 429
    assert second_call["data"]["status"] == 200
    gap = _seconds_between(first_call["at"], second_call["at"])
    assert gap >= 1


def test_429_holds_back_other_jobs_too(service, mock):
    mock.set(rate_limited=1, retry_after_seconds=1)
    first = service.submit(seed=1)["id"]
    service.pump(lambda: bool(service.events(first, "retry")))
    mock.set()
    second = service.submit(seed=2)["id"]
    service.finish(second)
    refused = service.events(first, "call")[0]["at"]
    assert _seconds_between(refused, service.events(second, "call")[0]["at"]) >= 0.9


def test_exhausted_retries_go_to_dead_letter_and_can_be_retried(service, mock):
    mock.set(overloaded=1)
    job_id = service.submit()["id"]
    job = service.finish(job_id, state="dead_letter")
    assert job["error_code"] == "model_overloaded"
    assert len(service.events(job_id, "call")) == service.container.settings.max_attempts
    assert service.http.post(f"/jobs/{job_id}/retry").status_code == 200
    mock.set()
    service.finish(job_id)


def test_manual_retry_reuses_the_stored_sarvam_job(service, mock):
    mock.set(processing_seconds=0.6, webhook_missing=1)
    job_id = service.submit(seconds=40)["id"]
    service.pump(lambda: service.job(job_id)["state"] == "batch_processing")
    mock.set(overloaded=1)
    dead = service.finish(job_id, state="dead_letter")
    mock.set()
    service.http.post(f"/jobs/{job_id}/retry").raise_for_status()
    done = service.finish(job_id)
    assert done["sarvam_job_id"] == dead["sarvam_job_id"]
    assert [remote["starts"] for remote in mock.stats()["jobs"]] == [1]


def test_only_dead_letters_can_be_retried(service):
    job_id = service.finish(service.submit()["id"])["id"]
    assert service.http.post(f"/jobs/{job_id}/retry").status_code == 409


def test_validation_error_is_not_retried(service, container):
    job_id = service.submit()["id"]
    # Damage the stored file, so that only Sarvam notices.
    path = container.audio.path_for(service.job(job_id)["content_sha256"])
    path.write_bytes(b"not audio")
    job = service.finish(job_id, state="rejected")
    assert job["error_code"] == "invalid_request_error"
    assert len(service.events(job_id, "call")) == 1


def test_failed_sarvam_job_is_replaced_then_given_up(service, mock):
    mock.set(job_fails=1)
    job_id = service.submit(seconds=40)["id"]
    job = service.finish(job_id, state="dead_letter", timeout=40)
    limit = service.container.settings.max_remote_restarts
    assert job["remote_restarts"] == limit
    assert len(mock.stats()["jobs"]) == limit + 1
    mock.set()
    service.http.post(f"/jobs/{job_id}/retry").raise_for_status()
    service.finish(job_id)


def test_damaged_batch_file_ends_in_dead_letter(service, container):
    """The docs give no way to tell a bad file from a server fault here, so it is not rejected."""
    job_id = service.submit(seconds=40)["id"]
    path = container.audio.path_for(service.job(job_id)["content_sha256"])
    path.write_bytes(b"not audio")
    job = service.finish(job_id, state="dead_letter", timeout=40)
    assert job["error_code"] == "remote_job_failed"
    assert "Failed to read the file" in job["error_message"]


def test_forgotten_sarvam_job_is_replaced(service, mock):
    mock.set(processing_seconds=30, webhook_missing=1)
    job_id = service.submit(seconds=40)["id"]
    service.pump(lambda: service.job(job_id)["state"] == "batch_processing")
    before = service.job(job_id)["sarvam_job_id"]
    mock._client.post("/__mock/reset")
    mock.set()
    job = service.finish(job_id)
    assert job["sarvam_job_id"] != before
    assert job["remote_restarts"] == 1


def test_timeout_after_start_does_not_start_twice(service, mock):
    """The start works but its answer is lost. The status check must catch it."""
    mock.set(slow=1, slow_seconds=2.5, slow_only="start", webhook_missing=1, processing_seconds=1)
    job_id = service.submit(seconds=40)["id"]
    service.pump(
        lambda: any(
            e["data"]["endpoint"] == "start" and e["data"]["status"] is None
            for e in service.events(job_id, "call")
        ),
        timeout=60,
    )
    mock.set()
    service.finish(job_id)
    assert max(remote["starts"] for remote in mock.stats()["jobs"]) == 1

    moved = {
        e["state"]: datetime.fromisoformat(e["at"]) for e in service.events(job_id, "transition")
    }
    waited = (moved["batch_downloading"] - moved["batch_processing"]).total_seconds()
    assert waited < 0.3, "Sarvam had already finished, so the usual first wait makes no sense"


def test_no_credits_pauses_then_resumes(service, mock):
    mock.set(no_credits=True)
    ids = [service.submit(seed=n)["id"] for n in range(5)]
    service.pump(lambda: service.http.get("/system").json()["paused"])
    system = service.http.get("/system").json()
    assert system["pause_reason"] == "no_credits"
    assert len(system["alerts"]) == 1

    calls = sum(mock.stats()["calls"].values())
    waited_until = time.monotonic() + 1
    service.pump(lambda: time.monotonic() > waited_until)
    assert sum(mock.stats()["calls"].values()) == calls, "a paused queue must not call Sarvam"
    assert {service.job(job_id)["error_code"] for job_id in ids} == {None}

    mock.set()
    assert service.http.post("/system/resume").json() == {"resumed": True}
    for job_id in ids:
        assert service.finish(job_id)["retry_count"] == 0
    assert service.http.get("/system").json()["alerts"][0]["resolved_at"]


def test_work_already_at_sarvam_finishes_during_a_pause(service, mock):
    mock.set(processing_seconds=1)
    batch = service.submit(seconds=40)["id"]
    service.pump(lambda: service.job(batch)["state"] == "batch_processing")
    mock.set(no_credits=True)
    short = service.submit(seed=9)["id"]
    service.pump(lambda: service.http.get("/system").json()["paused"])
    service.finish(batch)
    assert service.job(short)["state"] == "rest_sending"


def _seconds_between(earlier: str, later: str) -> float:
    return (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds()
