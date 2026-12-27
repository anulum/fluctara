# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Parallel bounded Studio export rendering and crash re-lease tests
"""Verify multi-slot parallel export rendering, per-job CPU/memory bounds, and crash re-leasing."""

from __future__ import annotations

import os
import resource
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, suppress
from pathlib import Path

import pytest

from fluctara.billing.resource_ledger import ResourceConflict, ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import (
    inheritable_resource_worker_guard,
    resource_worker_guard,
)
from fluctara.studio.export_attempts import record_studio_export_attempt
from fluctara.studio.export_leases import (
    POSTGRESQL_SKIP_LOCKED_CLAIM_SQL,
    mark_studio_export_clean_exit,
    re_lease_custody,
    read_studio_export_lease,
    started_operations_for_slot,
    studio_export_slot_path,
    studio_export_workspace,
    unstarted_attempts_for_slot,
)
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_runtime import MAX_CONCURRENT_EXPORTS, StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_worker import StudioExportWorker
from tests.integration.test_studio_export_worker import WorkerStores, admitted


def _open_stores(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    max_concurrent_exports: int = 1,
    job_seconds: int = 120,
    max_cpu_seconds: int | None = None,
    max_memory_bytes: int | None = None,
    max_crash_re_leases: int = 1,
    max_duration_s: int = 300,
    max_master_bytes: int = 128 * 2**20,
) -> WorkerStores:
    """Open isolated durable Studio export stores with explicit concurrency and resource bounds."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-export-parallel-key")
    runtime = StudioExportRuntime(
        billing_path=str(tmp_path / "billing.db"),
        export_root=str(tmp_path / "exports"),
        job_seconds=job_seconds,
        max_concurrent_exports=max_concurrent_exports,
        max_cpu_seconds=max_cpu_seconds,
        max_memory_bytes=max_memory_bytes,
        max_crash_re_leases=max_crash_re_leases,
        max_duration_s=max_duration_s,
        max_master_bytes=max_master_bytes,
    )
    ledger = ResourceLedger(runtime.billing_path)
    results = ResourceResults(runtime.billing_path)
    jobs = StudioExportStore(runtime.billing_path)
    worker = StudioExportWorker(runtime, ledger, results, jobs)
    ledger.technical_window("owner", now=100)
    return WorkerStores(runtime, ledger, results, jobs, worker)


def _close_stores(stores: WorkerStores) -> None:
    """Stop the worker cleanly and close all billing connections."""
    try:
        assert stores.worker.stop(cancel=True, timeout=60)
    finally:
        stores.jobs.close()
        stores.results.close()
        stores.ledger.close()


def _live_export_children() -> dict[int, list[bytes]]:
    """Observe live child PIDs running ``export_worker_bootstrap`` from kernel procfs."""
    live: dict[int, list[bytes]] = {}
    for children_file in Path("/proc/self/task").glob("*/children"):
        try:
            pids = children_file.read_text().split()
        except FileNotFoundError, ProcessLookupError:
            # The thread exited between the glob and the read.
            continue
        for pid_str in pids:
            try:
                argv = (Path("/proc") / pid_str / "cmdline").read_bytes().split(b"\0")
            except FileNotFoundError, ProcessLookupError:
                # The child exited between listing and reading: procfs answers ESRCH.
                continue
            if b"fluctara.studio.export_worker_bootstrap" in argv:
                live[int(pid_str)] = argv
    return live


def test_live_export_children_skips_a_child_that_exits_while_it_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A child that exits between listing and reading is skipped, not raised."""

    def listed_child(self: Path, *args: object, **kwargs: object) -> str:
        del self, args, kwargs
        return "999999"

    def exited_child(self: Path) -> bytes:
        raise ProcessLookupError(3, "No such process", str(self))

    monkeypatch.setattr(Path, "read_text", listed_child)
    monkeypatch.setattr(Path, "read_bytes", exited_child)
    assert _live_export_children() == {}


def _wait_for_child_pid(
    stores: WorkerStores,
    operation_id: str,
    *,
    exclude_pids: set[int] | None = None,
    timeout_s: float = 15.0,
) -> int:
    """Wait until a live bootstrap child owns ``operation_id`` in ``running`` state."""
    excluded = exclude_pids or set()
    deadline = time.monotonic() + timeout_s
    op_bytes = operation_id.encode()
    while time.monotonic() < deadline:
        for pid, argv in _live_export_children().items():
            if (
                pid not in excluded
                and op_bytes in argv
                and stores.jobs.job("owner", operation_id).state == "running"
            ):
                return pid
        time.sleep(0.01)
    raise AssertionError(f"No live child observed for operation {operation_id}")


def test_parallel_workers_render_n_jobs_concurrently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three parallel slots execute three admitted exports concurrently and finish every output."""
    stores = _open_stores(tmp_path, monkeypatch, max_concurrent_exports=3, job_seconds=120)
    try:
        ops = [admitted(stores, key=f"parallel-{idx}", duration=120.0) for idx in range(3)]
        assert stores.worker.notify()
        # Verify all three named controller threads started.
        thread_names = {t.name for t in threading.enumerate()}
        assert {
            "studio-export-controller",
            "studio-export-controller-1",
            "studio-export-controller-2",
        } <= thread_names

        peak_children = 0
        peak_running_jobs = 0
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            live = _live_export_children()
            peak_children = max(peak_children, len(live))
            states = [stores.jobs.job("owner", op).state for op in ops]
            peak_running_jobs = max(peak_running_jobs, sum(1 for st in states if st == "running"))
            if all(st == "succeeded" for st in states):
                break
            time.sleep(0.01)

        assert peak_children >= 2, f"expected parallel children >= 2, observed {peak_children}"
        assert peak_running_jobs >= 2, f"expected >= 2 running jobs, observed {peak_running_jobs}"
        for op in ops:
            job = stores.jobs.job("owner", op)
            assert job.state == "succeeded" and job.receipt is not None
            receipt, payload = stores.results.read("owner", op)
            assert receipt.size == len(payload) > 44
        assert stores.ledger.usage("owner", "exports", now=100).succeeded == 3
    finally:
        _close_stores(stores)


def test_killed_worker_job_is_re_leased_once_and_second_kill_settles_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A SIGKILLed worker's job is re-leased once into attempt-2; a second kill fails terminally."""
    stores = _open_stores(
        tmp_path,
        monkeypatch,
        max_concurrent_exports=1,
        job_seconds=120,
        max_crash_re_leases=1,
    )
    try:
        # Part A: Single SIGKILL -> re-leased once -> Attempt 2 completes cleanly.
        op1 = admitted(stores, key="crash-recover-once", duration=120.0)
        assert stores.worker.notify()
        pid1 = _wait_for_child_pid(stores, op1)
        os.kill(pid1, signal.SIGKILL)

        pid2 = _wait_for_child_pid(stores, op1, exclude_pids={pid1})
        assert pid2 != pid1
        deadline = time.monotonic() + 300
        while stores.jobs.job("owner", op1).state != "succeeded" and time.monotonic() < deadline:
            time.sleep(0.02)
        job1 = stores.jobs.job("owner", op1)
        assert job1.state == "succeeded" and job1.receipt is not None
        lease1 = read_studio_export_lease(stores.runtime.billing_path, op1)
        assert lease1 is not None and lease1.lease_count == 2
        assert (Path(stores.runtime.export_root) / f"{op1}.attempt-2").is_dir()

        # Part B: Two consecutive SIGKILLs exhaust max_crash_re_leases=1 -> terminal failed.
        op2 = admitted(stores, key="crash-twice-terminal", duration=300.0)
        assert stores.worker.notify()
        first_pid = _wait_for_child_pid(stores, op2)
        os.kill(first_pid, signal.SIGKILL)
        second_pid = _wait_for_child_pid(stores, op2, exclude_pids={first_pid})
        assert second_pid != first_pid
        os.kill(second_pid, signal.SIGKILL)

        deadline = time.monotonic() + 300
        while stores.jobs.job("owner", op2).state not in {"failed", "succeeded"} and (
            time.monotonic() < deadline
        ):
            time.sleep(0.02)
        job2 = stores.jobs.job("owner", op2)
        assert job2.state == "failed" and job2.failure is not None
        lease2 = read_studio_export_lease(stores.runtime.billing_path, op2)
        assert lease2 is not None and lease2.lease_count == 2
        assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
        assert stores.ledger.usage("owner", "exports", now=100).started == 0
        assert stores.ledger.usage("owner", "exports", now=100).succeeded == 1
    finally:
        _close_stores(stores)


def _child_cpu_seconds() -> float:
    """Return cumulative user and system CPU seconds consumed by reaped child processes."""
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return float(usage.ru_utime + usage.ru_stime)


def _install_worker_cpu_burner(
    burner_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    target_cpu_seconds: float,
) -> None:
    """Install a child-only ``sitecustomize`` hook that burns deterministic per-process CPU.

    The hook imports only standard-library modules at interpreter startup so
    ``export_worker_bootstrap`` still arms ``SIGALRM``, ``RLIMIT_CPU`` and
    ``RLIMIT_AS`` before any renderer dependency is imported. Once
    ``export_worker_execute`` imports ``fluctara.studio.export_render``, the
    original module is executed unchanged on disk (preserving its measured
    renderer digest) and ``render_studio_export`` is wrapped to execute the
    real render followed by a self-clocked ``time.process_time()`` CPU loop.
    Because ``time.process_time()`` reads the same per-process user+system CPU
    clock enforced by kernel ``RLIMIT_CPU``, the test does not depend on host
    CPU or codec throughput.
    """
    burner_dir.mkdir(parents=True, exist_ok=True)
    sitecustomize = burner_dir / "sitecustomize.py"
    sitecustomize.write_text(
        "\n".join(
            [
                "import importlib.abc",
                "import importlib.machinery",
                "import os",
                "import sys",
                "import time",
                "",
                "_TARGET_ENV = 'FLUCTARA_STUDIO_TEST_CPU_BURN_SECONDS'",
                "_TARGET_MODULE = 'fluctara.studio.export_render'",
                "",
                "class _BurnLoader(importlib.abc.Loader):",
                "    def __init__(self, wrapped):",
                "        self._wrapped = wrapped",
                "",
                "    def create_module(self, spec):",
                "        return self._wrapped.create_module(spec)",
                "",
                "    def exec_module(self, module):",
                "        self._wrapped.exec_module(module)",
                "        orig_render = module.render_studio_export",
                "",
                "        def _burning_render(*args, **kwargs):",
                "            rendered = orig_render(*args, **kwargs)",
                "            target = float(os.environ[_TARGET_ENV])",
                "            acc = 0",
                "            while time.process_time() < target:",
                "                for idx in range(25000):",
                "                    acc ^= (idx * 2654435761) & 0xFFFFFFFF",
                "            if acc == -1:",
                "                raise RuntimeError('unreachable accumulator guard')",
                "            return rendered",
                "",
                "        module.render_studio_export = _burning_render",
                "",
                "    def __getattr__(self, name):",
                "        return getattr(self._wrapped, name)",
                "",
                "class _BurnFinder(importlib.abc.MetaPathFinder):",
                "    def __init__(self):",
                "        self._searching = False",
                "",
                "    def find_spec(self, fullname, path, target=None):",
                "        if fullname != _TARGET_MODULE or self._searching:",
                "            return None",
                "        self._searching = True",
                "        try:",
                "            spec = importlib.machinery.PathFinder.find_spec(fullname, path)",
                "        finally:",
                "            self._searching = False",
                "        if spec is None or spec.loader is None:",
                "            return spec",
                "        spec.loader = _BurnLoader(spec.loader)",
                "        return spec",
                "",
                "if os.environ.get(_TARGET_ENV):",
                "    sys.meta_path.insert(0, _BurnFinder())",
                "",
            ]
        ),
        encoding="utf-8",
    )
    existing_pp = os.environ.get("PYTHONPATH", "")
    updated_pp = f"{burner_dir}{os.pathsep}{existing_pp}" if existing_pp else str(burner_dir)
    monkeypatch.setenv("PYTHONPATH", updated_pp)
    monkeypatch.setenv("FLUCTARA_STUDIO_TEST_CPU_BURN_SECONDS", f"{target_cpu_seconds:.2f}")


def test_per_job_cpu_and_memory_rlimits_are_enforced_by_kernel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kernel RLIMIT_CPU and RLIMIT_AS bounds terminate oversized jobs cleanly without re-lease."""
    # 1. Generous CPU + memory bounds permit a real compressed FLAC export to succeed.
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    ok_stores = _open_stores(
        ok_dir,
        monkeypatch,
        max_cpu_seconds=30,
        max_memory_bytes=4 * 2**30,
        job_seconds=120,
    )
    try:
        ok_op = admitted(ok_stores, key="within-bounds", format_name="flac", duration=0.2)
        assert ok_stores.worker.run_once()
        assert ok_stores.jobs.job("owner", ok_op).state == "succeeded"
    finally:
        _close_stores(ok_stores)

    # 2. Tight RLIMIT_AS (32 MiB) prevents allocation and fails terminally without re-leasing.
    mem_dir = tmp_path / "mem"
    mem_dir.mkdir()
    mem_stores = _open_stores(
        mem_dir,
        monkeypatch,
        max_memory_bytes=32 * 2**20,
        job_seconds=120,
        max_crash_re_leases=1,
    )
    try:
        mem_op = admitted(mem_stores, key="over-memory", duration=0.2)
        assert mem_stores.worker.run_once()
        assert mem_stores.jobs.job("owner", mem_op).state == "failed"
        assert mem_stores.ledger.usage("owner", "exports", now=100).reserved == 0
        assert not mem_stores.worker.run_once()
    finally:
        _close_stores(mem_stores)

    # 3. Tight RLIMIT_CPU (2 s soft / 3 s hard) kills a deterministic 6.0 CPU-second child burner
    # via SIGXCPU well before wall-clock job_seconds, independent of host CPU or codec speed.
    cpu_dir = tmp_path / "cpu"
    cpu_dir.mkdir()
    cpu_stores = _open_stores(
        cpu_dir,
        monkeypatch,
        max_cpu_seconds=2,
        job_seconds=120,
        max_crash_re_leases=1,
    )
    try:
        with monkeypatch.context() as cpu_mp:
            _install_worker_cpu_burner(cpu_dir / "burner_site", cpu_mp, target_cpu_seconds=6.0)
            cpu_op = admitted(cpu_stores, key="over-cpu-direct", format_name="wav", duration=0.2)
            cpu_before = _child_cpu_seconds()
            started = time.monotonic()
            assert cpu_stores.worker.run_once()
            elapsed = time.monotonic() - started
            burned_cpu_s = _child_cpu_seconds() - cpu_before
        assert elapsed < 15.0, (
            f"expected RLIMIT_CPU termination well before 30 s, took {elapsed:.2f}s"
        )
        assert 1.85 <= burned_cpu_s < 4.5, (
            f"expected child CPU termination near 2 s RLIMIT_CPU (target burn 6.0 s), "
            f"measured {burned_cpu_s:.3f}s"
        )
        job = cpu_stores.jobs.job("owner", cpu_op)
        assert job.state == "failed"
        lease = read_studio_export_lease(cpu_stores.runtime.billing_path, cpu_op)
        assert lease is not None and lease.lease_count == 1 and lease.clean_exit is True
        assert cpu_stores.ledger.usage("owner", "exports", now=100).reserved == 0
        assert cpu_stores.ledger.usage("owner", "exports", now=100).started == 0
        assert not cpu_stores.worker.run_once()
    finally:
        _close_stores(cpu_stores)


def test_parallel_slot_crash_recovery_does_not_block_other_running_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killing slot 1's child recovers and re-leases slot 1 while slot 0 keeps running."""
    stores = _open_stores(
        tmp_path,
        monkeypatch,
        max_concurrent_exports=2,
        job_seconds=120,
        max_crash_re_leases=1,
    )
    try:
        long_op = admitted(stores, key="slot-long", duration=300.0)
        short_op = admitted(stores, key="slot-short", duration=60.0)
        assert stores.worker.notify()

        long_pid = _wait_for_child_pid(stores, long_op)
        short_pid = _wait_for_child_pid(stores, short_op)
        assert long_pid != short_pid

        # Kill only short_op's child while long_op stays running on the other slot!
        os.kill(short_pid, signal.SIGKILL)
        re_leased_pid = _wait_for_child_pid(stores, short_op, exclude_pids={short_pid})
        assert re_leased_pid != short_pid

        deadline = time.monotonic() + 300
        while (
            stores.jobs.job("owner", short_op).state != "succeeded" and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        assert stores.jobs.job("owner", short_op).state == "succeeded"
        # Cancel long_op cleanly after proving short_op finished while long_op was active.
        stores.jobs.request_cancel(stores.ledger, "owner", long_op)
    finally:
        _close_stores(stores)


def test_export_runtime_env_leases_and_ledger_requeue_edges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify env bounds, slot paths, SKIP LOCKED SQL, and lease/requeue refusal boundaries."""
    # 1. Runtime environment parsing + validation bounds.
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", str(tmp_path / "env_exports"))
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_WORKERS", "3")
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_CPU_SECONDS", "45")
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_MEMORY_BYTES", str(256 * 2**20))
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_MAX_RELEASES", "2")
    rt = StudioExportRuntime.from_environment(str(tmp_path / "env_billing.db"))
    assert rt.max_concurrent_exports == 3
    assert rt.max_cpu_seconds == 45
    assert rt.max_memory_bytes == 256 * 2**20
    assert rt.max_crash_re_leases == 2

    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_CPU_SECONDS", "")
    monkeypatch.delenv("FLUCTARA_STUDIO_EXPORT_MEMORY_BYTES", raising=False)
    rt_empty = StudioExportRuntime.from_environment(str(tmp_path / "env_billing.db"))
    assert rt_empty.max_cpu_seconds is None and rt_empty.max_memory_bytes is None

    for env_key, bad_val in (
        ("FLUCTARA_STUDIO_EXPORT_WORKERS", "0"),
        ("FLUCTARA_STUDIO_EXPORT_WORKERS", str(MAX_CONCURRENT_EXPORTS + 1)),
        ("FLUCTARA_STUDIO_EXPORT_CPU_SECONDS", "0"),
        ("FLUCTARA_STUDIO_EXPORT_MEMORY_BYTES", "1024"),
        ("FLUCTARA_STUDIO_EXPORT_MAX_RELEASES", "4"),
    ):
        with monkeypatch.context() as mp_ctx:
            mp_ctx.setenv(env_key, bad_val)
            with pytest.raises(ValueError):
                StudioExportRuntime.from_environment(str(tmp_path / "env_billing.db"))

    # 2. Slot path, workspace path, and PostgreSQL SKIP LOCKED SQL contract.
    assert studio_export_slot_path("/var/lib/b.db", 0) == "/var/lib/b.db.studio-export"
    assert studio_export_slot_path("/var/lib/b.db", 2) == "/var/lib/b.db.studio-export.slot-2"
    for bad_slot in (-1, MAX_CONCURRENT_EXPORTS):
        with pytest.raises(ValueError, match="slot index"):
            studio_export_slot_path("/var/lib/b.db", bad_slot)
    assert studio_export_workspace("/var/lib/e", "op-1", 1) == Path("/var/lib/e/op-1")
    assert studio_export_workspace("/var/lib/e", "op-1", 2) == Path("/var/lib/e/op-1.attempt-2")
    assert "FOR UPDATE OF j SKIP LOCKED" in POSTGRESQL_SKIP_LOCKED_CLAIM_SQL

    # 3. Pre-lease-table store queries, slot-1 pre-dispatch recovery, and requeue_abandoned guards.
    edge_dir = tmp_path / "edges"
    edge_dir.mkdir()
    stores = _open_stores(edge_dir, monkeypatch, max_concurrent_exports=2, job_seconds=120)
    try:
        bp = stores.runtime.billing_path
        op_a = admitted(stores, key="edge-a", duration=0.2)
        op_b = admitted(stores, key="edge-b", duration=0.2)
        # Before studio_export_leases table exists: slot 0/1 queries and mark_clean_exit are safe.
        assert read_studio_export_lease(bp, op_a) is None
        mark_studio_export_clean_exit(bp, op_a)
        assert unstarted_attempts_for_slot(bp, 0) == []
        assert unstarted_attempts_for_slot(bp, 1) == []
        assert started_operations_for_slot(bp, 0) == []
        assert started_operations_for_slot(bp, 1) == []

        # Record a slot-1 attempt, exercise allow_claimed_skip=True, and recover on slot 1.
        slot1_path = studio_export_slot_path(bp, 1)
        with inheritable_resource_worker_guard(slot1_path, exclusive=True) as g1:
            assert record_studio_export_attempt(
                bp, "owner", op_a, g1.descriptor, slot_index=1, allow_claimed_skip=True
            )
            assert not record_studio_export_attempt(
                bp, "owner", op_a, g1.descriptor, slot_index=1, allow_claimed_skip=True
            )
            assert unstarted_attempts_for_slot(bp, 1) == [("owner", op_a)]
            assert unstarted_attempts_for_slot(bp, 0) == []
            assert started_operations_for_slot(bp, 1) == []
            assert started_operations_for_slot(bp, 0) == []
        # Slot 1 run_once recovers op_a pre-dispatch failure and dispatches op_b!
        assert stores.worker.run_once(slot_index=1)
        assert stores.jobs.job("owner", op_a).state == "failed"
        assert stores.jobs.job("owner", op_b).state == "succeeded"

        # Test ledger.requeue_abandoned refusal boundaries + slot-guard identity tampering.
        op_c = admitted(stores, key="edge-c", duration=0.2)
        # Cannot requeue reserved op.
        with pytest.raises(ResourceConflict, match="Only started"):
            stores.ledger.requeue_abandoned("owner", op_c, worker="bad")
        with inheritable_resource_worker_guard(slot1_path, exclusive=True) as g1:
            assert record_studio_export_attempt(bp, "owner", op_c, g1.descriptor, slot_index=1)
            with resource_worker_guard(bp) as main_id:
                worker_tok = stores.ledger.start("owner", op_c, guard_identity=main_id)
                assert worker_tok is not None
            # Wrong worker token refuses.
            with pytest.raises(ResourceConflict, match="worker-confirmed"):
                stores.ledger.requeue_abandoned("owner", op_c, worker="wrong-token")
            # Mismatched operation custody refuses.
            with pytest.raises(ResourceConflict, match="does not match"):
                stores.ledger.requeue_abandoned(
                    "owner",
                    op_c,
                    worker=worker_tok,
                    within=re_lease_custody("other-op", max_crash_re_leases=1),
                )
            # Clean-exit marked lease refuses re-lease custody.
            mark_studio_export_clean_exit(bp, op_c)
            with pytest.raises(ResourceConflict, match="exhausted"):
                stores.ledger.requeue_abandoned(
                    "owner",
                    op_c,
                    worker=worker_tok,
                    within=re_lease_custody(op_c, max_crash_re_leases=1),
                )
            # Tampered slot lock identity refuses per-slot recovery.
            with closing(sqlite3.connect(bp)) as db, db:
                db.execute(
                    "UPDATE studio_export_leases SET slot_lock_identity='0:0' WHERE operation_id=?",
                    (op_c,),
                )
            with pytest.raises(ResourceConflict, match="slot guard identity changed"):
                recover_studio_export(
                    stores.ledger,
                    stores.results,
                    stores.jobs,
                    "owner",
                    op_c,
                    export_guard=g1,
                    slot_index=1,
                    allow_re_lease=True,
                )
            # Restore valid slot identity, test published result refuses requeue_abandoned.
            with closing(sqlite3.connect(bp)) as db, db:
                db.execute(
                    "UPDATE studio_export_leases SET slot_lock_identity=?,clean_exit=0 "
                    "WHERE operation_id=?",
                    (g1.identity, op_c),
                )
            stores.results.publish_stream("owner", op_c, worker_tok, iter([b"demo"]), "audio/wav")
            with pytest.raises(ResourceConflict, match="Published resource results"):
                stores.ledger.requeue_abandoned("owner", op_c, worker=worker_tok)

        # Cancelled job refuses re_lease_custody.
        op_d = admitted(stores, key="edge-d", duration=0.2)
        with inheritable_resource_worker_guard(slot1_path, exclusive=True) as g1:
            assert record_studio_export_attempt(bp, "owner", op_d, g1.descriptor, slot_index=1)
            with resource_worker_guard(bp) as main_id:
                tok_d = stores.ledger.start("owner", op_d, guard_identity=main_id)
                assert tok_d is not None
            stores.jobs.request_cancel(stores.ledger, "owner", op_d)
            with pytest.raises(ResourceConflict, match="Cancelled"):
                stores.ledger.requeue_abandoned(
                    "owner",
                    op_d,
                    worker=tok_d,
                    within=re_lease_custody(op_d, max_crash_re_leases=1),
                )
            # Recover op_d cleanly as cancelled while slot 1 guard is held.
            assert (
                recover_studio_export(
                    stores.ledger,
                    stores.results,
                    stores.jobs,
                    "owner",
                    op_d,
                    export_guard=g1,
                    slot_index=1,
                    allow_re_lease=True,
                ).state
                == "cancelled"
            )

        # Legacy unleased started row on slot 0 when lease table already exists.
        op_e = admitted(stores, key="edge-e", duration=0.2)
        with resource_worker_guard(bp) as main_id:
            assert stores.ledger.start("owner", op_e, guard_identity=main_id) is not None
        assert started_operations_for_slot(bp, 0) == [("owner", op_e)]
        assert started_operations_for_slot(bp, 1) == [("owner", op_c)]
        # Slot 0 recovers the legacy unleased row cleanly.
        assert not stores.worker.run_once(slot_index=0)
        assert stores.jobs.job("owner", op_e).state == "failed"

        # Pre-dispatch attempt on slot 0 without a lease row (legacy shape) recovers cleanly.
        op_f = admitted(stores, key="edge-f", duration=0.2)
        with inheritable_resource_worker_guard(
            studio_export_slot_path(bp, 0), exclusive=True
        ) as g0:
            with closing(sqlite3.connect(bp)) as db, db:
                db.execute("INSERT INTO studio_export_attempts VALUES (?,?)", (op_f, g0.identity))
            assert unstarted_attempts_for_slot(bp, 0) == [("owner", op_f)]
        assert not stores.worker.run_once(slot_index=0)
        assert stores.jobs.job("owner", op_f).state == "failed"

        # Direct requeue_abandoned without a dependent custody callback resets status cleanly.
        op_g = admitted(stores, key="edge-g", duration=0.2)
        with resource_worker_guard(bp) as main_id:
            tok_g = stores.ledger.start("owner", op_g, guard_identity=main_id)
            assert tok_g is not None
        requeued = stores.ledger.requeue_abandoned("owner", op_g, worker=tok_g)
        assert requeued.status == "reserved"
        stores.jobs.request_cancel(stores.ledger, "owner", op_g)

        # Multi-slot claim returns False cleanly when every observed candidate is cancelled.
        op_h = admitted(stores, key="edge-h", duration=0.2)
        orig_pending = stores.jobs.pending

        def _cancel_after_observe(ledger: ResourceLedger, *, limit: int = 25) -> list[object]:
            items = orig_pending(ledger, limit=limit)
            stores.jobs.request_cancel(stores.ledger, "owner", op_h)
            return list(items)

        with monkeypatch.context() as mp_ctx:
            mp_ctx.setattr(stores.jobs, "pending", _cancel_after_observe)
            assert not stores.worker.run_once(slot_index=0)
        assert stores.jobs.job("owner", op_h).state == "cancelled"

        # Calling bootstrap CLI with malformed --runtime JSON ignores limits and exits via execute.
        bad_rt = subprocess.run(
            [
                sys.executable,
                "-m",
                "fluctara.studio.export_worker_bootstrap",
                "5",
                "--runtime",
                "not-json",
                "--operation",
                "none",
                "--guard",
                "999",
            ],
            capture_output=True,
            timeout=300,
        )
        assert bad_rt.returncode != 0
        list_rt = subprocess.run(
            [
                sys.executable,
                "-m",
                "fluctara.studio.export_worker_bootstrap",
                "5",
                "--runtime",
                "[]",
                "--operation",
                "none",
                "--guard",
                "999",
            ],
            capture_output=True,
            timeout=300,
        )
        assert list_rt.returncode != 0
    finally:
        _close_stores(stores)


def test_parallelism_downsize_two_to_one_recovers_higher_slot_started_and_unstarted_leases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restarting from 2 workers down to 1 recovers abandoned slot-1 leases cleanly."""
    from fluctara.studio.export_leases import orphaned_lease_slots

    stores_two = _open_stores(
        tmp_path, monkeypatch, max_concurrent_exports=2, max_crash_re_leases=0
    )
    try:
        # Admit two real reservations and simulate slot 1 holding (a) a started job
        # and (b) an unstarted launch attempt, then abandoning its kernel guards.
        op_started = admitted(stores_two, key="downsize-started", duration=0.5)
        op_unstarted = admitted(stores_two, key="downsize-unstarted", duration=0.5)

        slot1_path = studio_export_slot_path(stores_two.runtime.billing_path, 1)
        with (
            inheritable_resource_worker_guard(slot1_path, exclusive=True) as slot1_guard,
            resource_worker_guard(stores_two.runtime.billing_path) as main_guard,
        ):
            assert record_studio_export_attempt(
                stores_two.runtime.billing_path,
                "owner",
                op_started,
                slot1_guard.descriptor,
                slot_index=1,
            )
            assert stores_two.ledger.start(
                "owner",
                op_started,
                guard_identity=main_guard,
            )
            assert record_studio_export_attempt(
                stores_two.runtime.billing_path,
                "owner",
                op_unstarted,
                slot1_guard.descriptor,
                slot_index=1,
            )
        # Guards are now closed (simulating crashed slot-1 child).
        assert orphaned_lease_slots(stores_two.runtime.billing_path, 1) == [1]

        # Recreate worker downsized to 1 slot (max_crash_re_leases=0 -> settles terminally
        # and releases charged reservations without stranding slot 1).
        runtime_one = StudioExportRuntime(
            billing_path=stores_two.runtime.billing_path,
            export_root=stores_two.runtime.export_root,
            job_seconds=120,
            max_concurrent_exports=1,
            max_crash_re_leases=0,
        )
        worker_one = StudioExportWorker(
            runtime_one, stores_two.ledger, stores_two.results, stores_two.jobs
        )
        assert worker_one.run_once(slot_index=0) is False

        assert stores_two.jobs.job("owner", op_started).state == "failed"
        assert stores_two.ledger.get("owner", op_started).status == "released"
        assert stores_two.jobs.job("owner", op_unstarted).state == "failed"
        assert stores_two.ledger.get("owner", op_unstarted).status == "released"
        assert orphaned_lease_slots(runtime_one.billing_path, 1) == []

        # Also prove re-leasing across a 2-to-1 downsize (max_crash_re_leases=1):
        # a crashed slot-1 job is re-queued under slot 1's guard and immediately
        # dispatched and completed by slot 0.
        op_requeue = admitted(stores_two, key="downsize-requeue", duration=0.5)
        with (
            inheritable_resource_worker_guard(slot1_path, exclusive=True) as slot1_guard,
            resource_worker_guard(stores_two.runtime.billing_path) as main_guard,
        ):
            assert record_studio_export_attempt(
                stores_two.runtime.billing_path,
                "owner",
                op_requeue,
                slot1_guard.descriptor,
                slot_index=1,
            )
            assert stores_two.ledger.start(
                "owner",
                op_requeue,
                guard_identity=main_guard,
            )

        runtime_one_retry = StudioExportRuntime(
            billing_path=stores_two.runtime.billing_path,
            export_root=stores_two.runtime.export_root,
            job_seconds=120,
            max_concurrent_exports=1,
            max_crash_re_leases=1,
        )
        worker_retry = StudioExportWorker(
            runtime_one_retry, stores_two.ledger, stores_two.results, stores_two.jobs
        )
        assert worker_retry.run_once(slot_index=0) is True
        settled = stores_two.jobs.job("owner", op_requeue)
        assert settled.state == "succeeded"
        lease = read_studio_export_lease(runtime_one_retry.billing_path, op_requeue)
        assert lease is not None
        assert lease.slot_index == 0
        assert lease.lease_count == 2
        assert orphaned_lease_slots(runtime_one_retry.billing_path, 1) == []
    finally:
        _close_stores(stores_two)


def test_downsize_with_live_inherited_higher_slot_child_respects_reduced_capacity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A restart with fewer workers counts live higher-slot children toward reduced capacity."""
    from fluctara.billing.resource_workers import inheritable_resource_worker_guard
    from fluctara.studio.export_leases import orphaned_lease_slots, studio_export_slot_path

    stores_two = _open_stores(
        tmp_path, monkeypatch, max_concurrent_exports=2, max_crash_re_leases=0
    )
    live_child: subprocess.Popen[bytes] | None = None
    try:
        op_slot1 = admitted(stores_two, key="downsize-live-slot1", duration=0.5)
        op_waiting = admitted(stores_two, key="downsize-live-waiting", duration=0.5)

        # Launch a real child holding slot 1's inherited exclusive guard and an active
        # started export lease, then pause it via SIGSTOP to keep the transition window open.
        slot1_path = studio_export_slot_path(stores_two.runtime.billing_path, 1)
        ready_file = tmp_path / "slot1_live.ready"
        with inheritable_resource_worker_guard(slot1_path, exclusive=True) as slot1_guard:
            assert record_studio_export_attempt(
                stores_two.runtime.billing_path,
                "owner",
                op_slot1,
                slot1_guard.descriptor,
                slot_index=1,
            )
            with resource_worker_guard(stores_two.runtime.billing_path) as main_guard:
                assert stores_two.ledger.start(
                    "owner",
                    op_slot1,
                    guard_identity=main_guard,
                )
            helper_code = (
                "import pathlib, sys, time; "
                "pathlib.Path(sys.argv[1]).write_text('ready', encoding='utf-8'); "
                "time.sleep(30)"
            )
            live_child = subprocess.Popen(
                [sys.executable, "-c", helper_code, str(ready_file)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                pass_fds=(slot1_guard.descriptor,),
            )
        deadline = time.monotonic() + 300
        while not ready_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready_file.exists()
        os.kill(live_child.pid, signal.SIGSTOP)

        # 2-to-1 downsize: slot 1 is still live (busy_orphans=1), so slot 0 must yield
        # and NOT launch a second renderer while the inherited slot-1 child holds its guard.
        assert orphaned_lease_slots(stores_two.runtime.billing_path, 1) == [1]
        runtime_one = StudioExportRuntime(
            billing_path=stores_two.runtime.billing_path,
            export_root=stores_two.runtime.export_root,
            job_seconds=120,
            max_concurrent_exports=1,
            max_crash_re_leases=0,
        )
        worker_one = StudioExportWorker(
            runtime_one, stores_two.ledger, stores_two.results, stores_two.jobs
        )
        assert worker_one.run_once(slot_index=0) is False
        assert stores_two.jobs.job("owner", op_waiting).state == "queued"
        assert stores_two.ledger.get("owner", op_waiting).status == "reserved"
        assert stores_two.ledger.get("owner", op_slot1).status == "started"

        # 3-to-2 downsize check (same live child on slot 2 -> max_concurrent_exports=2):
        # verify exact slot ceiling: slot 1 yields when a higher slot is live, while slot 0
        # remains eligible for the single remaining capacity slot.
        op_slot2 = admitted(stores_two, key="downsize-live-slot2", duration=0.5)
        slot2_path = studio_export_slot_path(stores_two.runtime.billing_path, 2)
        with inheritable_resource_worker_guard(slot2_path, exclusive=True) as slot2_guard:
            assert record_studio_export_attempt(
                stores_two.runtime.billing_path,
                "owner",
                op_slot2,
                slot2_guard.descriptor,
                slot_index=2,
            )
            with resource_worker_guard(stores_two.runtime.billing_path) as main_guard:
                assert stores_two.ledger.start(
                    "owner",
                    op_slot2,
                    guard_identity=main_guard,
                )
            runtime_two = StudioExportRuntime(
                billing_path=stores_two.runtime.billing_path,
                export_root=stores_two.runtime.export_root,
                job_seconds=120,
                max_concurrent_exports=2,
                max_crash_re_leases=0,
            )
            worker_two = StudioExportWorker(
                runtime_two, stores_two.ledger, stores_two.results, stores_two.jobs
            )
            # Slot 2 is held by slot2_guard right now -> busy_orphans=1 -> slot 1 must yield!
            assert worker_two.run_once(slot_index=1) is False
            assert stores_two.jobs.job("owner", op_waiting).state == "queued"

        # Resume and terminate the live slot-1 child (and slot-2 guard is now released),
        # so the downsized 1-slot controller recovers the exited higher-slot leases and
        # immediately dispatches and completes the waiting export in slot 0.
        os.kill(live_child.pid, signal.SIGCONT)
        live_child.terminate()
        live_child.wait(timeout=300)
        live_child = None

        assert worker_one.run_once(slot_index=0) is True
        assert stores_two.jobs.job("owner", op_waiting).state == "succeeded"
        assert stores_two.jobs.job("owner", op_slot1).state == "failed"
        assert stores_two.jobs.job("owner", op_slot2).state == "failed"
        assert orphaned_lease_slots(runtime_one.billing_path, 1) == []
    finally:
        if live_child is not None and live_child.poll() is None:
            with suppress(ProcessLookupError):
                os.kill(live_child.pid, signal.SIGCONT)
            live_child.kill()
            live_child.wait(timeout=300)
        _close_stores(stores_two)


def test_bootstrap_cli_enforces_rlimit_cpu_with_direct_sigxcpu_and_measured_margin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct worker bootstrap exits with ``-SIGXCPU`` near ``max_cpu_seconds`` under a burner."""
    # Part A: Measure a real unthrottled 0.2 s FLAC render through the bootstrap CLI.
    baseline_dir = tmp_path / "direct_flac_baseline"
    baseline_dir.mkdir()
    baseline_stores = _open_stores(
        baseline_dir,
        monkeypatch,
        max_cpu_seconds=30,
        job_seconds=120,
        max_crash_re_leases=0,
    )
    try:
        baseline_op = admitted(
            baseline_stores, key="direct-flac-baseline", format_name="flac", duration=0.2
        )
        baseline_cpu_before = _child_cpu_seconds()
        with inheritable_resource_worker_guard(
            studio_export_slot_path(baseline_stores.runtime.billing_path, 0), exclusive=True
        ) as guard:
            assert record_studio_export_attempt(
                baseline_stores.runtime.billing_path, "owner", baseline_op, guard.descriptor
            )
            baseline_res = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "fluctara.studio.export_worker_bootstrap",
                    str(baseline_stores.runtime.job_seconds),
                    "--runtime",
                    baseline_stores.runtime.model_dump_json(),
                    "--operation",
                    baseline_op,
                    "--guard",
                    str(guard.descriptor),
                ],
                capture_output=True,
                pass_fds=(guard.descriptor,),
                timeout=300,
            )
        baseline_flac_cpu_s = _child_cpu_seconds() - baseline_cpu_before
        assert baseline_res.returncode == 0, baseline_res.stderr.decode()
        assert baseline_stores.jobs.job("owner", baseline_op).state == "succeeded"
        assert 0.0 < baseline_flac_cpu_s < 10.0
    finally:
        _close_stores(baseline_stores)

    # Part B: Direct bootstrap invocation under max_cpu_seconds=1 (RLIMIT_CPU=(1, 2)) with a
    # 4.0 CPU-second burner (4.0x soft limit) terminates directly with -SIGXCPU.
    direct_dir = tmp_path / "direct_sigxcpu"
    direct_dir.mkdir()
    direct_stores = _open_stores(
        direct_dir,
        monkeypatch,
        max_cpu_seconds=1,
        job_seconds=120,
        max_crash_re_leases=0,
    )
    try:
        with monkeypatch.context() as direct_mp:
            _install_worker_cpu_burner(
                direct_dir / "burner_site", direct_mp, target_cpu_seconds=4.0
            )
            direct_op = admitted(
                direct_stores, key="direct-sigxcpu", format_name="wav", duration=0.2
            )
            direct_cpu_before = _child_cpu_seconds()
            with inheritable_resource_worker_guard(
                studio_export_slot_path(direct_stores.runtime.billing_path, 0), exclusive=True
            ) as guard:
                assert record_studio_export_attempt(
                    direct_stores.runtime.billing_path, "owner", direct_op, guard.descriptor
                )
                direct_res = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "fluctara.studio.export_worker_bootstrap",
                        str(direct_stores.runtime.job_seconds),
                        "--runtime",
                        direct_stores.runtime.model_dump_json(),
                        "--operation",
                        direct_op,
                        "--guard",
                        str(guard.descriptor),
                    ],
                    capture_output=True,
                    pass_fds=(guard.descriptor,),
                    timeout=300,
                )
            direct_cpu_s = _child_cpu_seconds() - direct_cpu_before
        assert direct_res.returncode == -signal.SIGXCPU
        assert 0.85 <= direct_cpu_s < 3.0, (
            f"expected direct bootstrap SIGXCPU near 1 s RLIMIT_CPU (target burn 4.0 s), "
            f"measured {direct_cpu_s:.3f}s"
        )
        recovered = recover_studio_export(
            direct_stores.ledger, direct_stores.results, direct_stores.jobs, "owner", direct_op
        )
        assert recovered.state == "failed"
        assert direct_stores.ledger.usage("owner", "exports", now=100).reserved == 0
        assert direct_stores.ledger.usage("owner", "exports", now=100).started == 0
    finally:
        _close_stores(direct_stores)
