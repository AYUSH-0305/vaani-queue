"""Record which state the real Sarvam Batch API reports at each step of one job.

uv run --project backend python backend/job_states.py     writes results/benchmark/job-states.jsonl

The docs list `Accepted` and `Pending` without explaining them, and crash recovery depends on which
of them can mean "start has not been called". Sends one short clip.
"""

import json
import sys
import time

from benchmark import CACHE, LANGUAGES, MODEL, REVISION, ROOT, Key

from vaani.sarvam import SarvamClient, SarvamHttp

WATCH_SECONDS = 60


def main() -> None:
    key = Key().sarvam_api_key.get_secret_value()
    clips = sorted((CACHE / REVISION[:8] / "hi_in").glob("*.wav"))
    if not key or not clips:
        sys.exit("Set SARVAM_API_KEY and run benchmark.py first: this uses one of its clips.")
    client = SarvamClient(SarvamHttp("https://api.sarvam.ai", key, 60), MODEL, lambda _: None)
    seen: list[dict[str, str | float]] = []
    began = time.monotonic()

    def note(step: str, state: str) -> None:
        seen.append({"step": step, "state": state, "seconds": round(time.monotonic() - began, 1)})
        print(seen[-1], flush=True)

    job = client.create_job(LANGUAGES["hi_in"], None).job_id
    note("created, no file", client.job_status(job).job_state)
    client.put_audio(client.upload_link(job, clips[0].name), clips[0], "audio/wav")
    note("file uploaded, not started", client.job_status(job).job_state)
    time.sleep(10)
    note("still not started, 10 s later", client.job_status(job).job_state)
    note("answer to start", client.start_job(job).job_state)
    deadline = time.monotonic() + WATCH_SECONDS
    while time.monotonic() < deadline:
        status = client.job_status(job)
        note("after start", status.job_state)
        if status.finished:
            break
        time.sleep(4)

    out = ROOT / "results" / "benchmark" / "job-states.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(row) + "\n" for row in seen), encoding="utf-8")


if __name__ == "__main__":
    main()
