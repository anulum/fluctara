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
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.thread_custody_support import (
    append_cpu_report,
    cpu_snapshot,
    describe,
    left_running,
    runs_project_code,
    thread_cpu_seconds,
)


def _wait(stop: threading.Event) -> None:
    """Block until ``stop`` is set; a project-code thread target."""
    stop.wait(120.0)


class _ProjectThread(threading.Thread):
    """A ``Thread`` subclass defined in project code, with no target."""

    def __init__(self, stop: threading.Event) -> None:
        """Run until ``stop`` is set."""
        super().__init__(name="project-subclass", daemon=True)
        self._stop_event = stop

    def run(self) -> None:
        """Wait for the stop signal."""
        self._stop_event.wait(120.0)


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
        thread.join(120.0)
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
        thread.join(120.0)


def test_a_thread_that_finishes_within_the_budget_is_not_reported() -> None:
    """The check waits for a thread that is about to finish instead of reporting it."""
    stop = threading.Event()
    before = set(threading.enumerate())
    thread = threading.Thread(target=_wait, args=(stop,), daemon=True)
    thread.start()
    threading.Timer(0.05, stop.set).start()
    # The budget lasts an hour: only a check that ends with the thread returns in time.
    assert left_running(before, wait_seconds=3600.0) == []
    assert not thread.is_alive()


def test_threads_alive_before_the_module_and_library_workers_are_ignored() -> None:
    """Threads that predate the module, and an executor's idle workers, are not reported."""
    stop = threading.Event()
    earlier = threading.Thread(target=_wait, args=(stop,), daemon=True)
    earlier.start()
    before = set(threading.enumerate())
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(time.sleep, 0.0).result(timeout=120)
        try:
            assert left_running(before, wait_seconds=0.05) == []
        finally:
            stop.set()
            earlier.join(120.0)


def _spin(stop: threading.Event) -> None:
    """Burn CPU until ``stop`` is set; a project-code thread target."""
    while not stop.is_set():
        sum(range(1000))


def test_thread_cpu_seconds_reads_a_live_thread_and_nothing_else() -> None:
    """A running busy thread reports CPU time; an unstarted or finished one reports none."""
    stop = threading.Event()
    busy = threading.Thread(target=_spin, args=(stop,), daemon=True)
    assert thread_cpu_seconds(busy) is None
    busy.start()
    try:
        deadline = time.monotonic() + 120
        seconds = thread_cpu_seconds(busy)
        while (seconds is None or seconds < 0.05) and time.monotonic() < deadline:
            time.sleep(0.05)
            seconds = thread_cpu_seconds(busy)
        assert seconds is not None and seconds >= 0.05
        assert busy in cpu_snapshot()
    finally:
        stop.set()
        busy.join(120.0)
    assert thread_cpu_seconds(busy) is None


class _FinishedOverLiveTask(threading.Thread):
    """A thread whose native id names a task that is certainly still alive."""

    @property
    def native_id(self) -> int | None:
        """The calling thread's own task id, which exists in /proc for the whole test."""
        return threading.get_native_id()


def test_a_finished_thread_reports_none_even_while_its_task_entry_lingers() -> None:
    """Liveness decides, not the /proc entry: a joined thread never reports CPU time.

    The kernel can keep a finished thread's task entry readable for a moment after
    join(). Pointing a finished thread at a task that certainly exists, the calling
    thread's own, reproduces that window deterministically.
    """
    finished = _FinishedOverLiveTask()
    finished.start()
    finished.join()

    assert Path(f"/proc/self/task/{finished.native_id}/stat").exists()
    assert thread_cpu_seconds(finished) is None


def test_the_cpu_report_puts_the_busiest_thread_first(tmp_path: Path) -> None:
    """One JSON line per module names each live thread, busiest first, and the main thread's CPU."""
    report = tmp_path / "threads.jsonl"
    stop = threading.Event()
    idle = threading.Thread(target=_wait, args=(stop,), name="idle", daemon=True)
    idle.start()
    start = cpu_snapshot()
    busy = threading.Thread(target=_spin, args=(stop,), name="busy", daemon=True)
    busy.start()
    try:
        deadline = time.monotonic() + 120
        while (thread_cpu_seconds(busy) or 0.0) < 0.05 and time.monotonic() < deadline:
            time.sleep(0.05)
        append_cpu_report(report, "tests/unit/test_x.py", start, 1.5)
        append_cpu_report(report, "tests/unit/test_y.py", cpu_snapshot(), 0.25)
    finally:
        stop.set()
        busy.join(120.0)
        idle.join(120.0)
    first, second = (json.loads(line) for line in report.read_text(encoding="utf-8").splitlines())
    assert first["module"] == "tests/unit/test_x.py"
    assert first["elapsed_seconds"] == 1.5
    assert first["main_cpu_seconds"] >= 0.0
    top = first["threads"][0]
    assert top["thread"].startswith("busy daemon=True target=")
    assert top["started_here"] is True
    assert top["cpu_seconds"] >= 0.05
    idle_row = next(row for row in first["threads"] if row["thread"].startswith("idle "))
    assert idle_row["started_here"] is False
    assert second["module"] == "tests/unit/test_y.py"
