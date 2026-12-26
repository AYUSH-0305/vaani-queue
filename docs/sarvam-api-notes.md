# Sarvam speech-to-text: values used and where they came from

Read on 2026-12-23. "Not documented" means I searched the docs, the docs MCP server
(`https://docs.sarvam.ai/_mcp/server`) and the OpenAPI spec (`https://docs.sarvam.ai/openapi/apis.json`)
and found nothing. Nothing here has been checked against the live API, because no key was available.

Page URLs are shortened: `G` = `https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text`,
`R` = `https://docs.sarvam.ai/api-reference/speech-to-text`, `S` = `https://docs.sarvam.ai/api/getting-started`.

## Values used

| Topic | Value used | Source |
|---|---|---|
| Base URL, auth | `https://api.sarvam.ai`, header `api-subscription-key` | `https://docs.sarvam.ai/api-reference/authentication` |
| Bad key | `403`, not `401` | same |
| Model | `saaras:v4`, always sent explicitly | `G/rest-api`, `https://docs.sarvam.ai/api/developer-tools/build-with-ai` |
| REST | `POST /speech-to-text`, multipart, at most 30 s of audio | `G/rest-api`, `R/transcribe` |
| Batch duration | at most 2 hours per file | `G/batch-api` |
| Batch files per job | at most 20 (this project sends 1) | `G/batch-api` |
| Batch flow | initiate (202) → upload-files → PUT to presigned URL → start → status → download-files → GET presigned URL | `R/stt/job/*` |
| Unknown language | `language_code=unknown` | `G/how-to/specify-language-codes` |
| Odia | `od-IN` on REST and Batch (it is `or-IN` on Realtime) | `build-with-ai` |
| Word timing | `timestamp_granularity=word`, no extra charge | `R/transcribe`, `https://docs.sarvam.ai/api/speech-to-text/faq` |
| REST rate limit | 150 req/min on Pay as you go | `S/rate-limits` |
| Batch rate limit | 20 req/min on Pay as you go, status polls included | `S/rate-limits` |
| Limit scope | per account; token bucket with continuous refill | `S/rate-limits` |
| Retry on | 429, 500, 502, 503 | `S/errors-troubleshooting` |
| Never retry | 400, 402, 403, 422 | same |
| 402 | wallet empty; adding credits resumes the account at once | same |
| Price | Rs 0.49/min on Pay as you go, REST and Batch alike, billed per second, GST extra | `S/pricing` |
| Free credits | Rs 100 per verified user | `S/pricing` |
| Webhook check | compare `X-SARVAM-JOB-CALLBACK-TOKEN` with the `auth_token` sent at initiate | `G/batch-api#webhook-payload` |
| Webhook body | same schema as job status; never contains the transcript | same |
| Webhook reply | 200 within 30 s; HTTPS in production | `G/batch-api` |

## Where pages disagree

| Topic | What the pages say | What this project does |
|---|---|---|
| REST limit | "up to 30 seconds" (`G/rest-api`) and "under 30 seconds" (`G/overview`, `R/transcribe`) | Routes to REST at 29.5 s or less. Batch takes any length, so the margin costs nothing but latency. |
| Poll interval | "minimum 5-millisecond delay" (`R/stt/job/status`); "every 3 seconds" at 20 req/min (`S/rate-limits`); SDK default 5 s (`G/batch-api`) | First poll after 10 s, growing to 30 s. The webhook normally arrives first. |
| `PartiallyCompleted` | Named on `R/stt/job/download`, absent from the `job_state` enum on every page | Treated as terminal; the per-file `state` decides. |
| `storage_container_type` | Enum has no `AWS`; the webhook example shows `AWS` | Parsed as a plain string and ignored. |
| Price | `R/transcribe`: "Pricing differs for REST and Batch"; `S/pricing`: one price for both | Uses the pricing page. |
| Language detection | FAQ: "+10%"; pricing page: no surcharge | Benchmark always sends the language, so it does not apply. |
| Diarization | FAQ: "+20%"; pricing page: Rs 0.59 against Rs 0.49 | Not used. |
| Unknown job id | `not_found_error` is 404 in general; STT job endpoints return 400 (`S/errors-troubleshooting`) | Both mean "remote job is gone". |

## Seen with a real key, not in the docs

- **Voice Agents keys do not work here.** A key starting `sk_samvaad_` got `403 invalid_api_key_error`,
  the same answer as no key. Create the key at `https://indus.sarvam.ai/key-management`.
- **A batch `job_id` looks like `YYYYMMDD_<uuid>`.** Any other shape gets a 400.

## Not documented, and what follows from that

- **No idempotency key on STT.** Document AI submit endpoints accept `Idempotency-Key`
  (`https://docs.sarvam.ai/api-reference/doc-ai/job/parse`). The STT endpoints do not list one.
- **No endpoint lists batch jobs.** The spec has only initiate, upload, start, status and download, so
  an id lost before it was saved cannot be found again.
- **Whether `start` is safe to call twice.** Status is read before a repeated start.
- **What `Accepted` and `Pending` mean for STT.** Both are listed, neither is explained. We read
  `Accepted` as "start has not reached Sarvam" and everything else as started. One real job on
  26 December 2026 agreed: `Accepted` when created, after the upload and 10 s later, then `Pending` in
  the answer to `start` (`results/benchmark/job-states.jsonl`, from `backend/job_states.py`). That is
  one job, not a promise from Sarvam. If `Pending` could also mean "not started", a worker that dies
  just before `start` would leave a job waiting for its one-hour deadline, then the dead letter.
- **Whether an initiated but never started job costs anything.** Price is per minute of audio, and such
  a job has none, so probably not. The docs do not say so outright.
- **Webhook retries.** No page states whether a failed delivery is retried. Polling covers it.
- **`Retry-After` on STT.** Documented for Dictate and some models, not for STT. Honoured when present.
- **Rate-limit headers.** Documented as absent, so the budget shown in the console is our own estimate.
- **Maximum file size in bytes.** This service sets its own upload cap (`MAX_UPLOAD_MB`).
- **Burst size of the token bucket.** The limiter keeps any 60-second window under the documented rate.

## SDK behaviour checked

`sarvamai` 0.1.52: presigned uploads are a plain `PUT` with `Content-Type`; terminal states are
`completed` and `failed`. It retries internally, which would hide attempts from our timeline and shared
limiter, so this project calls the HTTP API directly (see DECISIONS.md).
