"""200 jobs, three real workers, random faults, random worker deaths, and an empty wallet midway."""

import json
import os
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import select

from mock_sarvam.transcripts import transcript_for
from vaani.models import Job, JobEvent
from vaani.states import TRANSITIONS, JobState
from vaani.worker import sweep

JOBS = 200
# Short clips. A damaged batch file is a different story: see test_pipeline.py.
INVALID = (1, 2, 3, 5, 6)
WORKERS = 3
FAULTS = {
    "rate_limited": 0.10,
    "retry_after_seconds": 0.1,
    "overloaded": 0.10,
    "slow": 0.02,
    "slow_seconds": 2.5,
    "webhook_missing": 0.3,
    "webhook_duplicate": 0.3,
    "webhook_out_of_order": 0.3,
    "webhook_late": 0.2,
    "webhook_late_seconds": 1,
    "job_fails": 0.1,
}


def test_chaos(service, container, mock, start_worker):
    seed = int(os.environ.get("CHAOS_SEED", "7"))
    dice = random.Random(seed)
    began = time.monotonic()
    mock.set(**FAULTS)

    def submit(number):
        return service.submit(seconds=31 if number % 4 == 0 else 2, seed=number)

    with ThreadPoolExecutor(8) as pool:
        jobs = list(pool.map(submit, range(JOBS)))
    damaged = [jobs[number] for number in INVALID]
    broken = {job["id"] for job in damaged}
    for job in damaged:
        path = container.audio.path_for(service.job(job["id"])["content_sha256"])
        path.write_bytes(b"damaged on disk")

    workers = [start_worker() for _ in range(WORKERS)]
    kills = pauses = manual_retries = 0
    next_kill = time.monotonic() + 6
    wallet_emptied_at = None

    deadline = time.monotonic() + 240
    while True:
        assert time.monotonic() < deadline, service.http.get("/system").json()["counts"]
        sweep()
        time.sleep(0.2)
        counts = service.http.get("/system").json()["counts"]
        finished = counts["completed"] + counts["rejected"]
        unfinished = JOBS - finished - counts["dead_letter"]

        if kills < 4 and time.monotonic() > next_kill and unfinished:
            victim = dice.randrange(WORKERS)
            workers[victim].kill()
            workers[victim] = start_worker()
            kills += 1
            next_kill = time.monotonic() + 3
        if wallet_emptied_at is None and finished > JOBS // 4:
            mock.set(**FAULTS, no_credits=True)
            wallet_emptied_at = time.monotonic()
        if (
            wallet_emptied_at
            and not pauses
            and time.monotonic() > wallet_emptied_at + 2
            and service.http.get("/system").json()["paused"]
        ):
            mock.set(**FAULTS)
            service.http.post("/system/resume").raise_for_status()
            pauses += 1
        elif pauses and service.http.get("/system").json()["paused"]:
            # A call already in flight met the empty wallet just before it was refilled.
            service.http.post("/system/resume").raise_for_status()
        if not unfinished:
            if not counts["dead_letter"]:
                break
            # An operator would fix the cause, then retry.
            mock.set()
            for item in service.http.get("/jobs", params={"state": "dead_letter"}).json()["items"]:
                service.http.post(f"/jobs/{item['id']}/retry").raise_for_status()
                manual_retries += 1

    with container.sessions() as session:
        rows = list(session.scalars(select(Job)))
        events = list(session.scalars(select(JobEvent).order_by(JobEvent.id)))

    assert len(rows) == JOBS
    wrong = 0
    for row in rows:
        if str(row.id) in broken:
            assert row.state == JobState.REJECTED
            continue
        assert row.state == JobState.COMPLETED
        expected = transcript_for(row.content_sha256, "hi-IN", row.duration_seconds)[1]
        wrong += row.transcript != expected
    assert wrong == 0, "a job must never receive another file's transcript"

    for event in events:
        if event.kind == "transition" and "previous" in event.data:
            assert event.state in TRANSITIONS[JobState(event.data["previous"])]
    completions = Counter(
        e.job_id for e in events if e.kind == "transition" and e.state == "completed"
    )
    assert set(completions.values()) == {1}

    stats = mock.stats()
    assert max(remote["starts"] for remote in stats["jobs"]) == 1

    if report := os.environ.get("CHAOS_REPORT"):
        kinds = Counter(event.kind for event in events)
        summary = {
            "seed": seed,
            "faults": FAULTS,
            "jobs": JOBS,
            "final_states": dict(Counter(row.state for row in rows)),
            "jobs_lost": JOBS - len(rows),
            "wrong_transcripts": wrong,
            "workers": WORKERS,
            "workers_killed": kills,
            "leases_recovered": kinds["recovered"],
            "retries": kinds["retry"],
            "webhooks_received": kinds["webhook"],
            "queue_pauses": pauses,
            "manual_retries_from_dead_letter": manual_retries,
            "sarvam_calls": sum(stats["calls"].values()),
            "sarvam_jobs_started_twice": sum(r["starts"] > 1 for r in stats["jobs"]),
            "rest_clips_processed_more_than_once": sum(
                count > 1 for count in stats["rest_processed"].values()
            ),
            "seconds": round(time.monotonic() - began, 1),
        }
        Path(report).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
