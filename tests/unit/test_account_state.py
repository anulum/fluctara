# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for per-account in-memory state
"""Per-account instances are separate, bounded in number and dropped when idle."""

from __future__ import annotations

import logging
import math
import threading

import pytest

from fluctara.platform.account_state import (
    DEFAULT_IDLE_SECONDS,
    DEFAULT_MAX_ACCOUNTS,
    AccountState,
)


class _Clock:
    """A settable monotonic clock."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current reading."""
        return self.now


def _counter_state(
    clock: _Clock, **kwargs: int | float
) -> tuple[AccountState[list[int]], list[int]]:
    """Return a state whose factory records how many instances it built."""
    built: list[int] = []

    def factory() -> list[int]:
        built.append(1)
        return []

    max_accounts = int(kwargs.get("max_accounts", DEFAULT_MAX_ACCOUNTS))
    idle_seconds = float(kwargs.get("idle_seconds", DEFAULT_IDLE_SECONDS))
    state = AccountState(factory, max_accounts=max_accounts, idle_seconds=idle_seconds, clock=clock)
    return state, built


def test_each_account_gets_its_own_instance_once() -> None:
    """Repeated reads return the same instance; another account gets a different one."""
    state, built = _counter_state(_Clock())
    alice = state.get("alice")
    alice.append(1)
    assert state.get("alice") is alice
    bob = state.get("bob")
    assert bob is not alice
    assert bob == []
    assert len(built) == 2
    assert len(state) == 2


def test_least_recently_used_account_is_evicted_at_the_cap() -> None:
    """Beyond the cap the account used longest ago loses its instance."""
    clock = _Clock()
    state, built = _counter_state(clock, max_accounts=2)
    alice = state.get("alice")
    state.get("bob")
    clock.now = 1.0
    assert state.get("alice") is alice
    state.get("carol")
    assert len(state) == 2
    assert state.get("alice") is alice
    assert len(built) == 3
    state.get("bob")
    assert len(built) == 4


def test_idle_accounts_expire() -> None:
    """An account unused for longer than the idle limit starts again from a new instance."""
    clock = _Clock()
    state, built = _counter_state(clock, idle_seconds=10.0)
    alice = state.get("alice")
    clock.now = 10.0
    assert state.get("alice") is alice
    clock.now = 20.5
    assert len(state) == 0
    assert state.get("alice") is not alice
    assert len(built) == 2


def test_only_the_idle_prefix_expires() -> None:
    """Expiry stops at the first account still within the idle limit."""
    clock = _Clock()
    state, _ = _counter_state(clock, idle_seconds=10.0)
    state.get("alice")
    clock.now = 5.0
    bob = state.get("bob")
    clock.now = 12.0
    assert len(state) == 1
    assert state.get("bob") is bob


def test_factory_failure_stores_nothing() -> None:
    """A factory error propagates and leaves no entry behind."""

    def unavailable() -> list[int]:
        raise RuntimeError("engine missing")

    state: AccountState[list[int]] = AccountState(unavailable)
    with pytest.raises(RuntimeError, match="engine missing"):
        state.get("alice")
    assert len(state) == 0


def test_a_given_factory_builds_this_accounts_instance() -> None:
    """A factory passed to ``get`` replaces the default for that one creation."""
    state, built = _counter_state(_Clock())
    made = state.get("alice", lambda: [7])
    assert made == [7]
    assert built == []
    # Once held, the instance is returned and no factory runs again.
    assert state.get("alice", lambda: [9]) is made


def test_set_holds_an_instance_and_replaces_the_previous_one() -> None:
    """``set`` installs an instance for an account, evicting at the cap like ``get``."""
    clock = _Clock()
    state, _ = _counter_state(clock, max_accounts=2)
    first: list[int] = [1]
    state.set("alice", first)
    assert state.get("alice") is first
    second: list[int] = [2]
    state.set("alice", second)
    assert state.get("alice") is second
    assert len(state) == 1

    state.set("bob", [3])
    clock.now += 1.0
    state.set("carol", [4])
    assert len(state) == 2
    assert state.get("alice") == []  # evicted as least recently used, rebuilt empty


def test_clear_forgets_every_account() -> None:
    """``clear`` drops every held instance."""
    state, _ = _counter_state(_Clock())
    state.get("alice")
    state.get("bob")
    state.clear()
    assert len(state) == 0


def test_discard_forgets_one_account() -> None:
    """Discarding an account removes only that account; discarding an unknown one is a no-op."""
    state, _ = _counter_state(_Clock())
    alice = state.get("alice")
    bob = state.get("bob")
    state.discard("alice")
    state.discard("nobody")
    assert state.get("bob") is bob
    assert state.get("alice") is not alice


def test_pop_returns_and_forgets_one_account_without_creating_any() -> None:
    """Popping hands back the account's instance once; unknown and idle accounts give None."""
    clock = _Clock()
    state, built = _counter_state(clock, idle_seconds=10.0)
    alice = state.get("alice")
    bob = state.get("bob")
    assert state.pop("alice") is alice
    assert state.pop("alice") is None
    assert state.pop("nobody") is None
    assert len(built) == 2
    clock.now = 20.5
    assert state.pop("bob") is None
    assert state.get("bob") is not bob
    assert len(built) == 3


@pytest.mark.parametrize(
    ("max_accounts", "idle_seconds", "message"),
    [
        (0, 1.0, "max_accounts"),
        (1, 0.0, "idle_seconds"),
        (1, -1.0, "idle_seconds"),
        (1, math.nan, "idle_seconds"),
        (1, math.inf, "idle_seconds"),
    ],
)
def test_invalid_bounds_are_refused(max_accounts: int, idle_seconds: float, message: str) -> None:
    """A cap below one or a non-positive or non-finite idle limit is refused."""
    with pytest.raises(ValueError, match=message):
        AccountState(list, max_accounts=max_accounts, idle_seconds=idle_seconds)


def test_concurrent_first_use_builds_one_instance() -> None:
    """Threads asking for the same new account share a single instance."""
    state, built = _counter_state(_Clock())
    seen: list[list[int]] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait()
        seen.append(state.get("alice"))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(built) == 1
    assert all(instance is seen[0] for instance in seen)


def _released_state(
    clock: _Clock, **kwargs: int | float
) -> tuple[AccountState[list[int]], list[list[int]]]:
    """Return a state that records every instance handed to ``on_evict``."""
    released: list[list[int]] = []
    state: AccountState[list[int]] = AccountState(
        list,
        max_accounts=int(kwargs.get("max_accounts", DEFAULT_MAX_ACCOUNTS)),
        idle_seconds=float(kwargs.get("idle_seconds", DEFAULT_IDLE_SECONDS)),
        clock=clock,
        on_evict=released.append,
    )
    return state, released


def test_idle_expiry_hands_each_expired_instance_to_on_evict() -> None:
    """Every read path that expires idle accounts releases them, oldest first."""
    clock = _Clock()
    state, released = _released_state(clock, idle_seconds=10.0)
    alice = state.get("alice")
    bob = state.get("bob")
    clock.now = 20.5
    assert len(state) == 0
    assert released == [alice, bob]
    alice = state.get("alice")
    clock.now = 41.0
    assert state.pop("nobody") is None
    assert released[-1] is alice
    carol = state.get("carol")
    clock.now = 61.5
    state.set("dave", [1])
    assert released[-1] is carol
    assert len(released) == 4


def test_the_account_cap_releases_the_least_recently_used_instance() -> None:
    """``get`` and ``set`` both release the instance they evict at the cap."""
    clock = _Clock()
    state, released = _released_state(clock, max_accounts=1)
    alice = state.get("alice")
    bob = state.get("bob")
    assert released == [alice]
    state.set("carol", [3])
    assert released == [alice, bob]


def test_set_releases_a_replaced_instance_but_not_the_same_one() -> None:
    """Replacing an account's instance releases the old one; re-setting it releases nothing."""
    state, released = _released_state(_Clock())
    first: list[int] = [1]
    state.set("alice", first)
    state.set("alice", first)
    assert released == []
    state.set("alice", [2])
    assert released == [first]


def test_discard_and_clear_release_what_they_forget() -> None:
    """``discard`` releases one instance, ``clear`` every held one; unknown accounts none."""
    state, released = _released_state(_Clock())
    alice = state.get("alice")
    bob = state.get("bob")
    carol = state.get("carol")
    state.discard("nobody")
    assert released == []
    state.discard("alice")
    assert released == [alice]
    state.clear()
    assert released == [alice, bob, carol]


def test_pop_hands_the_instance_to_its_caller_instead_of_releasing_it() -> None:
    """The caller of ``pop`` owns what it gets back, so nothing is released."""
    state, released = _released_state(_Clock())
    alice = state.get("alice")
    assert state.pop("alice") is alice
    assert released == []


def test_a_failing_release_is_logged_and_the_others_still_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One release error is logged by type only; later instances are still released."""
    released: list[list[int]] = []

    def release(instance: list[int]) -> None:
        if instance == [1]:
            raise RuntimeError("alice@example.test")
        released.append(instance)

    state: AccountState[list[int]] = AccountState(list, on_evict=release)
    state.set("alice", [1])
    state.set("bob", [2])
    with caplog.at_level(logging.ERROR, logger="fluctara.platform.account_state"):
        state.clear()
    assert released == [[2]]
    assert "RuntimeError" in caplog.text
    assert "alice@example.test" not in caplog.text


def test_on_evict_runs_outside_the_lock() -> None:
    """A release may use the state again without deadlocking."""
    state: AccountState[list[int]]
    seen: list[int] = []

    def release(instance: list[int]) -> None:
        seen.append(len(state))

    state = AccountState(list, on_evict=release)
    state.get("alice")
    state.get("bob")
    state.discard("alice")
    assert seen == [1]
