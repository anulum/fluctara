# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Studio pre-dispatch failure and restart custody
"""Exercise kernel-fenced child launch failure without a replacement render."""

import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.billing.resource_ledger import ResourceConflict
from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.billing.resource_workers import (
    ResourceWorkersBusy,
    inheritable_resource_worker_guard,
)
from fluctara.studio.export_attempts import (
    record_studio_export_attempt,
    studio_export_attempt_identity,
    unstarted_studio_export_attempts,
)
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_worker import StudioExportWorker
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores


@pytest.mark.parametrize("executable", ["/usr/bin/false", "/no-such-studio-python"])
def test_real_launch_failure_is_terminal_once_and_other_fifo_work_survives(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch, executable: str
) -> None:
    """Real OS exit/spawn refusal refunds once; restoring the runtime never rerenders it."""
    operation = admitted(stores)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "executable", executable)
        assert stores.worker.run_once()
    job = stores.jobs.job("owner", operation)
    assert job.state == "failed" and job.failure == "Studio export stopped before dispatch"
    assert unstarted_studio_export_attempts(stores.runtime.billing_path) == []
    assert not stores.worker.run_once()
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
    with pytest.raises(KeyError):
        stores.results.receipt("owner", operation)
    next_operation = admitted(stores, key="next-original")
    assert stores.worker.run_once()
    assert stores.jobs.job("owner", next_operation).state == "succeeded"
    assert stores.jobs.job("owner", operation) == job


def test_restart_recovers_durable_launch_and_refuses_duplicate_or_foreign_attempt(
    stores: WorkerStores,
) -> None:
    """A real closed/reopened store retains attempt custody while unrelated queued work survives."""
    operation = admitted(stores)
    untouched = admitted(stores, key="never-launched")
    with inheritable_resource_worker_guard(
        stores.runtime.billing_path + ".studio-export", exclusive=True
    ) as guard:
        assert record_studio_export_attempt(
            stores.runtime.billing_path, "owner", operation, guard.descriptor
        )
        assert (
            studio_export_attempt_identity(stores.runtime.billing_path, "owner", operation)
            == guard.identity
        )
        assert (
            studio_export_attempt_identity(stores.runtime.billing_path, "foreign", operation)
            is None
        )
        assert not record_studio_export_attempt(
            stores.runtime.billing_path, "foreign", operation, guard.descriptor
        )
        with pytest.raises(ResourceConflict):
            record_studio_export_attempt(
                stores.runtime.billing_path, "owner", operation, guard.descriptor
            )
        with pytest.raises(ResourceWorkersBusy):
            recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
        assert unstarted_studio_export_attempts(stores.runtime.billing_path) == [
            ("owner", operation)
        ]
        assert [item.operation.operation_id for item in stores.jobs.pending(stores.ledger)] == [
            untouched
        ]
    assert (
        recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", untouched).state
        == "queued"
    )
    reopened = StudioExportStore(stores.runtime.billing_path)
    restarted = StudioExportWorker(stores.runtime, stores.ledger, stores.results, reopened)
    try:
        assert restarted.run_once()
        assert reopened.job("owner", operation).state == "failed"
        assert reopened.job("owner", untouched).state == "succeeded"
        assert not restarted.run_once()
    finally:
        assert restarted.stop()
        reopened.close()


def test_replaced_launch_guard_preserves_charge_and_original_custody(
    stores: WorkerStores,
) -> None:
    """A named-inode replacement cannot turn uncertain dispatch into an invented refund."""
    operation = admitted(stores)
    path = stores.runtime.billing_path + ".studio-export"
    with inheritable_resource_worker_guard(path, exclusive=True) as guard:
        assert record_studio_export_attempt(
            path.removesuffix(".studio-export"), "owner", operation, guard.descriptor
        )
    lock = Path(path + ".resource-workers.lock")
    original = lock.with_suffix(".retained-original")
    lock.rename(original)
    try:
        with pytest.raises(ResourceConflict, match="guard identity changed"):
            stores.worker.run_once()
        assert stores.jobs.job("owner", operation).state == "queued"
        assert stores.ledger.usage("owner", "exports", now=100).reserved == 1
        assert original.exists()
    finally:
        # Restore the same inode; retain the newly created failed replacement too.
        lock.rename(lock.with_suffix(".refused-replacement"))
        original.rename(lock)
    assert (
        recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation).state
        == "failed"
    )


def test_cancelled_or_missing_reservation_does_not_record_a_launch(stores: WorkerStores) -> None:
    """A real terminal cancellation and a missing identity never receive child attempt custody."""
    operation = admitted(stores)
    assert stores.jobs.request_cancel(stores.ledger, "owner", operation).state == "cancelled"
    with inheritable_resource_worker_guard(
        stores.runtime.billing_path + ".studio-export", exclusive=True
    ) as guard:
        for identity in (operation, "missing"):
            assert not record_studio_export_attempt(
                stores.runtime.billing_path, "owner", identity, guard.descriptor
            )
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM studio_export_attempts").fetchone() == (0,)


def test_requested_startup_cancellation_recovers_without_inventing_a_failure(
    stores: WorkerStores,
) -> None:
    """A persisted cancellation in the launch window is terminal only after kernel quiescence."""
    operation = admitted(stores)
    with inheritable_resource_worker_guard(
        stores.runtime.billing_path + ".studio-export", exclusive=True
    ) as guard:
        assert record_studio_export_attempt(
            stores.runtime.billing_path, "owner", operation, guard.descriptor
        )
        # This is the same durable cancellation update used before retirement releases queued work.
        with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
            db.execute(
                "UPDATE studio_export_jobs SET cancellation_requested=1 WHERE operation_id=?",
                (operation,),
            )
    job = recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
    assert job.state == "cancelled" and job.failure is None
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0


@pytest.mark.parametrize("fault", ["future", "missing", "altered"])
def test_attempt_schema_refuses_mutation_of_existing_custody(
    stores: WorkerStores, fault: str
) -> None:
    """The public store constructor never repairs incompatible launch custody into a retry."""
    operation = admitted(stores)
    with inheritable_resource_worker_guard(
        stores.runtime.billing_path + ".studio-export", exclusive=True
    ) as guard:
        assert record_studio_export_attempt(
            stores.runtime.billing_path, "owner", operation, guard.descriptor
        )
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        if fault == "future":
            db.execute(
                "UPDATE schema_version SET version=2 WHERE component='studio-export-attempts'"
            )
        elif fault == "missing":
            db.execute("DROP TABLE studio_export_attempts")
        else:
            db.execute("ALTER TABLE studio_export_attempts ADD COLUMN unexpected TEXT")
        before = list(db.iterdump())
    with pytest.raises(ResourceSchemaError):
        StudioExportStore(stores.runtime.billing_path)
    with closing(sqlite3.connect(stores.runtime.billing_path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert list(db.iterdump()) == before


_ORPHANED_STARTUP = """
import os,subprocess,sys
from pathlib import Path
from fluctara.billing.resource_workers import inheritable_resource_worker_guard
from fluctara.studio.export_attempts import record_studio_export_attempt
database,runtime,operation,fault,pidfile=sys.argv[1:]
with inheritable_resource_worker_guard(database+'.studio-export',exclusive=True) as guard:
    assert record_studio_export_attempt(database,'owner',operation,guard.descriptor)
    child=subprocess.Popen([sys.executable,'-m','fluctara.studio.export_worker_bootstrap','2',
        '--runtime',runtime,'--operation',operation,'--guard',str(guard.descriptor)],
        env=dict(os.environ,PYTHONPATH=fault+os.pathsep+os.environ.get('PYTHONPATH','')),
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        start_new_session=True,pass_fds=(guard.descriptor,))
    Path(pidfile).write_text(str(child.pid))
    os._exit(23)
"""


def test_orphaned_child_alarm_bounds_real_blocked_dependency_import(
    stores: WorkerStores, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kill the actual launching controller; a startup import fault cannot hold its lease forever.

    Only the child receives a deliberately stalled worker argument-parser import. Successful DSP
    remains the real installed dependency in the existing worker qualification.
    """
    monkeypatch.delenv("PYTHONPATH", raising=False)
    operation = admitted(stores)
    fault = tmp_path / "child-import-fault"
    fault.mkdir()
    entered = tmp_path / "entered-import"
    (fault / "argparse.py").write_text(
        "import time\nfrom pathlib import Path\n"
        f"Path({str(entered)!r}).write_text('started')\ntime.sleep(30)\n"
    )
    pidfile = tmp_path / "orphan.pid"
    parent = subprocess.run(
        [
            sys.executable,
            "-c",
            _ORPHANED_STARTUP,
            stores.runtime.billing_path,
            stores.runtime.model_dump_json(),
            operation,
            str(fault),
            str(pidfile),
        ],
        capture_output=True,
        timeout=120,
    )
    assert parent.returncode == 23, parent.stderr.decode()
    deadline = time.monotonic() + 120
    while not entered.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert entered.read_text() == "started"
    with pytest.raises(ResourceWorkersBusy):
        recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
    while time.monotonic() < deadline:
        try:
            recovered = recover_studio_export(
                stores.ledger, stores.results, stores.jobs, "owner", operation
            )
        except ResourceWorkersBusy:
            time.sleep(0.02)
        else:
            break
    else:
        pytest.fail("Orphan startup lease outlived its independent finite alarm")
    assert recovered.state == "failed"
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
    pid = int(pidfile.read_text())
    process = Path(f"/proc/{pid}/stat")
    assert not process.exists() or process.read_text().split(")", 1)[1].split()[0] == "Z"
    assert not stores.worker.run_once()
