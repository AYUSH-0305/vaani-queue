# vaani-queue

[![CI](https://github.com/AYUSH-0305/vaani-queue/actions/workflows/ci.yml/badge.svg)](https://github.com/AYUSH-0305/vaani-queue/actions/workflows/ci.yml)

A transcription service in front of [Sarvam AI's](https://docs.sarvam.ai) speech-to-text API. Once it
accepts an audio file, that file ends as `completed`, `rejected` (the file itself is bad) or
`dead_letter` (a person should look). It stays accounted for when the API rate-limits, a webhook goes
missing, the account runs out of credits or a worker is killed.

This is an independent project, not made by or connected with Sarvam AI. **It has only been run against the mock server
in this repository, never against the real API.** See [Limits](#limits).

![A job that failed three times, lost its worker, and still finished](docs/screenshots/job-recovered-desktop.png)

The graph shows one job. Three calls failed (crosses) and were retried after growing waits. Then the
worker was killed just after asking Sarvam to start (red bars). Another worker took over, found that
the job had already started, and fetched the result without starting it twice.

## Quick start

You need Docker with Compose. No API key is needed.

```
git clone https://github.com/AYUSH-0305/vaani-queue
cd vaani-queue
cp .env.example .env
docker compose up --build --detach --wait api worker beat mock-sarvam
```

Open <http://127.0.0.1:18000>. In **Faults**, make Sarvam overloaded or set a trap for a worker. Add an
audio file in **Jobs**, then open it and watch. In mock mode the transcript is sample text.

From a terminal:

```
curl -F file=@clip.wav -F language=hi-IN http://127.0.0.1:18000/jobs
```

API docs are at `/docs`, metrics at `/metrics`, health at `/healthz` and `/readyz`.
Stop with `docker compose down` (add `--volumes` to delete the data too).

## How it works

```mermaid
flowchart LR
    U[Client or console] -->|POST /jobs| A[API]
    A -->|1. save audio| D[(Audio on disk)]
    A -->|2. save job| P[(PostgreSQL<br/>state, leases, events)]
    A -.->|3. look at job X| R[(Redis<br/>messages, rate limit)]
    B[Sweep, every second] -->|find due jobs| P
    B -.->|look at job X| R
    R -.-> W[Workers]
    W -->|claim, save each step| P
    W -->|take a token| R
    W -->|29.5 s or less: REST<br/>longer: Batch| S[Sarvam or the mock]
    S -.->|webhook: only a hint| A
```

PostgreSQL is the only source of truth. Messages in Redis just say "look at this job". If they are all
lost, the sweep finds the work again.

| When this happens | The service does this |
|---|---|
| The same file is uploaded again, even at the same moment | Returns the existing job. A unique index decides. |
| 429 | Holds back every worker, for `Retry-After` if given, and retries with backoff and jitter. |
| 500, 502, 503, timeout | Retries with backoff and jitter. After 6 attempts: dead letter. |
| 400, 422 | Rejects the job. No retry. |
| 402 or 403 | Pauses the queue and raises an alert. Files already at Sarvam finish. |
| A webhook is missing, late, repeated or out of order | Nothing breaks. The worker always reads the status itself, and polls. |
| A worker dies | Its lease runs out after at most 15 s and another worker continues from the saved step. |
| A worker freezes, then wakes up | Its writes are refused, because its lease token is no longer valid. |

[DECISIONS.md](DECISIONS.md) explains why. [LEARN.md](LEARN.md) teaches the project from zero.
[docs/sarvam-api-notes.md](docs/sarvam-api-notes.md) lists every API fact used, with its source.

## Results

Measured on GitHub Actions against the mock server. Raw output and commands are in [results/](results/).

| Test | Result |
|---|---|
| Chaos: 200 jobs, 3 workers, random 429 and 503, bad webhooks, failed batch jobs, 2 workers killed, credits running out once | 195 completed and the 5 deliberately damaged files rejected. 0 lost, 0 wrong transcripts, 0 batch jobs started twice. |
| A real worker process killed before or after the call in each state (14 points) | 14 of 14 jobs completed by another worker |
| Everything else in the backend, on real PostgreSQL and Redis | 80 passed |
| Browser tests on the full Compose stack, with axe WCAG A and AA checks on each screen at two sizes | 7 passed |
| Latency, error rate and accuracy of the real Sarvam API | **not measured**: no API key. [BENCHMARKS.md](BENCHMARKS.md) has the one command to run. |

In the same chaos run, 3 short clips were processed more than once. That is the first limit below.

## Limits

- **A short clip can be billed twice.** If a REST answer is lost, there is no job id to ask about, so
  the clip is sent again. Batch audio does not have this problem.
- **A crash can leave an empty job at Sarvam.** If a worker dies after Sarvam creates a batch job but
  before the id is saved, that id is gone. It has no audio and was never started. Sarvam documents no
  idempotency key or job list for speech-to-text, so this gap cannot be closed from here.
- **Never run against the real API.** The mock was written from the documentation, so anything the
  documentation leaves out or gets wrong will show up only with a real key. The first thing to check is
  whether a batch job can be `Pending` before it is started. If so, a worker that dies just before
  `start` leaves the job waiting an hour before it reaches the dead letter.
- **Batch is slow to scale.** A file needs about 5 calls, so 20 calls a minute allows roughly 4 long
  files a minute. Grouping files into one Sarvam job is not built.
- **No login.** Compose publishes the service on `127.0.0.1` only. Do not expose it as it is.
- **One machine.** Audio is on a local disk. Losing the PostgreSQL volume or that disk loses jobs.
  There are no backups.
- **Alerts** appear in the console, logs and metrics. Nothing sends an email or a message.
- **Audio and transcripts are never deleted.** There is no retention rule.
- Only the `transcribe` mode is supported. No streaming, translation or speaker labels.

## Using the real API

This spends credits. In `.env` set `SARVAM_API_KEY`, `MAX_REAL_AUDIO_MINUTES` to the most audio you will
allow (0 keeps it on the mock) and a random `WEBHOOK_TOKEN`. Leave `WEBHOOK_URL` empty to rely on
polling, or give it a public HTTPS address. Then run the `docker compose up` command again.

## Development

Needs [uv](https://docs.astral.sh/uv/) and Node 24.

```
docker compose -f compose.dev.yaml up -d --wait     # PostgreSQL and Redis for tests
cd backend
uv sync
uv run pytest -n 4 --ignore=tests/test_chaos.py
uv run pytest tests/test_chaos.py
uv run ruff check . && uv run mypy

cd ../frontend
npm ci
npm run lint && npm test && npm run build
```
