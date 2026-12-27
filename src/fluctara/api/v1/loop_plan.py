# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Plan behind a running closed loop
"""End a closed loop on own readings when the plan that opened it ends.

The start of the loop asks for the plan, and :func:`remember_paid_loop` keeps that run.
Readings reach the loop over two sockets and may come many times a second, so
:func:`loop_refusal` asks again at most every ten seconds and beside the readings: none of
them waits for the payment provider. An answer waits for the next reading, and the member may
have renewed the plan by then, so a refusal that has waited long is asked for once more before
it ends anything. A guided session runs the same coordinator without this
plan and is never refused here. When it takes over the coordinator of a paid loop, it keeps the
rule engine of that loop only as long as the plan lasts: its own readings ask through
:func:`end_rules_with_plan`.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from weakref import WeakKeyDictionary

from fluctara.api.v1.plan_access import account_tier, plan_refusal, refusal_frame
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import get_coordinator
from fluctara.platform.paid_routes import PAID_ROUTES

logger = logging.getLogger(__name__)

ASK_AGAIN_S = 10.0

_FEATURE = PAID_ROUTES["WS", "/ws/closedloop"]
_CHECKS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fluctara-loop-plan")


@dataclass
class _PaidRun:
    """The last run that a plan opened on a coordinator, and the last question about the plan."""

    generation: int
    asked_at: float
    asked: Future[tuple[dict[str, str] | None, float]] | None = None
    refused: bool = False
    """The last answer was a refusal that had waited too long to act on it."""


_runs: WeakKeyDictionary[ClosedLoopCoordinator, _PaidRun] = WeakKeyDictionary()
_lock = threading.Lock()


def remember_paid_loop(coordinator: ClosedLoopCoordinator) -> None:
    """Keep that the present run of a coordinator was opened by a plan.

    Parameters
    ----------
    coordinator : ClosedLoopCoordinator
        The account's own coordinator, just started after its plan was confirmed.
    """
    run = _PaidRun(coordinator.command_generation, time.monotonic())
    with _lock:
        _runs[coordinator] = run


def _ask(user_id: str) -> tuple[dict[str, str] | None, float]:
    """Read the plan of the account as it is now, and say when the answer arrived."""
    answer = refusal_frame(lambda: plan_refusal(_FEATURE, account_tier(user_id)))
    return answer, time.monotonic()


def _refusal_to_act_on(user_id: str, coordinator: ClosedLoopCoordinator) -> dict[str, str] | None:
    """Return a refusal that has arrived since the last reading, or ask when it is time."""
    now = time.monotonic()
    with _lock:
        run = _runs.get(coordinator)
        if run is None:
            return None
        if run.asked is None:
            if now - run.asked_at >= ASK_AGAIN_S:
                run.asked_at, run.asked = now, _CHECKS.submit(_ask, user_id)
            return None
        if not run.asked.done():
            return None
        asked, run.asked = run.asked, None
        failure = asked.exception()
        if failure is None:
            answer, arrived = asked.result()
            if answer is None:
                run.refused = False
            elif answer["code"] == "membership_required":
                if run.refused or now - arrived < ASK_AGAIN_S:
                    return answer
                run.refused = True
                run.asked_at, run.asked = now, _CHECKS.submit(_ask, user_id)
            return None
    logger.warning("the plan of a running loop could not be read: %s", type(failure).__name__)
    return None


def _stop_unpaid(user_id: str, coordinator: ClosedLoopCoordinator) -> dict[str, str] | None:
    """Take the rules of an ended plan from a coordinator, and stop the run the plan opened."""
    if not coordinator.is_running:
        return None
    refusal = _refusal_to_act_on(user_id, coordinator)
    if refusal is None:
        return None
    with _lock:
        run = _runs.pop(coordinator, None)
    # Whoever starts this coordinator next must not find the rules that the plan had opened.
    coordinator.remove_rules()
    if run is not None and run.generation != coordinator.command_generation:
        # A guided session runs the coordinator now. It goes on as on every other plan.
        return None
    coordinator.stop()
    return refusal


def end_rules_with_plan(user_id: str, coordinator: ClosedLoopCoordinator | None) -> None:
    """Ask for the plan behind the rules that a guided session has taken over from a paid loop.

    The session itself is open on every plan: it goes on and is told nothing. A paid loop that
    was started over the session ends here as it does on its own sockets.

    Parameters
    ----------
    user_id : str
        Account whose guided session has received a reading.
    coordinator : ClosedLoopCoordinator | None
        The coordinator that the session drives, or None when it has none.
    """
    if coordinator is not None:
        _stop_unpaid(user_id, coordinator)


def loop_refusal(user_id: str) -> dict[str, str] | None:
    """Stop the paid loop of an account whose plan has ended, and say so once.

    A plan that cannot be confirmed does not end a loop that runs: it was confirmed at the
    start, and the next question follows ten seconds later.

    Parameters
    ----------
    user_id : str
        Account whose reading has arrived.

    Returns
    -------
    dict[str, str] | None
        The ``membership_required`` error frame when the loop was stopped now, or None
        when the reading may go on, also into a guided session that has taken the loop over.
    """
    return _stop_unpaid(user_id, get_coordinator(user_id))
