# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real publication quarantine and Studio recovery
"""Keep original results and reservations when prepared provenance cannot verify them."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Literal

import pytest

from fluctara.billing.resource_ledger import ResourceLedger, ResourceOperation
from fluctara.billing.resource_results import ResourceResults
from fluctara.db.field_seal import PHISealCorruption
from fluctara.studio.export_custody import seal_export_receipt
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_store import StudioExportStore
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores
from tests.integration.test_studio_export_worker_publication_exit import _CRASHED_PUBLISHER


@pytest.mark.parametrize("fault", ["missing", "digest", "size"])
def test_published_result_with_invalid_prepared_provenance_remains_charged_and_recoverable(
    stores: WorkerStores, fault: Literal["missing", "digest", "size"]
) -> None:
    """Real post-publication process death never blesses a missing or mismatched receipt."""
    operation = admitted(stores)
    stores.runtime.prepare_storage()
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            _CRASHED_PUBLISHER,
            stores.runtime.billing_path,
            stores.runtime.export_root,
            operation,
            "after-publish",
        ],
        capture_output=True,
        timeout=120,
    )
    assert child.returncode == 23, child.stderr.decode()
    prepared = stores.jobs.prepared_receipt("owner", operation)
    assert prepared is not None
    retained = stores.results.read("owner", operation)
    original_file = Path(stores.runtime.export_root) / operation / "master.wav"
    original_bytes = original_file.read_bytes()
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        original_receipt = db.execute(
            "SELECT receipt FROM studio_export_jobs WHERE operation_id=?", (operation,)
        ).fetchone()[0]
        if fault == "missing":
            altered = None
        else:
            artifact = prepared.artifact.model_copy(
                update={
                    "artifact_sha256": "0" * 64,
                }
                if fault == "digest"
                else {"byte_length": prepared.artifact.byte_length + 1}
            )
            altered = seal_export_receipt(
                "owner", operation, prepared.model_copy(update={"artifact": artifact})
            )
        db.execute(
            "UPDATE studio_export_jobs SET receipt=? WHERE operation_id=?", (altered, operation)
        )
    for _ in range(2):
        with pytest.raises(PHISealCorruption, match="differs from prepared output"):
            recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
        assert stores.ledger.get("owner", operation).status == "started"
        assert stores.ledger.usage("owner", "exports", now=100).started == 1
        assert stores.results.read("owner", operation) == retained
        assert original_file.read_bytes() == original_bytes
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        db.execute(
            "UPDATE studio_export_jobs SET receipt=? WHERE operation_id=?",
            (original_receipt, operation),
        )
    job = recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
    assert job.state == "succeeded" and job.receipt == prepared
    assert stores.results.read("owner", operation) == retained
    assert not stores.worker.run_once()


def test_new_controller_recovers_original_started_publication_before_fifo_dispatch(
    stores: WorkerStores,
) -> None:
    """Restart after post-publication death without replacing the original file."""
    operation = admitted(stores)
    stores.runtime.prepare_storage()
    exited = subprocess.run(
        [
            sys.executable,
            "-c",
            _CRASHED_PUBLISHER,
            stores.runtime.billing_path,
            stores.runtime.export_root,
            operation,
            "after-publish",
        ],
        capture_output=True,
        timeout=120,
    )
    assert exited.returncode == 23, exited.stderr.decode()
    original = stores.results.read("owner", operation)
    assert stores.ledger.get("owner", operation).status == "started"
    assert not stores.worker.run_once()
    assert stores.jobs.job("owner", operation).state == "succeeded"
    assert stores.results.read("owner", operation) == original
    assert stores.ledger.usage("owner", "exports", now=100).succeeded == 1


def test_second_recovery_can_finish_between_initial_observation_and_guard_acquisition(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recheck genuine settlement after fencing, preserving the original file and single charge."""
    operation = admitted(stores)
    stores.runtime.prepare_storage()
    exited = subprocess.run(
        [
            sys.executable,
            "-c",
            _CRASHED_PUBLISHER,
            stores.runtime.billing_path,
            stores.runtime.export_root,
            operation,
            "after-publish",
        ],
        capture_output=True,
        timeout=120,
    )
    assert exited.returncode == 23, exited.stderr.decode()
    original = stores.results.read("owner", operation)
    original_get = stores.ledger.get
    intervened = False

    def observed_then_settled(owner: str, operation_id: str) -> ResourceOperation:
        """After a real read, interleave another real connection's kernel-fenced recovery."""
        nonlocal intervened
        observed = original_get(owner, operation_id)
        if not intervened:
            intervened = True
            assert observed.status == "started"
            other_ledger = ResourceLedger(stores.runtime.billing_path)
            other_results = ResourceResults(stores.runtime.billing_path)
            other_jobs = StudioExportStore(stores.runtime.billing_path)
            try:
                assert (
                    recover_studio_export(
                        other_ledger, other_results, other_jobs, owner, operation_id
                    ).state
                    == "succeeded"
                )
            finally:
                other_jobs.close()
                other_results.close()
                other_ledger.close()
        return observed

    monkeypatch.setattr(stores.ledger, "get", observed_then_settled)
    assert (
        recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation).state
        == "succeeded"
    )
    assert intervened and stores.results.read("owner", operation) == original
    assert stores.ledger.usage("owner", "exports", now=100).succeeded == 1
