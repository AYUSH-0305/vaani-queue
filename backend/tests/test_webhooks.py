import time
import uuid

from vaani.store import claim, release, wake

BATCH_SECONDS = 40
TOKEN = {"X-SARVAM-JOB-CALLBACK-TOKEN": "test-token"}


def _processing(service, mock, **faults):
    mock.set(processing_seconds=1, **faults)
    job_id = service.submit(seconds=BATCH_SECONDS)["id"]
    service.pump(lambda: service.job(job_id)["state"] == "batch_processing")
    return job_id


def test_token_is_required(service):
    body = {"job_id": "x", "job_state": "Completed"}
    assert service.http.post("/webhooks/sarvam", json=body).status_code == 403
    wrong = {"X-SARVAM-JOB-CALLBACK-TOKEN": "wrong"}
    assert service.http.post("/webhooks/sarvam", json=body, headers=wrong).status_code == 403


def test_missing_webhook_is_covered_by_polling(service, mock):
    job_id = _processing(service, mock, webhook_missing=1)
    service.finish(job_id)
    assert service.events(job_id, "webhook") == []


def test_duplicate_and_out_of_order_webhooks(service, mock):
    job_id = _processing(service, mock, webhook_duplicate=1, webhook_out_of_order=1)
    service.finish(job_id)
    service.pump(lambda: len(service.events(job_id, "webhook")) == 3)
    assert service.states(job_id).count("completed") == 1
    assert service.job(job_id)["state"] == "completed"


def test_late_webhook_changes_nothing(service, mock):
    job_id = _processing(service, mock, webhook_late=1, webhook_late_seconds=2)
    done = service.finish(job_id)
    service.pump(lambda: bool(service.events(job_id, "webhook")))
    after = service.job(job_id)
    assert (after["state"], after["finished_at"]) == ("completed", done["finished_at"])


def test_forged_completion_cannot_finish_a_job(service, mock):
    """Even with a valid token, the body is only a hint. Sarvam's own status decides."""
    job_id = _processing(service, mock, webhook_missing=1)
    remote = service.job(job_id)["sarvam_job_id"]
    body = {"job_id": remote, "job_state": "Completed"}
    reply = service.http.post("/webhooks/sarvam", json=body, headers=TOKEN)
    assert reply.json() == {"outcome": "woke_job"}
    polls = len(service.events(job_id, "call"))
    service.pump(lambda: len(service.events(job_id, "call")) > polls)
    assert service.job(job_id)["transcript"] is None
    service.finish(job_id)


def test_unknown_job_is_accepted_and_ignored(service):
    body = {"job_id": "nobody", "job_state": "Completed"}
    reply = service.http.post("/webhooks/sarvam", json=body, headers=TOKEN)
    assert (reply.status_code, reply.json()) == (200, {"outcome": "ignored"})


def test_webhook_during_a_poll_is_not_lost(service, mock, container):
    """The worker is about to say "check again in an hour" when the webhook lands."""
    job_id = _processing(service, mock, webhook_missing=1)
    remote = service.job(job_id)["sarvam_job_id"]
    lease = None
    deadline = time.monotonic() + 5
    while lease is None:
        assert time.monotonic() < deadline
        with container.sessions.begin() as session:
            row = claim(session, uuid.UUID(job_id), 30)
            lease = row and row[0]
    with container.sessions.begin() as session:
        wake(session, remote, "Webhook says Completed")
    with container.sessions.begin() as session:
        release(session, lease, delay_seconds=3600)
    service.finish(job_id, timeout=10)
