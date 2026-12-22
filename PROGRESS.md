# Progress

## Done
- API notes, plan, design, decisions
- Backend, mock Sarvam, 95 backend tests
- Console, 10 unit tests, 7 browser tests, screenshots at two sizes
- Docker Compose stack, checked from a clean checkout in CI
- Benchmark script, tried against the mock only
- README, LEARN, RESUME_FACTS, BENCHMARKS, raw results
- CI: lint, core, crash, chaos, console, end to end

## Next
- Run the benchmark once there is a key, then fill in BENCHMARKS.md with 2 or 3 findings no stronger
  than the sample allows.

- With a key, also check whether an unstarted batch job can be `Pending` (see `docs/sarvam-api-notes.md`).

## Blocked
- Nothing else

## Needs Ayushman
- `SARVAM_API_KEY` in `.env`, then `uv run --project backend python backend/benchmark.py`
- Drive C: had about 1 to 2 GB free, so the full stack was run only in CI, not on this computer. Free
  some space before `docker compose up --build`.
