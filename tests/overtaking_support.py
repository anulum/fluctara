# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawal beside a held request
"""Withdraw a choice in another thread while a test holds a request that it admitted."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from types import CodeType
from typing import TYPE_CHECKING

from fluctara.api.v1.privacy import get_rights_store
from fluctara.privacy.admissions import ChoiceAdmissions
from fluctara.privacy.registry import notice_version_for
from fluctara.privacy.rights import RightsJobStore

if TYPE_CHECKING:
    from httpx2 import Response

_WAIT_SECONDS = 120.0


@contextmanager
def held_after_check(check: CodeType) -> Iterator[tuple[Event, Event]]:
    """Pause the first request returning from a real consent check.

    Parameters
    ----------
    check : CodeType
        Code of the consent check to observe in the request thread.

    Yields
    ------
    tuple[Event, Event]
        The first event signals the return. Set the second to resume the request.
    """
    checked, resume = Event(), Event()

    def hold(_code: CodeType, _offset: int, _value: object) -> None:
        """Observe the real check without replacing it."""
        if not checked.is_set():
            checked.set()
            assert resume.wait(_WAIT_SECONDS)

    monitor = sys.monitoring
    tool = next(number for number in (3, 4) if monitor.get_tool(number) is None)
    monitor.use_tool_id(tool, "request held after its check")
    try:
        monitor.register_callback(tool, monitor.events.PY_RETURN, hold)
        monitor.set_local_events(tool, check, monitor.events.PY_RETURN)
        yield checked, resume
    finally:
        resume.set()
        monitor.clear_tool_id(tool)
        monitor.free_tool_id(tool)


def _erasure_waits() -> bool:
    """Say whether an erasure waits for an admitted request in some thread."""
    for top in sys._current_frames().values():
        frame, waits = top, False
        while frame is not None:
            waits = waits or frame.f_code.co_name == "wait_for"
            if waits and frame.f_code is ChoiceAdmissions.erase.__code__:
                return True
            if frame.f_back is None:
                break
            frame = frame.f_back
    return False


def withdraw_beside(pool: ThreadPoolExecutor, withdraw: Callable[[], Response]) -> Future[Response]:
    """Start a withdrawal and return when it has erased and waits for the held request.

    A withdrawal that has nobody to wait for is already done then.

    Parameters
    ----------
    pool : ThreadPoolExecutor
        Pool with a free worker for the withdrawal.
    withdraw : Callable[[], Response]
        The real request that withdraws the choice.

    Returns
    -------
    Future[Response]
        The answer, which comes after the held request has ended.
    """
    withdrawal = pool.submit(withdraw)
    deadline = time.monotonic() + _WAIT_SECONDS
    while not withdrawal.done() and not _erasure_waits():
        assert time.monotonic() < deadline, "the withdrawal neither waited nor ended"
        time.sleep(0.002)
    return withdrawal


def renew_elsewhere(subject: str, purpose: str) -> None:
    """Withdraw and renew a choice as another server does, over its own journal connection.

    The server that holds an admitted request makes a new grant wait for it, so only a second
    server can renew the choice meanwhile.

    Parameters
    ----------
    subject : str
        Account whose choice changes.
    purpose : str
        Purpose that is withdrawn and granted again.
    """
    writer = RightsJobStore(get_rights_store().path)
    try:
        for granted in (False, True):
            writer.record_grant(
                subject,
                purpose,
                notice_version_for(purpose),
                granted=granted,
                decision_code="test.remote",
            )
    finally:
        writer.close()
