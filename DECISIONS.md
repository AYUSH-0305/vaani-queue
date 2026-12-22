# Decisions

Each entry: what was chosen, what else was possible, and why.

## Reliability

**1. PostgreSQL holds the truth; Celery and Redis are a doorbell.**
Alternatives: trust Celery's redelivery (`acks_late`), or a workflow engine such as Temporal.
A queue message here only says "look at job X". If Redis loses every message, a sweep (once a second)
finds due jobs in PostgreSQL. With `acks_late`, the job's state would live in two places that can
disagree. Temporal would solve this well, but it is a large system to run for eight steps.

**2. Leases with a fencing token, not locks.**
Alternatives: hold a row lock for the whole call, or a Redis lock.
A row lock would keep a database transaction open during a 60-second HTTP call. A Redis lock can
expire while its holder still believes it owns it. Here every write says "only if my token is still
on the row", so a worker that froze and woke up cannot overwrite the new owner's work. The lease is
15 s and renewed every 5 s, so a dead worker's job waits up to about 15 s.

**3. Save the intent before each remote call.**
Alternative: save only the result.
The state (`rest_sending`, `batch_creating`, `batch_starting`) and the `call_in_doubt` flag are
committed first. After a crash we therefore know the call *may* have happened, and can check or say so.

**4. The gap between "Sarvam created a job" and "we saved its id" is accepted, not closed.**
Alternatives: an idempotency key, or listing jobs to find the lost one.
Sarvam documents neither for speech-to-text. The lost job is empty: it has no audio and was never
started. We open a new one. The kill test at `batch_creating:after` shows two jobs opened and one started.

**5. A REST call with a lost answer is sent again, and may be billed twice.**
Alternatives: give up, or send short clips through Batch.
REST has no job id to look up. Losing the file is worse than paying for at most 30 s of audio again.
Sending everything through Batch would avoid this, at the cost of latency and a lower rate limit.

**6. Read the status before repeating `start`.**
Alternative: just call `start` again. The docs do not say that is safe, and a second start might bill twice.

**7. A webhook is a hint.**
Alternative: act on the state in its body.
The webhook only makes the job due now; the worker then asks Sarvam for the status. Duplicates, late
and out-of-order deliveries and forged bodies all become harmless with one rule. It costs one status
call out of the 20 a minute.

**8. A pause holds new work and lets paid work finish.**
Alternative: stop everything on 402.
Jobs Sarvam has already accepted are still polled and downloaded. 403 and `seat_budget_exhausted_error`
pause too, since every other job would fail the same way.

**9. A batch file that Sarvam cannot process ends in the dead letter, not in `rejected`.**
The docs give no code that separates a bad file from a fault at their end, so a person decides.

## Limits and money

**10. The limiter gives up some burst to respect the limit in every 60-second window.**
A bucket that holds the full limit and refills at the full limit can send twice the limit in one
minute. This one holds a quarter and refills the other three quarters.

**11. New work leaves one token for jobs under way.**
Otherwise a long queue spends the whole Batch budget opening jobs and none on finishing them.

**12. `MAX_REAL_AUDIO_MINUTES` is the only switch between mock and real.**
Alternative: a separate `MODE` setting. Two settings can contradict each other. Zero minutes and
"mock" mean the same thing, so they are the same thing. Audio is reserved before it is sent, and a
timeout keeps its reservation because it may have been billed.

**13. The benchmark calls the API directly, with one try per clip, and has its own limit.**
Through the service, retries would hide the error rate and polling would blur latency. The two limits
are separate, so running both can spend the sum.

## Tools

**14. Plain HTTP (`httpx`) instead of the official SDK.**
The SDK retries internally. Those attempts would be missing from the timeline and the rate limiter.

**15. One audio file per Sarvam batch job (20 are allowed).**
Each file keeps its own id, status and failure. It uses more calls: about 5 per file, so the Batch
limit of 20 a minute allows roughly 4 files a minute. High volume would need grouping.

**16. REST up to 29.5 s, not 30 s.** The docs say both "up to 30" and "under 30".

**17. PyAV measures duration.** It reads the real stream instead of trusting a header, and brings
its own FFmpeg libraries, so nothing has to be installed.

**18. Audio is stored on disk, named by its hash.** Object storage is the next step for several machines.

**19. Celery's thread pool.** The work is waiting on the network. It also runs on Windows.

**20. The console polls every 1 to 2 seconds.** WebSockets would add a second way for state to reach the page.

**21. No login; ports are bound to 127.0.0.1.** Accounts are out of scope, so the service is not exposed.

**22. TypeScript 6.0, not newer.** `typescript-eslint` does not support later versions yet.

**23. Compose project `vaaniq`, API on port 18000.** Another stack named `vaani-queue` was already
running on this computer on ports 8000, 5433 and 6379. It was left alone.

**24. Browser tests and screenshots run in CI.** The computer had about 1 GB of disk and 0.4 GB of memory free,
too little to build the images safely.
