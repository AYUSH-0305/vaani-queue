# Learn this project from zero

## In plain words

You give the service an audio file. It sends the file to Sarvam AI, which turns speech into text, and
gives you the text back. That sounds like one function call. It is a project because of what goes wrong:

- Sarvam says "too many requests, slow down".
- Sarvam promises to call back when a long file is done, and the call never comes.
- Our own program is killed halfway through.
- The account runs out of money at 2 a.m.

The promise: **once we say "accepted", the file always ends somewhere sensible.** It is `completed`,
`rejected` (the file itself is bad) or in the `dead_letter` (we tried enough; a person should look).
It is never just gone.

### Words you need

| Word | Meaning |
|---|---|
| Job | One audio file and everything we know about it: one row in the database. |
| Worker | A program that picks up jobs and does the work. Several run at once. |
| Queue | A list of messages for workers. Ours is Celery, with Redis storing the messages. |
| State machine | A fixed list of states and the allowed moves between them. |
| Idempotent | Doing it twice has the same effect as doing it once. |
| Lease | "This job is mine for 15 seconds." It must be renewed, or someone else may take it. |
| Fencing token | A random id written with the lease. Every write checks it, so an old owner cannot write. |
| Webhook | A web request the other side sends us when something happens. |
| Polling | Asking again and again: "done yet?" |
| Backoff, jitter | Waiting longer after each failure, plus some randomness so everyone does not retry together. |
| Token bucket | A jar of tokens that refills slowly. Each call takes one. Empty jar: wait. |
| Dead letter | Where jobs go when we stop trying, with the reason kept. |

## The one idea to remember

**The database is the truth. The queue is only a doorbell.**

A queue message says "look at job X" and nothing else. If it is lost, a sweep that runs every second
sees in the database that job X is due and rings again. That is why a crash, a Redis restart or a lost
message costs seconds, not files.

## One request, start to finish

A 75-second Hindi recording. (The console draws this same path as a graph.)

1. **Upload.** `POST /jobs` in `api.py`. The file is written to disk while its SHA-256 hash is
   computed (`storage.py`). `audio.py` measures the length by reading the stream.
2. **Same file again?** The hash plus language and model make a `dedupe_key` with a unique index.
   `create_job` in `store.py` runs `INSERT ... ON CONFLICT DO NOTHING`. If ten identical uploads arrive
   together, PostgreSQL lets one insert win and the other nine get that same job.
3. **201.** The answer goes out only after the database commit. Then the doorbell rings.
4. **Claim.** A worker calls `claim`: it takes the row if it is due and free, and writes a new lease
   token. A background thread renews the lease while it works.
5. **Route.** 75 s is more than 29.5 s, so it goes to Batch: `queued` to `batch_creating`.
6. **Create.** `_Run.call` in `runner.py` does the same things for every remote call: take a
   rate-limit token, save `call_in_doubt = true`, make the call. Sarvam returns a job id. We save it
   and move to `batch_created`.
7. **Upload**, then `batch_uploaded`, then `batch_starting`, then **start**.
8. **Wait.** In `batch_processing` the worker gives the job back with "look again in 10 s" and is free
   for other work.
9. **Webhook.** Sarvam posts to `/webhooks/sarvam`. We check the token and set the job to due now. We
   do not believe its contents: the worker asks Sarvam for the status itself. No webhook? The 10-second
   check happens anyway.
10. **Download.** The transcript is fetched in its own step, so a failure here does not redo the rest.
11. **Completed.** Transcript and final state are saved in one transaction.

### Now kill the worker right after step 7's `start`

Sarvam is working, but we never saved that. The row still says `batch_starting`, with
`call_in_doubt = true` and a lease nobody renews. After at most 15 s the lease runs out. The sweep
finds the job, another worker claims it and sees an old token, so it knows the last one died. The call
is in doubt, so it asks for the status first. Sarvam says "running", so it moves on without starting
twice. `tests/test_crash.py` does exactly this with a real process.

## The files that matter

Read them in this order. All are in `backend/src/vaani/` unless noted.

| File | What it does |
|---|---|
| `states.py` | The states, the allowed moves, and which states a pause holds. Start here. |
| `models.py` | The tables: jobs, events, webhook deliveries, pause switch, alerts, spend. |
| `store.py` | Every write that must be atomic: create, claim, renew, move, release, wake. |
| `runner.py` | The heart. One method per state, then what to do for each kind of failure. |
| `sarvam.py` | Talks to Sarvam. Sorts each error into retry, pause or invalid. |
| `limiter.py` | The shared rate limit: a small Lua script that runs inside Redis. |
| `backoff.py` | How long to wait before a retry. |
| `spend.py` | The hard limit on real audio minutes. |
| `control.py` | Pause and resume, with alerts. |
| `webhooks.py` | Checks the token, notes repeats, wakes the job. |
| `worker.py` | Celery setup, the sweep, the doorbell. |
| `api.py`, `queries.py`, `schemas.py` | The HTTP side. |
| `storage.py`, `audio.py` | Files on disk; length and type of audio. |
| `crash.py` | Kills the worker at a chosen point. Mock mode only. |
| `mock_sarvam/` | A pretend Sarvam that can misbehave on demand. |
| `backend/tests/` | `test_crash.py` and `test_chaos.py` are the most interesting. |
| `backend/benchmark.py` | Measures the real API. Needs a key. |
| `backend/job_states.py` | Records the states one real batch job goes through. Needs a key. |
| `frontend/src/graph.ts` | Turns a job's events into the lines of the graph. |
| `frontend/e2e/console.spec.ts` | Breaks the whole running system through a browser. |

## The five hardest decisions

**1. What if we die between "Sarvam created a job" and "we saved the id"?**
No ordering fixes this: two systems cannot commit together. An idempotency key would, but Sarvam does not
document one for speech-to-text, and there is no way to list jobs. So we looked at what is lost: an
empty job, with no audio, never started. We accept it, record it in the timeline, and open a new one.

**2. What if a REST answer is lost?**
The clip may have been processed and billed, and there is no id to ask about. We send it again. That is
"at least once": the file is safe, and we may pay for up to 30 s twice. The README says so.

**3. Who owns a job when a worker freezes instead of dying?**
A frozen worker can wake up after its lease ran out and try to save. Every write includes
`WHERE lease_token = mine`. The late write changes zero rows, raises `LeaseLostError`, and that worker stops.

**4. How much should a webhook be trusted?**
Not at all, except as a reason to look. That turned four problems (repeats, wrong order, lateness,
forgery) into none. One subtle case was left: a webhook that arrives while a worker holds the job.
`wake_requested` remembers it, so releasing the job makes it due at once.

**5. When is doubt over?**
`call_in_doubt` means "the last call may have happened". The first version cleared it whenever a later
call failed cleanly. That was a bug: if the *status check* failed with 503, the doubt about `start` was
forgotten and `start` ran twice. Now only moving to a new state clears it.

## Twenty interview questions

**1. Why not just use Celery retries?**
They live in the message. If the worker dies or Redis loses the message, the history goes too. Here
the attempt count and next run time are columns, and survive both.

**2. Is this exactly-once?**
No. Batch audio was started once in every kill and chaos test, because we can ask for status. REST is
at-least-once. Exactly-once across two systems needs help from the other side, such as an idempotency key.

**3. How do you stop two workers taking one job?**
`SELECT ... FOR UPDATE SKIP LOCKED` on the row, then a lease token. The second worker gets no row and moves on.

**4. Why a lease and not a held row lock?**
A held lock means an open transaction and a busy connection for the length of an HTTP call.

**5. What is the fencing token for, if there is a lease?**
The lease decides who may start. The token decides who may write. A paused process does not know its
lease ran out.

**6. How do concurrent duplicate uploads become one job?**
A unique index on the dedupe key and `ON CONFLICT DO NOTHING`. Checking first with a `SELECT` would
leave a gap between check and insert.

**7. What is in the dedupe key?**
The SHA-256 of the bytes, language, model and mode. Not the file name.

**8. Why both a webhook and polling?**
The webhook is fast but may never arrive. Polling always works but is slower and uses the rate limit.

**9. How do you verify the webhook?**
Sarvam sends back the token we gave when creating the job, in `X-SARVAM-JOB-CALLBACK-TOKEN`. It is
compared in constant time. It is a shared secret, not a signature, so it does not protect the body.
That is another reason not to trust the body.

**10. How does the rate limiter stay correct with many workers?**
The bucket lives in Redis and is changed by one Lua script, which Redis runs without interruption. It
uses Redis's clock, not the workers'.

**11. Why refill at less than the limit?**
Burst plus one minute of refill must not be more than the limit. With 20 a minute: hold 5, refill 15.

**12. What happens on a 429 anyway?**
The bucket is blocked for everyone, for `Retry-After` if it was given, and this job waits with backoff.

**13. Why jitter?**
Jobs that failed together would otherwise retry together and cause the same overload again.

**14. Which errors are not retried?**
400 and 422: the same input fails the same way. 402 and 403 are not retried per job; they pause the queue.

**15. What happens when the money runs out?**
The first 402 pauses the queue and raises an alert. New work is held; files already at Sarvam finish.
After a top-up someone presses Resume. Held jobs do not lose an attempt.

**16. What if Redis goes down?**
Nothing is lost. Without the limiter we could break the account's limit, so calls wait. Uploads still
work, because they need only PostgreSQL and the disk.

**17. What if PostgreSQL goes down?**
Uploads fail with an error, so nothing is wrongly accepted. Workers lose their leases and jobs resume
later. PostgreSQL is the single point of failure; backups and a replica are the answer in production.

**18. What if a file crashes every worker that touches it?**
Taking over from a dead worker counts as an attempt. After six the job goes to the dead letter instead
of killing workers for ever.

**19. How did you test crashes?**
A switch calls `os._exit(137)` before or after the remote call in each state: 14 points, each with a real Celery
process. The chaos test also kills workers from outside at random while 200 jobs run with faults on.

**20. What would you change at 100 times the load?**
Group up to 20 files per Sarvam job, since the call limit is the first wall. Then object storage for
audio, old events moved to a partition, and one sweeper chosen by a lock.
