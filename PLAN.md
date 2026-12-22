# Plan

## Scope
A transcription service in front of Sarvam's speech-to-text API. Once it answers `POST /jobs`, the job
reaches `completed`, `rejected` (the input is invalid) or `dead_letter` (needs a person). It never
disappears.

## Architecture
- **PostgreSQL is the only source of truth.** A job row holds its state, lease and next run time.
- **Celery and Redis are a doorbell.** A message only means "look at job X". Losing every message costs
  time, not jobs, because a sweeper finds due rows in PostgreSQL.
- **Worker**: claims a job with a lease, runs one step per state, commits before and after each remote
  call. A heartbeat renews the lease; a dead worker's lease expires and another worker resumes.
- **Redis limiter**: one token bucket per Sarvam limit (REST, Batch), shared by all workers.
- **Mock Sarvam**: same endpoints and shapes, with configurable faults. Used by tests, CI and the demo.
- **Console**: React app, served by the API.

## State machine
```
queued ─┬─ rest_sending ───────────────────────────────────────────────► completed
        └─ batch_creating ► batch_created ► batch_uploaded ► batch_starting
                                 ► batch_processing ► batch_downloading ► completed
any active state ► dead_letter ► (manual retry) the state it stopped in
rest_sending, batch_* ► rejected       (provider says the input is invalid)
batch_* ► queued                        (remote job failed or vanished; bounded)
```
`*_ing` states before a remote call are *intents*: they are committed first, so after a crash we know
the call may have happened.

## Data model
- `jobs`: identity (unique `dedupe_key`), audio facts, state, lease, schedule, counters, result
- `job_events`: append-only timeline: transitions, calls, retries, errors, webhooks, recoveries
- `webhook_deliveries`: one row per distinct delivery, with a count of repeats
- `queue_control`: the single pause switch
- `alerts`: raised and resolved
- `spend_entries`: audio seconds reserved against `MAX_REAL_AUDIO_MINUTES`

## Milestones (each one runs)
1. API notes, plan, design
2. Mock server, REST path end to end
3. Batch path, webhooks, recovery, pause, limiter, spend guard
4. Tests, including kill tests and chaos
5. Console, screenshots
6. Benchmark script (needs a key to produce numbers)
7. Docs, CI, review

## Out of scope
Login and tenants, streaming, diarization, several files per Sarvam job, object storage, raw PCM,
bundled Prometheus or Grafana servers, cloud deployment.
