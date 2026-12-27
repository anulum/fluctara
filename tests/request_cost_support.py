# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — What a request costs, measured without the clock on the wall
"""Measure the processor time of a request and name everything outside that it waited for.

A route is slow for one of two reasons: it computes for a long time, or it waits for
somebody else. The time that passes shows both, and it also shows how busy the computer
is. These two are therefore observed separately, and neither depends on the load:

- the processor time of all threads of this process, because the test client serves a
  request on threads of its own and the calling thread only waits for them;
- the calls that leave the process or pause a thread, as the interpreter reports them to
  an audit hook: an outgoing connection, a name lookup, a started program, a sleep.

``asyncio.sleep`` and a wait for a lock raise no audit event and are not named.
"""

from __future__ import annotations

import functools
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

#: Audit events of a call that leaves the process or pauses the calling thread.
OUTSIDE_EVENTS = frozenset(
    {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "time.sleep"}
)


@dataclass(eq=False)
class RequestCost:
    """What the block under :func:`request_cost` used, filled in when the block ends."""

    #: User and system time of every thread of this process, in seconds.
    processor_seconds: float = 0.0
    #: The audit events of the block that name a wait outside the process, in order.
    waited_for: list[str] = field(default_factory=list)


_open_costs: list[RequestCost] = []


def _observe(event: str, _arguments: tuple[object, ...]) -> None:
    """Note an outside call for each block that is being measured."""
    if _open_costs and event in OUTSIDE_EVENTS:
        for cost in _open_costs:
            cost.waited_for.append(event)


@functools.cache
def _install_observer() -> None:
    """Register the audit hook once; the interpreter offers no way to remove it."""
    sys.addaudithook(_observe)


@contextmanager
def request_cost() -> Iterator[RequestCost]:
    """Measure the block, for example one request of a test client.

    Yields
    ------
    RequestCost
        The record that holds the waits as they happen and the processor time afterwards.
    """
    _install_observer()
    cost = RequestCost()
    _open_costs.append(cost)
    started = time.process_time()
    try:
        yield cost
    finally:
        cost.processor_seconds = time.process_time() - started
        _open_costs.remove(cost)
