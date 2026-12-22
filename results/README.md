# Raw results

All files come from GitHub Actions run
[51170167335](https://github.com/AYUSH-0305/vaani-queue/actions/runs/51170167335) on commit `d58ccd9`,
against the mock Sarvam server.

| File | Command, run inside the folder shown |
|---|---|
| `pytest-core.txt` | `backend`: `uv run pytest -v --ignore=tests/test_crash.py --ignore=tests/test_chaos.py -n 4` |
| `pytest-crash.txt` | `backend`: `uv run pytest -v tests/test_crash.py -n 4` |
| `pytest-chaos.txt`, `chaos.json` | `backend`: `CHAOS_REPORT=../results/chaos.json uv run pytest -v tests/test_chaos.py` |
| `browser-tests.txt` | `frontend`: `npm run e2e`, with the Compose stack running on an empty database |
| `console-unit-tests.txt` | `frontend`: `npm test` |

The backend tests need `docker compose -f compose.dev.yaml up -d --wait` first.

The seed fixes the chaos test's own choices, not the timing between processes. Counts such as retries
and recovered leases therefore differ from run to run. The checks do not: no job lost, no wrong
transcript, no batch job started twice.

`benchmark/` appears here once `backend/benchmark.py` has been run with a key. It has not been run.
