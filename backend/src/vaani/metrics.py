"""Prometheus metrics. Workers count what they do; the API reports queue state at scrape time."""

from prometheus_client import Counter, Histogram

SARVAM_CALLS = Counter("vaani_sarvam_calls_total", "Calls to Sarvam", ["endpoint", "status"])
SARVAM_LATENCY = Histogram(
    "vaani_sarvam_call_seconds",
    "Time for one call to Sarvam",
    ["endpoint"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
)
TRANSITIONS = Counter("vaani_job_transitions_total", "Job state changes", ["to"])
RETRIES = Counter("vaani_retries_total", "Retries scheduled", ["code"])
RECOVERIES = Counter("vaani_recoveries_total", "Jobs taken over from a dead worker", ["state"])
RATE_LIMIT_WAITS = Counter("vaani_rate_limit_waits_total", "Calls held back by us", ["bucket"])
WEBHOOKS = Counter("vaani_webhooks_total", "Webhooks received", ["outcome"])
