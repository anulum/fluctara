# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual execution publication races
"""Keep real native output and encrypted publication subordinate to verified settlement."""

from collections.abc import Iterable
from pathlib import Path

import pytest

from fluctara.billing.resource_results import ResourceResults, ResultReceipt
from fluctara.billing.resource_workers import ResourceWorkerGuard
from fluctara.contracts.studio_export import StudioExportReceipt
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_render import StudioExportRenderError
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_worker_execute import StudioExportCancelled, execute_studio_export
from tests.integration.test_studio_export_execution_custody import (
    execution_guard as execution_guard,
)
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores

# Worker execution owns SIGALRM; retain pytest's configured deadline on its thread timer.
pytestmark = pytest.mark.timeout(method="thread")


def test_cancel_after_preparing_native_output_prevents_encrypted_publication(
    stores: WorkerStores, execution_guard: ResourceWorkerGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancellation preserves the measured master without publishing or refunding live work.

    Parameters
    ----------
    stores : WorkerStores
        Real admitted job and encrypted custody.
    execution_guard : ResourceWorkerGuard
        Actual export lease, retained through recovery.
    monkeypatch : pytest.MonkeyPatch
        Restores public receipt preparation after the interleaved cancellation.
    """
    operation = admitted(stores)
    original = StudioExportStore.prepare_receipt

    def prepared_then_cancelled(
        jobs: StudioExportStore,
        owner: str,
        operation_id: str,
        worker: str,
        receipt: StudioExportReceipt,
    ) -> None:
        """Persist actual provenance before requesting cancellation of its running job.

        Parameters
        ----------
        jobs : StudioExportStore
            Real execution-owned encrypted custody connection.
        owner, operation_id, worker : str
            Actual admitted owner, identity and private dispatch credential.
        receipt : StudioExportReceipt
            Measured native master provenance.
        """
        original(jobs, owner, operation_id, worker, receipt)
        assert jobs.request_cancel(stores.ledger, owner, operation_id).state == "running"

    monkeypatch.setattr(StudioExportStore, "prepare_receipt", prepared_then_cancelled)
    with pytest.raises(StudioExportCancelled, match="cancellation requested"):
        execute_studio_export(stores.runtime, operation, execution_guard.descriptor)
    prepared = stores.jobs.prepared_receipt("owner", operation)
    assert prepared is not None
    master = Path(stores.runtime.export_root) / operation / "master.wav"
    original_bytes = master.read_bytes()
    assert len(original_bytes) == prepared.artifact.byte_length > 44
    assert stores.ledger.usage("owner", "exports", now=100).started == 1
    with pytest.raises(KeyError):
        stores.results.receipt("owner", operation)
    recovered = recover_studio_export(
        stores.ledger, stores.results, stores.jobs, "owner", operation, export_guard=execution_guard
    )
    assert recovered.state == "cancelled" and master.read_bytes() == original_bytes
    assert stores.ledger.usage("owner", "exports", now=100).started == 0


def test_faulted_publication_receipt_cannot_settle_but_actual_custody_recovers(
    stores: WorkerStores, execution_guard: ResourceWorkerGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A negative returned digest refuses settlement; recovery verifies original retained bytes.

    Parameters
    ----------
    stores : WorkerStores
        Real native renderer and encrypted publication stores.
    execution_guard : ResourceWorkerGuard
        Actual export lease held through execution and recovery.
    monkeypatch : pytest.MonkeyPatch
        Restores the public publisher after faulting only its returned metadata.
    """
    operation = admitted(stores)
    original = ResourceResults.publish_stream

    def changed_receipt(
        results: ResourceResults,
        owner: str,
        operation_id: str,
        worker: str,
        chunks: Iterable[bytes],
        media_type: str,
        *,
        headers: dict[str, str] | None = None,
        require_admission: bool = True,
    ) -> ResultReceipt:
        """Publish genuine encrypted audio before injecting a negative returned digest.

        Parameters
        ----------
        results : ResourceResults
            Actual execution-owned encrypted result connection.
        owner, operation_id, worker : str
            Original admitted identities and dispatch credential.
        chunks : iterable of bytes
            Genuine master bytes checked for cancellation by the execution owner.
        media_type : str
            Actual frozen output media type.
        headers : dict of str to str or None
            Original validated attachment metadata.
        require_admission : bool
            Preserve actual running-ledger admission validation.

        Returns
        -------
        ResultReceipt
            Faulted return value; persisted custody and bytes remain genuine.
        """
        actual = original(
            results,
            owner,
            operation_id,
            worker,
            chunks,
            media_type,
            headers=headers,
            require_admission=require_admission,
        )
        return actual.model_copy(update={"sha256": "0" * 64})

    monkeypatch.setattr(ResourceResults, "publish_stream", changed_receipt)
    with pytest.raises(StudioExportRenderError, match="differs from measured output"):
        execute_studio_export(stores.runtime, operation, execution_guard.descriptor)
    retained, original_bytes = stores.results.read("owner", operation)
    prepared = stores.jobs.prepared_receipt("owner", operation)
    assert prepared is not None and retained.sha256 == prepared.artifact.artifact_sha256
    assert stores.ledger.usage("owner", "exports", now=100).started == 1
    recovered = recover_studio_export(
        stores.ledger, stores.results, stores.jobs, "owner", operation, export_guard=execution_guard
    )
    assert recovered.state == "succeeded"
    assert stores.results.read("owner", operation)[1] == original_bytes
