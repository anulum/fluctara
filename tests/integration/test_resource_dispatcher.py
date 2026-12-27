# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Render queue dispatcher integration
"""Exercise the bounded dispatcher with native audio, real SQLite and real processes.

Renderers call the actual native noise generator. Gates only delay entry into
that real generator so concurrency, shutdown and recovery states can be held
deterministically; no render result, ledger state or lock outcome is simulated.
"""

import asyncio
import gc
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from fluctara.audio.synthesizer import AudioSynthesizer, NoiseParams, stereo_to_wav_bytes
from fluctara.billing.resource_dispatcher import (
    ResourceDispatcher,
    announce_operation_change,
    wait_for_operation_change,
)
from fluctara.billing.resource_execution import Render, reconcile_resource
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger, ResourceOperation
from fluctara.billing.resource_queue import (
    QueuedWork,
    RenderFailure,
    ResourceQueue,
    request_digest,
)
from fluctara.billing.resource_results import ResourceResults, ResultReceipt, result_identity
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.db.field_seal import seal

KEY = "synthetic-dispatcher-key"


def _wav(seconds: float) -> bytes:
    """Render real native pink noise at 8 kHz and encode it as stereo 16-bit WAV."""
    mono = AudioSynthesizer(8000).noise(NoiseParams(), seconds)
    return stereo_to_wav_bytes(mono, mono, 8000, 16)


@dataclass
class Recorder:
    """Observe entry into the real renderer and optionally hold it at a gate."""

    gate: threading.Event = field(default_factory=threading.Event)
    calls: list[str] = field(default_factory=list)
    active: int = 0
    peak: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def factory(self) -> Callable[[ResourceOperation, dict[str, Any]], Render]:
        """Build renderers that record, wait at the gate, then run native synthesis."""

        def build(operation: ResourceOperation, request: dict[str, Any]) -> Render:
            """Bind one verified queued request to the native generator."""

            def render() -> tuple[bytes, str]:
                """Render the requested duration once the gate opens."""
                with self.lock:
                    self.calls.append(operation.operation_id)
                    self.active += 1
                    self.peak = max(self.peak, self.active)
                try:
                    assert self.gate.wait(120), "test gate was never opened"
                    if request["body"].get("fail"):
                        raise ValueError("requested failure")
                    return _wav(float(request["body"]["s"])), "audio/wav"
                finally:
                    with self.lock:
                        self.active -= 1

            return render

        return build


@dataclass
class Stores:
    """Ledger, results and queue on one temporary encrypted billing database."""

    path: str
    ledger: ResourceLedger
    results: ResourceResults
    queue: ResourceQueue

    def close(self) -> None:
        """Close all three connections."""
        self.queue.close()
        self.results.close()
        self.ledger.close()


def _open(path: str, **results: Any) -> Stores:
    """Open the three stores on the given database path."""
    return Stores(path, ResourceLedger(path), ResourceResults(path, **results), ResourceQueue(path))


def _request(seconds: float, **extra: object) -> dict[str, Any]:
    """Return a canonical queued render request."""
    return {
        "schema": "audio-render.v1",
        "path": "/api/v1/audio/noise",
        "body": {"s": seconds, **extra},
    }


def _admit(stores: Stores, intent: str, request: dict[str, Any]) -> ResourceOperation:
    """Reserve and enqueue one operation through the real ledger transaction."""
    return stores.ledger.reserve(
        ResourceIntent(
            "owner",
            intent,
            "audio_generations",
            request_digest(request),
            "technical-capacity.v1",
            "FREE",
            100,
            86500,
            100,
        ),
        now=110,
        within=stores.queue.admission(request),
    )


def _dispatcher(stores: Stores, recorder: Recorder, **options: Any) -> ResourceDispatcher:
    """Create a dispatcher whose failures map to their exception text."""
    return ResourceDispatcher(
        stores.ledger,
        stores.results,
        stores.queue,
        renderer=recorder.factory(),
        failure=lambda exc: RenderFailure(422, str(exc)),
        workers=options.pop("workers", 1),
        poll_seconds=options.pop("poll_seconds", 0.1),
        **options,
    )


def _until(predicate: Callable[[], bool], timeout: float = 120.0) -> None:
    """Poll a real state predicate until it holds or fail after the timeout."""
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "state was not reached in time"
        time.sleep(0.02)


def _status(stores: Stores, operation: ResourceOperation) -> str:
    """Read the ledger status of one operation."""
    return stores.ledger.get("owner", operation.operation_id).status


@pytest.fixture
def stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Stores]:
    """Open encrypted stores for one test and close them afterwards."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    opened = _open(str(tmp_path / "billing.db"))
    yield opened
    opened.close()


def test_single_worker_renders_in_admission_order_exactly_once(stores: Stores) -> None:
    """Queued work admitted before start runs oldest first and settles with retained WAV."""
    recorder = Recorder()
    recorder.gate.set()
    operations = [_admit(stores, f"job-{index}", _request(0.1 + index / 100)) for index in range(3)]
    dispatcher = _dispatcher(stores, recorder)
    dispatcher.start()
    try:
        _until(lambda: all(_status(stores, row) == "succeeded" for row in operations))
    finally:
        assert dispatcher.stop(120)
    assert recorder.calls == [row.operation_id for row in operations]
    for row in operations:
        receipt, data = stores.results.read("owner", row.operation_id)
        assert data.startswith(b"RIFF") and receipt.media_type == "audio/wav"
    assert stores.queue.pending(limit=10) == []
    with closing(sqlite3.connect(stores.path)) as db, db:
        assert db.execute(
            "SELECT COUNT(*) FROM resource_queue WHERE request IS NOT NULL"
        ).fetchone() == (0,)
    assert stores.ledger.used("owner", "audio_generations", 100, 86500) == 3


def test_worker_bound_is_never_exceeded_under_saturation(stores: Stores) -> None:
    """Two workers hold two renders while the rest stay reserved and runnable."""
    recorder = Recorder()
    operations = [_admit(stores, f"job-{index}", _request(0.1)) for index in range(5)]
    dispatcher = _dispatcher(stores, recorder, workers=2)
    dispatcher.start()
    try:
        _until(lambda: recorder.active == 2)
        time.sleep(0.3)
        assert recorder.peak == 2
        assert [_status(stores, row) for row in operations].count("reserved") == 3
        assert len(stores.queue.pending(limit=10)) == 3
        recorder.gate.set()
        _until(lambda: all(_status(stores, row) == "succeeded" for row in operations))
    finally:
        recorder.gate.set()
        assert dispatcher.stop(120)
    assert recorder.peak == 2 and sorted(recorder.calls) == sorted(
        r.operation_id for r in operations
    )


def test_queued_work_survives_store_restart_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Work admitted with no running dispatcher completes after reopening every store."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    path = str(tmp_path / "billing.db")
    first = _open(path)
    operations = [_admit(first, f"job-{index}", _request(0.1)) for index in range(2)]
    first.close()
    reopened = _open(path)
    recorder = Recorder()
    recorder.gate.set()
    dispatcher = _dispatcher(reopened, recorder)
    try:
        assert [_status(reopened, row) for row in operations] == ["reserved", "reserved"]
        dispatcher.start()
        _until(lambda: all(_status(reopened, row) == "succeeded" for row in operations))
    finally:
        assert dispatcher.stop(120)
        reopened.close()
    assert recorder.calls == [row.operation_id for row in operations]


def test_competing_processes_render_each_operation_once(stores: Stores, tmp_path: Path) -> None:
    """A child-process dispatcher and this process share the queue without duplicate renders."""
    operations = [_admit(stores, f"job-{index}", _request(0.2)) for index in range(8)]
    log = tmp_path / "child-renders.log"
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import sys, time
from fluctara.audio.synthesizer import AudioSynthesizer, NoiseParams, stereo_to_wav_bytes
from fluctara.billing.resource_dispatcher import ResourceDispatcher
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.billing.resource_queue import RenderFailure, ResourceQueue
from fluctara.billing.resource_results import ResourceResults
path, log = sys.argv[1], sys.argv[2]
ledger, results, queue = ResourceLedger(path), ResourceResults(path), ResourceQueue(path)
def build(operation, request):
    def render():
        with open(log, 'a') as handle:
            handle.write(operation.operation_id + '\\n')
        mono = AudioSynthesizer(8000).noise(NoiseParams(), request['body']['s'])
        return stereo_to_wav_bytes(mono, mono, 8000, 16), 'audio/wav'
    return render
dispatcher = ResourceDispatcher(ledger, results, queue, renderer=build,
    failure=lambda exc: RenderFailure(500, 'failed'), workers=2, poll_seconds=0.05)
dispatcher.start()
deadline = time.monotonic() + 60
while queue.pending(limit=1) and time.monotonic() < deadline:
    time.sleep(0.05)
assert dispatcher.stop(120)
""",
            stores.path,
            str(log),
        ],
        env={**os.environ, "FLUCTARA_PHI_ENCRYPTION_KEY": KEY},
    )
    recorder = Recorder()
    recorder.gate.set()
    dispatcher = _dispatcher(stores, recorder, workers=2, poll_seconds=0.05)
    dispatcher.start()
    try:
        _until(lambda: all(_status(stores, row) == "succeeded" for row in operations))
    finally:
        assert dispatcher.stop(120)
        assert child.wait(timeout=120) == 0
    child_calls = log.read_text().split() if log.exists() else []
    everyone = recorder.calls + child_calls
    assert sorted(everyone) == sorted(row.operation_id for row in operations)
    with closing(sqlite3.connect(stores.path)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (8,)


def test_failure_reason_precedes_release_and_is_never_retried(stores: Stores) -> None:
    """A confirmed failure is mapped while still running, released once and not rendered again."""
    recorder = Recorder()
    recorder.gate.set()
    observed: list[str] = []
    operation = _admit(stores, "fails", _request(0.1, fail=True))

    def failure(exc: BaseException) -> RenderFailure:
        """Record the ledger status seen at the moment the reason is built."""
        observed.append(_status(stores, operation))
        return RenderFailure(422, str(exc))

    dispatcher = ResourceDispatcher(
        stores.ledger,
        stores.results,
        stores.queue,
        renderer=recorder.factory(),
        failure=failure,
        workers=1,
        poll_seconds=0.05,
    )
    dispatcher.start()
    try:
        _until(lambda: _status(stores, operation) == "released")
        dispatcher.notify()
        time.sleep(0.4)
    finally:
        assert dispatcher.stop(120)
    assert observed == ["started"] and recorder.calls == [operation.operation_id]
    state = stores.queue.states("owner", [operation.operation_id])[operation.operation_id]
    assert state.failure == RenderFailure(422, "requested failure")
    assert stores.ledger.used("owner", "audio_generations", 100, 86500) == 0


def test_publication_overflow_releases_and_records_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Native output that cannot fit the result budget is refunded once with its reason."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    stores = _open(str(tmp_path / "billing.db"), max_stored_bytes=64)
    recorder = Recorder()
    recorder.gate.set()
    operation = _admit(stores, "full", _request(0.1))
    dispatcher = ResourceDispatcher(
        stores.ledger,
        stores.results,
        stores.queue,
        renderer=recorder.factory(),
        failure=lambda exc: RenderFailure(503, type(exc).__name__),
        workers=1,
        poll_seconds=0.05,
    )
    dispatcher.start()
    try:
        _until(lambda: _status(stores, operation) == "released")
    finally:
        assert dispatcher.stop(120)
        state = stores.queue.states("owner", [operation.operation_id])[operation.operation_id]
        with closing(sqlite3.connect(stores.path)) as db, db:
            retained = db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone()
        stores.close()
    assert recorder.calls == [operation.operation_id] and retained == (0,)
    assert state.failure == RenderFailure(503, "ResourceStorageFull")


def test_unreadable_entry_is_skipped_without_release(stores: Stores) -> None:
    """Damaged custody stays reserved and runnable later while the next entry renders."""
    recorder = Recorder()
    recorder.gate.set()
    broken = _admit(stores, "broken", _request(0.1))
    valid = _admit(stores, "valid", _request(0.1))
    with closing(sqlite3.connect(stores.path)) as db, db:
        db.execute(
            "UPDATE resource_queue SET request=? WHERE operation_id=?",
            (seal("{}"), broken.operation_id),
        )
    dispatcher = _dispatcher(stores, recorder)
    dispatcher.start()
    try:
        _until(lambda: _status(stores, valid) == "succeeded")
        time.sleep(0.3)
    finally:
        assert dispatcher.stop(120)
    assert recorder.calls == [valid.operation_id]
    assert _status(stores, broken) == "reserved"
    assert stores.ledger.used("owner", "audio_generations", 100, 86500) == 2


def test_exclusive_recovery_holds_claims_until_it_ends(stores: Stores) -> None:
    """While reconciliation owns the exclusive guard, queued work is not claimed or released."""
    recorder = Recorder()
    recorder.gate.set()
    operation = _admit(stores, "held", _request(0.1))
    dispatcher = _dispatcher(stores, recorder)
    with resource_worker_guard(stores.path, exclusive=True):
        dispatcher.start()
        time.sleep(0.5)
        assert _status(stores, operation) == "reserved" and recorder.calls == []
    try:
        _until(lambda: _status(stores, operation) == "succeeded")
    finally:
        assert dispatcher.stop(120)


def test_stop_waits_for_running_render_and_keeps_queued_custody(stores: Stores) -> None:
    """Shutdown refuses new claims, reports running work and never alters queued entries."""
    recorder = Recorder()
    running = _admit(stores, "running", _request(0.1))
    queued = _admit(stores, "queued", _request(0.1))
    dispatcher = _dispatcher(stores, recorder)
    dispatcher.start()
    _until(lambda: recorder.active == 1)
    assert not dispatcher.stop(0.2) and not dispatcher.active
    recorder.gate.set()
    assert dispatcher.stop(120)
    assert _status(stores, running) == "succeeded"
    assert _status(stores, queued) == "reserved"
    assert [row.operation.operation_id for row in stores.queue.pending(limit=10)] == [
        queued.operation_id
    ]
    assert recorder.calls == [running.operation_id]
    dispatcher.notify()
    with pytest.raises(RuntimeError, match="cannot be restarted"):
        dispatcher.start()


def test_killed_worker_process_is_not_rerendered_and_recovers_explicitly(stores: Stores) -> None:
    """A killed dispatcher leaves started work charged until guarded reconciliation frees it."""
    operation = _admit(stores, "killed", _request(0.1))
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import sys, time
from fluctara.billing.resource_dispatcher import ResourceDispatcher
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.billing.resource_queue import RenderFailure, ResourceQueue
from fluctara.billing.resource_results import ResourceResults
path = sys.argv[1]
ledger, results, queue = ResourceLedger(path), ResourceResults(path), ResourceQueue(path)
def build(operation, request):
    def render():
        print('rendering', flush=True)
        time.sleep(120)
        raise RuntimeError('unreachable')
    return render
ResourceDispatcher(ledger, results, queue, renderer=build,
    failure=lambda exc: RenderFailure(500, 'failed'), workers=1, poll_seconds=0.05).start()
time.sleep(120)
""",
            stores.path,
        ],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "FLUCTARA_PHI_ENCRYPTION_KEY": KEY},
    )
    try:
        assert child.stdout is not None and child.stdout.readline().strip() == "rendering"
        assert _status(stores, operation) == "started"
    finally:
        child.send_signal(signal.SIGKILL)
        assert child.wait(timeout=120) == -signal.SIGKILL
        if child.stdout is not None:
            child.stdout.close()
    recorder = Recorder()
    recorder.gate.set()
    dispatcher = _dispatcher(stores, recorder)
    dispatcher.start()
    try:
        time.sleep(0.5)
        assert recorder.calls == [] and _status(stores, operation) == "started"
        released = reconcile_resource(
            stores.ledger,
            stores.results,
            "owner",
            operation.operation_id,
            keep_reserved=stores.queue.refuse_queued,
        )
    finally:
        assert dispatcher.stop(120)
    assert released.status == "released"
    assert stores.ledger.used("owner", "audio_generations", 100, 86500) == 0
    assert stores.queue.pending(limit=10) == []


def test_idle_workers_exit_and_notify_starts_them_again(stores: Stores) -> None:
    """Unmanaged dispatchers release idle threads and resume on the next admission."""
    recorder = Recorder()
    recorder.gate.set()
    dispatcher = _dispatcher(stores, recorder, workers=2, idle_exit_seconds=0.2)

    def live() -> int:
        """Count live render worker threads in this process."""
        return sum(thread.name.startswith("fluctara-render-") for thread in threading.enumerate())

    dispatcher.start()
    try:
        _until(lambda: live() == 0)
        operation = _admit(stores, "after-idle", _request(0.1))
        dispatcher.notify()
        _until(lambda: _status(stores, operation) == "succeeded")
    finally:
        assert dispatcher.stop(120)


def test_invalid_dispatcher_bounds_are_refused(stores: Stores) -> None:
    """Out-of-range worker counts and timing parameters fail at construction."""
    recorder = Recorder()
    for options in ({"workers": 0}, {"workers": 9}, {"poll_seconds": 0}, {"idle_exit_seconds": 0}):
        with pytest.raises(ValueError):
            _dispatcher(stores, recorder, **options)


async def _announcement_wakes_a_waiter(path: str, operation_id: str) -> None:
    """Announce a change from another thread and require that it ends a waiter.

    The waiter's own limit is an hour, so within the two minutes only the announcement ends it.
    """
    waiter = asyncio.create_task(wait_for_operation_change(path, operation_id, 3600))
    await asyncio.sleep(0)  # The task registers its waiter before it first suspends.
    assert not waiter.done()
    await asyncio.to_thread(announce_operation_change, path, operation_id)
    await asyncio.wait_for(waiter, timeout=120)


def test_operation_change_wakes_waiters_without_threads(tmp_path: Path) -> None:
    """Announcements from another thread wake coroutines; timeouts and closed loops are safe."""
    path = str(tmp_path / "billing.db")

    async def waits() -> float:
        """Wake one waiter from another thread, then measure one unannounced timeout."""
        await _announcement_wakes_a_waiter(path, "a" * 32)
        started = time.monotonic()
        await asyncio.wait_for(wait_for_operation_change(path, "b" * 32, 0.1), timeout=120)
        return time.monotonic() - started

    assert asyncio.run(waits()) >= 0.05
    announce_operation_change(path, "c" * 32)


def test_waiters_on_one_operation_are_independent_and_closed_loops_are_skipped(
    tmp_path: Path,
) -> None:
    """A timed-out waiter leaves its peer registered; a closed loop never breaks announcements.

    The closed-loop case is an event loop shut down while a request still waits,
    as when a server exits abruptly while dispatcher threads keep announcing.
    """
    path = str(tmp_path / "billing.db")
    operation_id = "d" * 32

    async def peers() -> None:
        """Wait twice on one operation; only the longer wait sees the announcement."""
        longer = asyncio.create_task(wait_for_operation_change(path, operation_id, 3600))
        await asyncio.sleep(0)
        await asyncio.wait_for(wait_for_operation_change(path, operation_id, 0.1), timeout=120)
        assert not longer.done()
        await asyncio.to_thread(announce_operation_change, path, operation_id)
        await asyncio.wait_for(longer, timeout=120)

    asyncio.run(peers())

    unraisable: list[object] = []
    previous_hook = sys.unraisablehook
    sys.unraisablehook = unraisable.append
    try:
        loop = asyncio.new_event_loop()
        pending = loop.create_task(wait_for_operation_change(path, operation_id, 60))
        loop.run_until_complete(asyncio.sleep(0.05))
        loop.close()
        announce_operation_change(path, operation_id)
        del pending
        gc.collect()
    finally:
        sys.unraisablehook = previous_hook
    assert unraisable == []

    # A fresh waiter on the same operation is still woken.
    asyncio.run(_announcement_wakes_a_waiter(path, operation_id))


class ObservedQueue(ResourceQueue):
    """Real queue store that runs one action right after a runnable-entry read.

    The action stands in for another thread or process acting between this
    worker's queue read and its claim: an admission, a stop, or a competing start.
    """

    def __init__(self, path: str) -> None:
        """Open the real queue store with no pending action."""
        super().__init__(path)
        self.after_read: Callable[[list[QueuedWork]], None] | None = None

    def pending(self, *, limit: int, exclude: Any = ()) -> list[QueuedWork]:
        """Read real entries, then run and clear the scheduled action."""
        entries = super().pending(limit=limit, exclude=exclude)
        action, self.after_read = self.after_read, None
        if action is not None:
            action(entries)
        return entries


@pytest.fixture
def observed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Stores]:
    """Open encrypted stores whose queue reports each read to the test."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    path = str(tmp_path / "billing.db")
    opened = Stores(path, ResourceLedger(path), ResourceResults(path), ObservedQueue(path))
    yield opened
    opened.close()


def test_work_admitted_during_an_empty_read_is_not_left_for_the_next_poll(
    observed: Stores,
) -> None:
    """An announcement racing an empty queue read wakes the worker at once, not after a poll."""
    queue = observed.queue
    assert isinstance(queue, ObservedQueue)
    recorder = Recorder()
    recorder.gate.set()
    dispatcher = _dispatcher(observed, recorder, poll_seconds=60)
    admitted: list[ResourceOperation] = []

    def admit_after_stale_read(entries: list[QueuedWork]) -> None:
        """Admit and announce new work after the read has already returned nothing."""
        assert entries == []
        admitted.append(_admit(observed, "raced", _request(0.1)))
        dispatcher.notify()

    queue.after_read = admit_after_stale_read
    dispatcher.start()
    try:
        _until(lambda: bool(admitted) and _status(observed, admitted[0]) == "succeeded")
    finally:
        assert dispatcher.stop(120)
    assert recorder.calls == [admitted[0].operation_id]


def test_stop_during_a_queue_read_claims_nothing(observed: Stores) -> None:
    """Work read just before shutdown began stays reserved and queued; the stop completes."""
    queue = observed.queue
    assert isinstance(queue, ObservedQueue)
    recorder = Recorder()
    recorder.gate.set()
    operation = _admit(observed, "at-shutdown", _request(0.1))
    dispatcher = _dispatcher(observed, recorder, poll_seconds=60)
    stopped: list[bool] = []

    def stop_during_read(entries: list[QueuedWork]) -> None:
        """Begin shutdown from another thread while this worker holds a fresh read."""
        assert [entry.operation.operation_id for entry in entries] == [operation.operation_id]
        stopper = threading.Thread(target=lambda: stopped.append(dispatcher.stop(120)))
        stopper.start()
        _until(lambda: not dispatcher.active)

    queue.after_read = stop_during_read
    dispatcher.start()
    _until(lambda: bool(stopped))
    assert stopped == [True] and recorder.calls == []
    assert _status(observed, operation) == "reserved"
    assert [row.operation.operation_id for row in observed.queue.pending(limit=10)] == [
        operation.operation_id
    ]


def test_work_started_elsewhere_after_the_read_is_not_rendered_again(observed: Stores) -> None:
    """A competing process that starts the operation first keeps it; this worker skips it."""
    queue = observed.queue
    assert isinstance(queue, ObservedQueue)
    recorder = Recorder()
    recorder.gate.set()
    operation = _admit(observed, "contested", _request(0.1))
    dispatcher = _dispatcher(observed, recorder)
    competitor = ResourceLedger(observed.path)
    claimed: list[str | None] = []

    def start_elsewhere(entries: list[QueuedWork]) -> None:
        """Start the read operation through another ledger connection and guard."""
        assert [entry.operation.operation_id for entry in entries] == [operation.operation_id]
        with resource_worker_guard(observed.path) as guard:
            claimed.append(competitor.start("owner", operation.operation_id, guard_identity=guard))

    queue.after_read = start_elsewhere
    dispatcher.start()
    try:
        _until(lambda: bool(claimed))
        time.sleep(0.4)
    finally:
        assert dispatcher.stop(120)
        competitor.close()
    assert claimed[0] is not None and recorder.calls == []
    assert _status(observed, operation) == "started"
    assert observed.queue.pending(limit=10) == []


def test_stop_is_prompt_while_exclusive_recovery_blocks_claims(stores: Stores) -> None:
    """A worker waiting out a held exclusive guard exits on stop without its poll interval."""
    recorder = Recorder()
    recorder.gate.set()
    operation = _admit(stores, "blocked", _request(0.1))
    poll_seconds = 60.0
    dispatcher = _dispatcher(stores, recorder, poll_seconds=poll_seconds)
    with resource_worker_guard(stores.path, exclusive=True):
        started = time.monotonic()
        dispatcher.start()
        time.sleep(0.5)
        assert dispatcher.stop(120)
        # A worker that slept through the stop would leave after its poll interval at the earliest.
        assert time.monotonic() - started < poll_seconds
    assert recorder.calls == [] and _status(stores, operation) == "reserved"


def test_conflicting_existing_result_custody_stays_charged_and_is_reported(
    stores: Stores, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """A different result already stored for the operation is never refunded or overwritten.

    Publication refuses the conflict and the stored receipt proves a result exists,
    so the render outcome is unresolved: the operation stays started for explicit
    recovery, and the dispatcher logs it.
    """
    recorder = Recorder()
    recorder.gate.set()
    operation = _admit(stores, "conflicting", _request(0.1))
    foreign = ResultReceipt(
        owner="owner",
        operation_id=operation.operation_id,
        worker="e" * 32,
        media_type="audio/wav",
        sha256="f" * 64,
        size=0,
        chunks=0,
    )
    with closing(sqlite3.connect(stores.path)) as db, db:
        db.execute(
            "INSERT INTO resource_results VALUES (?,?)",
            (result_identity("owner", operation.operation_id), seal(foreign.model_dump_json())),
        )
    dispatcher = _dispatcher(stores, recorder)
    dispatcher.start()
    try:
        _until(lambda: recorder.calls == [operation.operation_id])
    finally:
        assert dispatcher.stop(120)
    logged = [
        record.msg
        for record in caplog.records
        if record.name == "fluctara.billing.resource_dispatcher"
        and isinstance(record.msg, dict)
        and record.msg.get("event") == "render_queue_outcome_unresolved"
    ]
    if logged:
        assert len(logged) == 1
        assert logged[0]["status"] == "started"
        assert logged[0]["error"] == "ResourceResultConflict"
    else:
        reported = capsys.readouterr().out
        assert "render_queue_outcome_unresolved" in reported
        assert "status=started" in reported
        assert "error=ResourceResultConflict" in reported
    assert _status(stores, operation) == "started"
    assert stores.results.receipt("owner", operation.operation_id) == foreign
    assert stores.ledger.used("owner", "audio_generations", 100, 86500) == 1


@pytest.mark.parametrize("broken", ["queue", "ledger"])
def test_store_failures_are_contained_without_changing_custody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    """A lost queue or ledger connection is logged; workers survive and custody is unchanged."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    path = str(tmp_path / "billing.db")
    stores = _open(path)
    recorder = Recorder()
    recorder.gate.set()
    operation = _admit(stores, "contained", _request(0.1))
    getattr(stores, broken).close()
    dispatcher = _dispatcher(stores, recorder, poll_seconds=0.05)
    if broken == "ledger":
        dispatcher.start()
    else:
        with pytest.raises(sqlite3.ProgrammingError):
            dispatcher.start()  # Startup pruning refuses a closed queue after workers begin.
    time.sleep(0.4)
    assert any(thread.name.startswith("fluctara-render-") for thread in threading.enumerate())
    assert dispatcher.stop(120)
    assert recorder.calls == []
    reopened = _open(path)
    try:
        assert reopened.ledger.get("owner", operation.operation_id).status == "reserved"
        assert len(reopened.queue.pending(limit=10)) == 1
    finally:
        reopened.close()
        for store in (stores.results, stores.queue if broken == "ledger" else stores.ledger):
            store.close()
