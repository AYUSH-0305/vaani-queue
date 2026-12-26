# Resume facts

Every number in this first table is from GitHub Actions run 51170167335 (commit `d58ccd9`) against the **mock** server.
Say "against a mock of Sarvam's API" whenever you use one. Commands run inside `backend/` unless noted.

| Claim | Exact number | Command that proves it | File |
|---|---|---|---|
| No job lost under random faults, worker kills and an empty wallet | 200 jobs, 0 lost: 195 completed, 5 damaged on purpose and rejected | `uv run pytest tests/test_chaos.py` | `results/chaos.json` |
| Faults in that run | 96 retries, 2 workers killed, 6 leases recovered, 1 queue pause | same | `results/chaos.json` |
| No batch job started twice | 0 | same | `results/chaos.json` |
| Every job got its own transcript | 0 wrong | same | `results/chaos.json` |
| Recovers from a worker killed at every step | 14 of 14 kill points | `uv run pytest tests/test_crash.py -n 4` | `results/pytest-crash.txt` |
| Backend tests | 95 passed: 80 core, 14 crash, 1 chaos | the three `pytest` commands in `results/README.md` | `results/pytest-*.txt` |
| Identical uploads at the same moment make one job | passes | `uv run pytest tests/test_api.py -k at_once` | `results/pytest-core.txt` |
| Several processes share one rate limit | 4 processes | `uv run pytest tests/test_limiter.py -k several` | `results/pytest-core.txt` |
| Uploads are accepted while Redis is down | passes | `uv run pytest tests/test_api.py -k redis_is_down` | `results/pytest-core.txt` |
| Browser tests on the full stack, with automated WCAG A and AA checks | 7 passed | `frontend/`: `npm run e2e` | `results/browser-tests.txt` |

Retry, kill and recovery counts change from run to run. If you quote them, quote this run.

## Real Sarvam API

One run on 26 December 2026, `saaras:v4`, FLEURS clips. Command, from the repo root (it spends credits
and replaces the saved files): `uv run --project backend python backend/benchmark.py`

| Claim | Exact number | File |
|---|---|---|
| Calls that succeeded | 140 of 140: 100 REST, 40 batch | `results/benchmark/summary.json` |
| REST latency, one request at a time | p50 0.419 s, p95 0.693 s, 100 clips | same |
| Character error rate, 25 REST clips each | Bengali 2.08%, Hindi 2.36%, Telugu 2.47%, Tamil 8.22% | same |
| Word error rate, 25 REST clips each | Hindi 7.53%, Bengali 9.61%, Telugu 15.46%, Tamil 20.45% | same |
| A batch job is `Accepted` until `start`, then `Pending` | 1 job, `backend/job_states.py` | `results/benchmark/job-states.jsonl` |

## Lines you could use

- Built a fault-tolerant transcription service for Sarvam AI's speech-to-text API (FastAPI, PostgreSQL,
  Redis, Celery) with leases, fencing tokens and a persisted state machine. In a 200-job chaos test
  against a mock API, with workers killed and credits running out, no job was lost.
- Tested recovery by killing a real worker process at 14 points in the job's life. All 14 jobs were
  finished by another worker, and no batch job was started twice.
- Benchmarked Sarvam's speech-to-text API on 100 short clips in four Indian languages: p50 0.42 s, p95
  0.69 s, no errors, with word and character error rates and confidence intervals.
- Designed an operator's console (React, TypeScript) that draws each job's failures and recovery as one graph.

## Do not claim

- **That the queue or its crash recovery ran against the real Sarvam API**, in production or for users.
  Only the API client did, in the benchmark.
- **64 s as Sarvam's batch latency.** That is mostly our own waiting for the 20-calls-a-minute limit.
- **That Sarvam is better at one language than another**, or never fails. The sample is too small.
- **"Exactly once".** REST is at least once: 3 clips were processed more than once in the chaos run.
- **"Never loses a file"** without "in tests". Losing the disk or the database loses jobs.
- **A throughput figure.** The chaos test took 11.1 s, but against a mock with short clips and test settings.
- **Fully accessible, or WCAG compliant.** Automated checks passed. No person using a screen reader has tested it.
- **Horizontal scaling.** Workers run in parallel on one machine that shares a disk.
- **Any link to Sarvam AI.**
- **That you wrote it without help.** It was built with Claude Code, and the commits say so. Read LEARN.md
  until you can explain each decision yourself.
