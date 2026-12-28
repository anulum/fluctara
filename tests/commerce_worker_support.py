# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Server processes that share a shop
"""Run shop work in real processes on one database and stop one of them at a chosen write.

A process reports when it asks for a lock that the others share and when it reaches the
statement at which a test wants to hold it. It works with a single database connection, as the
smallest configured pool allows.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from multiprocessing import get_context
from multiprocessing.connection import Connection
from multiprocessing.context import SpawnProcess

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ASKS = "asks for a lock"
STOPPED = "stopped before the statement"
HANG_S = 120.0

_LOCK_STATEMENTS = ("BEGIN IMMEDIATE", "SELECT pg_advisory_xact_lock")


def shop_engine(url: str) -> Engine:
    """Open a database with one connection, which waits for a lock as long as a test may."""
    waits = {"timeout": HANG_S} if make_url(url).get_backend_name() == "sqlite" else {}
    return create_engine(url, pool_size=1, max_overflow=0, connect_args=waits)


def _work(url: str, work: Callable[[Session], str], stop_before: str, pipe: Connection) -> None:
    """Do the work of one server process and report its progress."""
    waiting_for_test = bool(stop_before)

    def watch(_connection: object, _cursor: object, statement: str, *_rest: object) -> None:
        nonlocal waiting_for_test
        if statement.startswith(_LOCK_STATEMENTS):
            pipe.send(ASKS)
        elif waiting_for_test and statement.startswith(stop_before):
            waiting_for_test = False
            pipe.send(STOPPED)
            pipe.recv()

    event.listen(Engine, "before_cursor_execute", watch)
    sys.addaudithook(lambda name, _args: pipe.send(ASKS) if name == "fcntl.flock" else None)
    engine = shop_engine(url)
    with Session(engine, autoflush=False, expire_on_commit=False) as db:
        outcome = work(db)
    engine.dispose()
    pipe.send(outcome)


class Worker:
    """One server process of a test."""

    def __init__(self, process: SpawnProcess, pipe: Connection) -> None:
        """Hold the started process and the pipe that it reports through."""
        self._process = process
        self._pipe = pipe
        self._ended_with = ""

    def says(self) -> str:
        """Wait for the next report: a lock, the chosen statement or the outcome."""
        assert self._pipe.poll(HANG_S), "the process reports nothing"
        return str(self._pipe.recv())

    def reaches(self, report: str) -> None:
        """Wait until the process gives a certain report."""
        while (said := self.says()) != report:
            assert said == ASKS, f"the process ended with: {said}"

    def asks_or_ends(self) -> None:
        """Wait until the process needs what another one may hold, or has done its work."""
        said = self.says()
        self._ended_with = "" if said == ASKS else said

    def outcome(self) -> str:
        """Wait for the end of the work and return its outcome."""
        while not self._ended_with:
            self.asks_or_ends()
        return self._ended_with

    def is_silent(self) -> bool:
        """Whether the process has not got any further since its last report."""
        return not self._pipe.poll()

    def go_on(self) -> None:
        """Let a stopped process continue."""
        self._pipe.send(None)

    def kill(self) -> None:
        """End the process as a crash of the server does."""
        self._process.kill()
        self._process.join(HANG_S)


@contextmanager
def worker(url: str, work: Callable[[Session], str], *, stop_before: str = "") -> Iterator[Worker]:
    """Start a server process that does some work on the shared database.

    Parameters
    ----------
    url : str
        Database of the shop.
    work : Callable[[Session], str]
        Function of a module, or a ``functools.partial`` of one. It returns its outcome.
    stop_before : str
        Beginning of the statement at which the process waits for the test.

    Yields
    ------
    Worker
        The running process. It is killed when the block ends before it does.
    """
    context = get_context("spawn")
    here, there = context.Pipe()
    process = context.Process(target=_work, args=(url, work, stop_before, there), daemon=True)
    process.start()
    there.close()
    running = Worker(process, here)
    try:
        yield running
    finally:
        running.kill()
        here.close()
