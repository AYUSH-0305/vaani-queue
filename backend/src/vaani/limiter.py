"""One token bucket per Sarvam rate limit, in Redis, shared by every worker."""

from dataclasses import dataclass
from enum import StrEnum

import redis

# Redis TIME is used so workers with different clocks still agree. A key that is missing (first use,
# or Redis lost its data) starts with a full bucket.
_ACQUIRE = """
local time = redis.call('TIME')
local now = time[1] * 1000 + math.floor(time[2] / 1000)
local burst, per_ms, keep = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local take = tonumber(ARGV[4])

local saved = redis.call('HMGET', KEYS[1], 'tokens', 'at')
local tokens = tonumber(saved[1]) or burst
local at = tonumber(saved[2]) or now
tokens = math.min(burst, tokens + math.max(0, now - at) * per_ms)

local blocked_until = tonumber(redis.call('GET', KEYS[2]) or '0')
local wait = math.max(0, blocked_until - now)
if take == 1 then
  if wait == 0 then
    if tokens >= 1 + keep then
      tokens = tokens - 1
    else
      wait = math.ceil((1 + keep - tokens) / per_ms)
    end
  end
  redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'at', now)
  redis.call('PEXPIRE', KEYS[1], 120000)
end
return {wait, tostring(tokens)}
"""


class Bucket(StrEnum):
    REST = "rest"
    BATCH = "batch"


@dataclass(frozen=True)
class Budget:
    bucket: str
    per_minute: int
    burst: int
    available: float
    blocked_seconds: float


class RateLimiter:
    """Never sends more than the limit in any 60-second window.

    A bucket that refills at the full limit can send limit + burst in one minute. Refilling at
    (limit - burst) per minute keeps the worst window at exactly the limit.
    """

    def __init__(self, client: "redis.Redis", per_minute: dict[Bucket, int]) -> None:
        self._redis = client
        self._script = client.register_script(_ACQUIRE)
        self._per_minute = per_minute

    def _shape(self, bucket: Bucket) -> tuple[int, float]:
        limit = self._per_minute[bucket]
        burst = max(1, limit // 4)
        return burst, max(limit - burst, 1) / 60_000

    def _keys(self, bucket: Bucket) -> list[str]:
        return [f"vaani:limit:{bucket}", f"vaani:limit:{bucket}:blocked"]

    def acquire(self, bucket: Bucket, *, new_work: bool = False) -> float:
        """Take a token and return 0, or return the seconds to wait.

        New work leaves one token for jobs already under way, so a full queue finishes files
        instead of opening ever more of them.
        """
        burst, per_ms = self._shape(bucket)
        keep = min(1, burst - 1) if new_work else 0
        wait_ms, _ = self._script(keys=self._keys(bucket), args=[burst, per_ms, keep, 1])
        return float(wait_ms) / 1000

    def block(self, bucket: Bucket, seconds: float) -> None:
        """Sarvam said 429, so every worker backs off, not only the one that was told."""
        key = self._keys(bucket)[1]
        now, micros = self._redis.time()
        until = int(now * 1000 + micros / 1000 + seconds * 1000)
        self._redis.set(key, until, px=max(1, int(seconds * 1000)))

    def budget(self, bucket: Bucket) -> Budget:
        burst, per_ms = self._shape(bucket)
        wait_ms, tokens = self._script(keys=self._keys(bucket), args=[burst, per_ms, 0, 0])
        return Budget(bucket, self._per_minute[bucket], burst, float(tokens), float(wait_ms) / 1000)
