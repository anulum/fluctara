# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery of the payment provider's messages without an operator
"""Finish the stored messages of the payment provider that could not be applied at once.

A message can meet a locked database, an interrupted server or an unavailable provider. The
provider has its answer by then and does not send the message again. The server therefore looks
at the journal from time to time and finishes what is due, a few messages in each round. Of
several server processes on one database, one does the round and the others leave it alone.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from fluctara.commerce.fulfilment import CommerceFulfilment, messages_are_due
from fluctara.commerce.order_turns import only_runner

_LOG = logging.getLogger(__name__)

#: Messages that one round takes. The next round takes the rest.
MESSAGES_PER_ROUND = 20


def recover_due_messages(
    open_session: Callable[[], Session],
    merchant_id: str,
    open_fulfilment: Callable[[Session], CommerceFulfilment],
    stopping: Callable[[], bool],
) -> None:
    """Finish the messages of a shop that are due, unless another process is doing it.

    Parameters
    ----------
    open_session : Callable[[], Session]
        Opens the main database.
    merchant_id : str
        Merchant whose messages are finished.
    open_fulfilment : Callable[[Session], CommerceFulfilment]
        Assembles the fulfilment with the settings of the shop. It is called only when a
        message is due.
    stopping : Callable[[], bool]
        Whether the server stops. It is asked before every message.
    """
    with open_session() as db:
        if not messages_are_due(db, merchant_id):
            return
        with only_runner(db, "commerce-recovery") as chosen:
            if chosen:
                open_fulfilment(db).recover_due(merchant_id, MESSAGES_PER_ROUND, stopping)


def recover_this_shop(stopping: Callable[[], bool]) -> None:
    """Finish the due messages of the configured shop.

    Nothing is done without a shop, or on a database in memory, whose only connection belongs
    to the requests. Settings that do not allow a sale leave the messages where they are. The
    assembly logs what is missing.

    Parameters
    ----------
    stopping : Callable[[], bool]
        Whether the server stops.
    """
    # The routes import the shop, so the shop imports them only when it is running.
    from fluctara.api.v1.order_checkout import open_fulfilment
    from fluctara.db.engine import get_engine, get_session

    merchant_id = os.environ.get("FLUCTARA_COMMERCE_OWNER_ID", "").strip()
    if not merchant_id or not isinstance(get_engine().pool, QueuePool):
        return
    try:
        recover_due_messages(get_session, merchant_id, open_fulfilment, stopping)
    except HTTPException:
        return


@asynccontextmanager
async def commerce_recovery_worker(
    interval: float, work: Callable[[Callable[[], bool]], None] = recover_this_shop
) -> AsyncIterator[Callable[[], bool]]:
    """Do one round after another while the server runs, on a thread of their own.

    Parameters
    ----------
    interval : float
        Seconds between two rounds.
    work : Callable[[Callable[[], bool]], None]
        One round. It is given the question whether the server stops.

    Yields
    ------
    Callable[[], bool]
        Whether the worker runs and its last round reached the database. The first round is
        not waited for, because it may have to ask the provider.
    """
    # The module of the shared stores loads the mail stack, which a router does not need.
    from fluctara.platform.service_storage import drain_worker

    stop: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    stopping = threading.Event()
    failed = False

    async def repeat() -> None:
        """Do the rounds until the server stops."""
        nonlocal failed
        async with drain_worker("commerce") as submit:
            while not stop.done():
                try:
                    await submit(lambda: work(stopping.is_set))
                except Exception as error:
                    failed = True
                    _LOG.error("Provider messages were not recovered (%s)", type(error).__name__)
                else:
                    failed = False
                await asyncio.wait((stop,), timeout=interval)

    task = asyncio.create_task(repeat(), name="commerce-recovery")

    def ready() -> bool:
        """Require a running worker whose last round did not fail as a whole."""
        return not failed and not stop.done() and not task.done()

    try:
        yield ready
    finally:
        # The message in hand is finished. The rest waits for the next start.
        stopping.set()
        stop.set_result(None)
        await asyncio.wait((task,))
        if not task.cancelled():
            task.result()
