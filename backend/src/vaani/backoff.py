"""How long to wait before trying again."""

import random


def retry_delay(attempt: int, base: float, maximum: float, retry_after: float | None) -> float:
    """Exponential backoff with jitter. `attempt` starts at 1.

    Half of the delay is random, so jobs that failed together do not come back together. When the
    server sends Retry-After we never return earlier than it asked.
    """
    ceiling = min(maximum, base * 2 ** (attempt - 1))
    delay = ceiling / 2 + random.uniform(0, ceiling / 2)
    if retry_after is not None:
        return retry_after + random.uniform(0, base)
    return delay
