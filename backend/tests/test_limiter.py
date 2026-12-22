import subprocess
import sys
import time

import pytest

from vaani.limiter import Bucket, RateLimiter

_HAMMER = """
import sys, time, redis
from vaani.limiter import Bucket, RateLimiter
limiter = RateLimiter(redis.Redis.from_url(sys.argv[1]), {Bucket.BATCH: int(sys.argv[2])})
granted, stop = 0, time.time() + float(sys.argv[3])
while time.time() < stop:
    if limiter.acquire(Bucket.BATCH) == 0:
        granted += 1
    else:
        time.sleep(0.005)
print(granted)
"""


def test_several_worker_processes_share_one_budget(container):
    per_minute, run_for, workers = 1200, 3.0, 4
    burst, refill = per_minute // 4, (per_minute - per_minute // 4) / 60
    started = time.monotonic()
    processes = [
        subprocess.Popen(
            [
                *(sys.executable, "-c", _HAMMER),
                *(container.settings.redis_url, str(per_minute), str(run_for)),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(workers)
    ]
    granted = [int(process.communicate()[0]) for process in processes]
    elapsed = time.monotonic() - started
    assert sum(granted) <= burst + refill * elapsed + 1
    assert sum(granted) >= burst + refill * run_for * 0.8, "the budget should also be used"
    assert sum(count > 0 for count in granted) >= 2, "one worker should not take everything"


@pytest.mark.parametrize("limit", [1, 2, 20, 150, 4000])
def test_worst_minute_stays_within_the_limit(container, limit):
    limiter = RateLimiter(container.redis, {Bucket.BATCH: limit})
    burst, per_ms = limiter._shape(Bucket.BATCH)
    worst = burst + per_ms * 60_000
    assert worst <= max(limit, 2), "a limit of 1 cannot hold both a burst and a refill"


def test_block_stops_everyone_then_lifts(container):
    limiter = RateLimiter(container.redis, {Bucket.BATCH: 6000, Bucket.REST: 6000})
    limiter.block(Bucket.BATCH, 0.5)
    assert limiter.acquire(Bucket.BATCH) > 0
    assert limiter.acquire(Bucket.REST) == 0, "limits are separate per API"
    time.sleep(0.6)
    assert limiter.acquire(Bucket.BATCH) == 0


def test_new_work_leaves_room_for_work_in_progress(container):
    limiter = RateLimiter(container.redis, {Bucket.BATCH: 8})
    assert limiter.acquire(Bucket.BATCH, new_work=True) == 0
    assert limiter.acquire(Bucket.BATCH, new_work=True) > 0
    assert limiter.acquire(Bucket.BATCH) == 0
