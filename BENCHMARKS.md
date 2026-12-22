# Benchmarks

## Real Sarvam API

**Not measured.** No `SARVAM_API_KEY` was available, so there are no latency, error-rate or accuracy
figures, and no findings.

| | REST | Batch |
|---|---|---|
| Latency p50, p95 | not measured | not measured |
| Error rate | not measured | not measured |
| WER, CER for Hindi, Tamil, Telugu, Bengali | not measured | not measured |

### Run it

Put `SARVAM_API_KEY=...` in `.env`, then:

```
uv run --project backend python backend/benchmark.py
```

Docker is not needed. By default it sends 25 REST clips and 10 Batch clips per language and writes
`results/benchmark/`: `budget.json` (the price calculation), `raw.jsonl` (every call, with reference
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
