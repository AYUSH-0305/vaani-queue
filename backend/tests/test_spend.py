from concurrent.futures import ThreadPoolExecutor

import pytest

from vaani.spend import SpendCapReachedError, SpendGuard, used_seconds


def test_cap_holds_when_workers_reserve_together(container):
    guard = SpendGuard(container.sessions, max_minutes=1)

    def reserve(number):
        try:
            guard.reserve(str(number), 9.2)
        except SpendCapReachedError:
            return False
        return True

    with ThreadPoolExecutor(10) as pool:
        accepted = sum(pool.map(reserve, range(20)))
    assert accepted == 6, "9.2 s is billed as 10 s, so six fit in a minute"
    with container.sessions() as session:
        assert used_seconds(session) == 60


def test_returned_seconds_can_be_used_again(container):
    guard = SpendGuard(container.sessions, max_minutes=1)
    entry = guard.reserve("a", 60)
    with pytest.raises(SpendCapReachedError):
        guard.reserve("b", 1)
    guard.give_back(entry)
    guard.reserve("b", 60)


def test_zero_minutes_allows_nothing(container):
    with pytest.raises(SpendCapReachedError):
        SpendGuard(container.sessions, max_minutes=0).reserve("a", 0.1)
