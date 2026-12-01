# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the left-over thread check
"""The suite's module guard finds project threads a module left running, and only those."""

from __future__ import annotations

import functools
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from tests.thread_custody_support import describe, left_running, runs_project_code


def _wait(stop: threading.Event) -> None:
    """Block until ``stop`` is set; a project-code thread target."""
    stop.wait(10.0)


class _ProjectThread(threading.Thread):
    """A ``Thread`` subclass defined in project code, with no target."""

    def __init__(self, stop: threading.Event) -> None:
        """Run until ``stop`` is set."""
        super().__init__(name="project-subclass", daemon=True)
        self._stop_event = stop

    def run(self) -> None:
        """Wait for the stop signal."""
        self._stop_event.wait(10.0)


def test_project_targets_and_subclasses_count_and_library_threads_do_not() -> None:
    """Project targets, partials of them and project subclasses count; library threads do not."""
    stop = threading.Event()
    project = threading.Thread(target=_wait, args=(stop,), daemon=True)
    wrapped = threading.Thread(target=functools.partial(_wait, stop), daemon=True)
    subclass = _ProjectThread(stop)
    library = threading.Thread(target=stop.wait, args=(10.0,), daemon=True)
    timer = threading.Timer(10.0, stop.set)
    moduleless = threading.Thread(target=[].append, args=(1,), daemon=True)
    assert runs_project_code(project)
    assert runs_project_code(wrapped)
    assert runs_project_code(subclass)
    assert not runs_project_code(library)
    assert not runs_project_code(timer)
    assert not runs_project_code(moduleless)


def test_a_project_thread_left_running_is_reported_and_described() -> None:
    """A project thread still alive after the budget is returned and named with its target."""
    stop = threading.Event()
    before = set(threading.enumerate())
    thread = threading.Thread(target=_wait, args=(stop,), name="left-over", daemon=True)
    thread.start()
    try:
        assert left_running(before, wait_seconds=0.05) == [thread]
        assert describe(thread) == (
            "left-over daemon=True target=tests.unit.test_thread_custody_support._wait"
        )
    finally:
        stop.set()
        thread.join(5.0)
    assert left_running(before, wait_seconds=0.05) == []


def test_a_subclass_thread_is_described_by_its_class() -> None:
    """A subclass with no target is named by its own class."""
    stop = threading.Event()
    thread = _ProjectThread(stop)
    thread.start()
    try:
        assert describe(thread) == (
            "project-subclass daemon=True "
            "target=tests.unit.test_thread_custody_support._ProjectThread"
        )
    finally:
        stop.set()
        thread.join(5.0)


def test_a_thread_that_finishes_within_the_budget_is_not_reported() -> None:
    """The check waits for a thread that is about to finish instead of reporting it."""
    stop = threading.Event()
    before = set(threading.enumerate())
    thread = threading.Thread(target=_wait, args=(stop,), daemon=True)
    thread.start()
    threading.Timer(0.05, stop.set).start()
    started = time.monotonic()
    assert left_running(before, wait_seconds=5.0) == []
    assert time.monotonic() - started < 4.0


def test_threads_alive_before_the_module_and_library_workers_are_ignored() -> None:
    """Threads that predate the module, and an executor's idle workers, are not reported."""
    stop = threading.Event()
    earlier = threading.Thread(target=_wait, args=(stop,), daemon=True)
    earlier.start()
    before = set(threading.enumerate())
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(time.sleep, 0.0).result(timeout=5.0)
        try:
            assert left_running(before, wait_seconds=0.05) == []
        finally:
            stop.set()
            earlier.join(5.0)
