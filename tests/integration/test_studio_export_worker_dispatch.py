# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cancellation and stop during actual dispatch
"""Interleave public lifecycle operations with real queue reads and launch custody."""

import pytest

from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.studio.export_attempts import record_studio_export_attempt
from fluctara.studio.export_store import QueuedStudioExport
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores


def test_stop_after_actual_fifo_read_preserves_unlaunched_reservation(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A genuine stop between observation and launch starts no child and preserves queued input."""
    operation = admitted(stores)
    original_pending = stores.jobs.pending

    def observed_then_stopped(
        ledger: ResourceLedger, *, limit: int = 25
    ) -> list[QueuedStudioExport]:
        """Read actual FIFO custody, then request the public stop before launch proceeds."""
        observed = original_pending(ledger, limit=limit)
        assert len(observed) == 1 and observed[0].operation.operation_id == operation
        assert stores.worker.stop(timeout=0)
        return observed

    monkeypatch.setattr(stores.jobs, "pending", observed_then_stopped)
    assert not stores.worker.run_once()
    assert stores.jobs.job("owner", operation).state == "queued"
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 1
    with pytest.raises(KeyError):
        stores.results.receipt("owner", operation)


def test_cancel_after_actual_fifo_read_refuses_launch_without_new_attempt(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Actual terminal cancellation wins admission without dispatching or refunding twice."""
    operation = admitted(stores)
    observed = False

    def cancelled_before_attempt(path: str, owner: str, operation_id: str, descriptor: int) -> bool:
        """Cancel the real queued job, then run the real guarded launch transaction."""
        nonlocal observed
        assert path == stores.runtime.billing_path and operation_id == operation
        assert stores.jobs.request_cancel(stores.ledger, owner, operation_id).state == "cancelled"
        observed = True
        return record_studio_export_attempt(path, owner, operation_id, descriptor)

    monkeypatch.setattr(
        "fluctara.studio.export_worker.record_studio_export_attempt", cancelled_before_attempt
    )
    assert not stores.worker.run_once()
    assert observed and stores.jobs.job("owner", operation).state == "cancelled"
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
    with pytest.raises(KeyError):
        stores.results.receipt("owner", operation)
