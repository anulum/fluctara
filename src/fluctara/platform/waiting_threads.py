# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Threads for calls that may wait for a device or a provider
"""Threads of their own for the calls that may wait long.

A device that does not answer and an outage of the payment provider hold a call for many
seconds. In the shared threads of the server a few of them would stop the requests and
readings of every other account, so they wait here.
"""

from __future__ import annotations

import asyncio
import contextvars
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from weakref import WeakValueDictionary

WAITING_THREADS = 32
"""Calls that wait at the same time; one more waits for a free thread, and only it does.

One account cannot take every thread. Its sensor sockets make one call at a time and are
fewer (:data:`~fluctara.ws.sensor_socket.ACCOUNT_SOCKETS`), and its questions about the plan
take turns (:data:`ACCOUNT_QUESTIONS`).
"""

ACCOUNT_QUESTIONS = 8
"""Questions of one account that have a thread at the same time; the next ones take turns."""

_THREADS = ThreadPoolExecutor(WAITING_THREADS, thread_name_prefix="fluctara-waiting")

# An entry lasts while a question of the account waits or runs. A semaphore belongs to one loop.
_turns: WeakValueDictionary[tuple[asyncio.AbstractEventLoop, str], asyncio.Semaphore] = (
    WeakValueDictionary()
)


def run_waiting[**P, R](
    call: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs
) -> asyncio.Future[R]:
    """Start a call that may wait long, in a thread kept for such calls.

    Parameters
    ----------
    call : Callable[P, R]
        Blocking function.
    *args : P.args
        Its positional arguments.
    **kwargs : P.kwargs
        Its keyword arguments.

    Returns
    -------
    asyncio.Future[R]
        Result to await. The call sees the context variables of the caller.
    """
    context = contextvars.copy_context()
    return asyncio.get_running_loop().run_in_executor(
        _THREADS, lambda: context.run(call, *args, **kwargs)
    )


async def ask_in_turn[**P, R](
    account: str, question: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs
) -> R:
    """Ask a question of an account that may wait for the payment provider.

    Parameters
    ----------
    account : str
        Account that asks. Its questions after the first :data:`ACCOUNT_QUESTIONS` wait
        without a thread until one of them has its answer.
    question : Callable[P, R]
        Blocking function.
    *args : P.args
        Its positional arguments.
    **kwargs : P.kwargs
        Its keyword arguments.

    Returns
    -------
    R
        Answer to the question.
    """
    turns = _turns.setdefault(
        (asyncio.get_running_loop(), account), asyncio.Semaphore(ACCOUNT_QUESTIONS)
    )
    await turns.acquire()
    asked = run_waiting(question, *args, **kwargs)
    # A caller that leaves does not end its thread, so the turn lasts as long as the thread.
    asked.add_done_callback(lambda _: turns.release())
    return await asyncio.shield(asked)
