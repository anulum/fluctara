# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual exit at the Studio publication boundary
"""Kill real publisher processes around encrypted retention without replacing their output."""

import subprocess
import sys
from pathlib import Path

import pytest

from fluctara.studio.export_recovery import recover_studio_export
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores

_CRASHED_PUBLISHER = """
import os,sys,time
from pathlib import Path
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_render import render_studio_export
database,root,operation,stage=sys.argv[1:]
ledger=ResourceLedger(database);results=ResourceResults(database);jobs=StudioExportStore(database)
owner=jobs.dispatch_owner(operation)
with resource_worker_guard(database) as identity:
    worker=ledger.start(owner,operation,guard_identity=identity,within=jobs.dispatch_custody())
    assert worker is not None
    def checkpoint():
        if time.monotonic()>deadline:raise TimeoutError('Synthetic child render budget expired')
    deadline=time.monotonic()+120
    rendered=render_studio_export(operation,jobs.manifest(owner,operation),Path(root)/operation,
        checkpoint=checkpoint,max_master_bytes=2**20,codec_seconds=120)
    jobs.prepare_receipt(owner,operation,worker,rendered.receipt)
    if stage=='after-publish':
        with rendered.path.open('rb') as source:
            results.publish_stream(owner,operation,worker,iter(lambda:source.read(262144),b''),
                rendered.receipt.media_type)
    os._exit(23)
"""


@pytest.mark.parametrize("stage", ["before-publish", "after-publish"])
def test_real_process_exit_recovers_original_publication_boundary_without_rerender(
    stores: WorkerStores,
    stage: str,
) -> None:
    """Hard exit preserves prepared custody; verified publication wins cancellation.

    Parameters
    ----------
    stores : WorkerStores
        Real original admission, kernel custody and encrypted result store.
    stage : str
        Exit before or after actual encrypted publication, before settlement.
    """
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
            stage,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )
    assert exited.returncode == 23, exited.stderr.decode()
    assert stores.ledger.get("owner", operation).status == "started"
    prepared = stores.jobs.prepared_receipt("owner", operation)
    assert prepared is not None
    master = Path(stores.runtime.export_root) / operation / "master.wav"
    original = master.read_bytes()
    stores.jobs.request_cancel(stores.ledger, "owner", operation)
    recovered = recover_studio_export(
        stores.ledger, stores.results, stores.jobs, "owner", operation
    )
    assert recovered.state == ("succeeded" if stage == "after-publish" else "cancelled")
    assert master.read_bytes() == original
    assert not stores.worker.run_once()
    if stage == "after-publish":
        retained, data = stores.results.read("owner", operation)
        assert data == original and retained.sha256 == prepared.artifact.artifact_sha256
        assert stores.ledger.usage("owner", "exports", now=100).succeeded == 1
    else:
        assert stores.ledger.usage("owner", "exports", now=100).started == 0
        with pytest.raises(KeyError):
            stores.results.receipt("owner", operation)
