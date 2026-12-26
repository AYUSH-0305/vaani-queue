# Benchmarks

## Real Sarvam API

Run once on 26 December 2026 with `saaras:v4`, from one home computer.
Every call is in [`results/benchmark/raw.jsonl`](results/benchmark/raw.jsonl), the totals in
[`summary.json`](results/benchmark/summary.json).

| | REST | Batch |
|---|---|---|
| Calls | 100 (25 clips per language) | 40 (10 clips per language) |
| Errors | 0 | 0 |
| Latency p50 | 0.419 s | 63.981 s, mostly our own waiting (finding 2) |
| Latency p95 | 0.693 s | 67.299 s |
| Audio sent | 1,305 s | 490.5 s |

Accuracy over REST, 25 clips per language:

| Language | WER | 95% interval | CER |
|---|---|---|---|
| Hindi | 7.53% | 4.37 to 10.81% | 2.36% |
| Bengali | 9.61% | 7.05 to 12.34% | 2.08% |
| Telugu | 15.46% | 9.28 to 21.10% | 2.47% |
| Tamil | 20.45% | 12.28 to 31.87% | 8.22% |

The batch clips are the first 10 of the same 25, so they are not a second sample. Their scores are in
`summary.json`.

### Findings

1. **REST answered these short clips in well under a second.** Half took 0.42 s or less and 95% took
   0.69 s or less, one request at a time. This says nothing about behaviour under load.
2. **For batch, the rate limit cost more time than the transcription.** Each job needs at least five calls
   and the script keeps all jobs together under 20 a minute, so they mostly waited for a turn. One job run alone was
   finished within 4.3 s of `start` ([`job-states.jsonl`](results/benchmark/job-states.jsonl)). Do not
   quote 64 s as Sarvam's speed. Putting several files in one job is the obvious improvement.
3. **WER makes these transcripts look worse than they are.** Telugu has 15.46% WER but 2.47% CER. Many of
   the "wrong" words differ only in a space, a spelling variant or a number written as digits.

**Do not rank the languages from this.** Most intervals overlap, and the Tamil score is raised by one
clip, `10072241588933076862.wav`. Its transcript has the sentence twice and its reference once. The clip
lasts 25.44 s, about twice what that sentence needs, so the reader probably said it twice. Nobody has
listened to confirm that. The clip was kept, because dropping bad scores afterwards would be cheating.

Before this run, a trial of one clip per language and API also passed 8 of 8. Its output was overwritten
by the full run. Earlier calls with a Voice Agents key were all refused with 403 and are not counted.

### Run it

Create a key at https://indus.sarvam.ai/key-management and put `SARVAM_API_KEY=...` in `.env`. A Voice
Agents key (`sk_samvaad_...`) is refused. Then:

```
uv run --project backend python backend/benchmark.py
```

Docker is not needed. By default it sends 25 REST clips and 10 Batch clips per language and writes
`results/benchmark/`, replacing what is there: `budget.json` (the price calculation), `raw.jsonl` (every call, with reference
and transcript) and `summary.json`.

### How it stays within the money

1. It reads the current price and free credits from Sarvam's pricing page, and stops if it cannot.
2. It computes `floor(min(80, free credits) / (price per minute x 1.18))`. The 18% GST is an
   assumption: the page only says GST is extra.
3. It counts each clip before sending it, rounded up to a second, and remembers the total between runs.
4. It stops at the first 402 or 403.

It cannot see your balance. If you have already used some credits, it may reach the 402 sooner.

### How to read the results

- **Clips**: the first ones in the test archive of [google/fleurs](https://huggingface.co/datasets/google/fleurs)
  at a fixed revision. That is not a random sample, and FLEURS is people reading sentences aloud. It says
  little about phone calls or noisy rooms.
- **Sample size**: 25 clips per language is small. `wer_95_interval` is a bootstrap interval. If two
  intervals overlap, do not claim that one language is better.
- **Errors**: 0 failures in 100 calls still fits a true error rate of up to about 3%.
- **WER**: punctuation and case are removed. FLEURS spells some numbers in digits, so
  `wer_without_digits` is given as well.
- **Batch latency** includes our own 6-second polling and rate-limit waits.

FLEURS is by Conneau et al., 2022, [arXiv:2205.12446](https://arxiv.org/abs/2205.12446), licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Clips are downloaded when you run the
script and are not stored in this repository.

## Mock runs

The recovery numbers in the README come from the mock server. They show that the logic is right. They
say nothing about Sarvam's speed or accuracy.
