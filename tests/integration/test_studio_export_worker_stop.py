# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual Studio controller stop and idle custody
"""Verify public controller stop, idle exit and refusal of actual corrupt queued input."""

import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.studio.export_worker import StudioExportWorker
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores


def test_worker_refuses_a_different_durable_billing_authority(
    stores: WorkerStores, tmp_path: Path
) -> None:
    """A real second ledger cannot silently take over the original job/result authority."""
    foreign = ResourceLedger(str(tmp_path / "other-billing.db"))
    try:
        with pytest.raises(ValueError, match="share durable storage"):
            StudioExportWorker(stores.runtime, foreign, stores.results, stores.jobs)
    finally:
        foreign.close()


@pytest.mark.parametrize("timeout", [-1.0, 61.0, float("inf"), float("nan")])
def test_invalid_stop_budget_preserves_dispatch_for_an_explicit_valid_stop(
    stores: WorkerStores, timeout: float
) -> None:
    """Out-of-contract numeric budgets refuse before changing controller state."""
    with pytest.raises(ValueError, match="stop timeout"):
        stores.worker.stop(timeout=timeout)
    assert stores.worker.stop(timeout=0)
    assert not stores.worker.notify()


def test_stopped_controller_preserves_unlaunched_input_for_a_new_controller(
    stores: WorkerStores,
) -> None:
    """Stopping before dispatch prevents revival and preserves original admission for restart."""
    operation = admitted(stores)
    assert stores.worker.stop(timeout=0)
    assert not stores.worker.run_once() and not stores.worker.notify()
    assert stores.jobs.job("owner", operation).state == "queued"
    fresh = StudioExportWorker(stores.runtime, stores.ledger, stores.results, stores.jobs)
    try:
        assert fresh.run_once()
        assert stores.jobs.job("owner", operation).state == "succeeded"
    finally:
        assert fresh.stop()


def test_empty_controller_exits_after_real_idle_observation(stores: WorkerStores) -> None:
    """A notified real controller with no durable work does not hold a thread indefinitely."""
    before = {thread.ident for thread in threading.enumerate()}
    assert stores.worker.notify()
    controllers = [
        thread
        for thread in threading.enumerate()
        if thread.ident not in before and thread.name == "studio-export-controller"
    ]
    assert len(controllers) == 1
    controllers[0].join(timeout=120)
    assert not controllers[0].is_alive()
    assert stores.worker.stop(timeout=0)


def test_corrupt_original_input_stops_controller_without_refund_or_replacement(
    stores: WorkerStores,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Custody damage ends dispatch with bounded public diagnostics and charged reservation.

    Parameters
    ----------
    stores : WorkerStores
        Original admitted input and actual threaded controller.
    capsys : pytest.CaptureFixture of str
        Actual console output, checked for private custody and traceback leakage.
    caplog : pytest.LogCaptureFixture
        Actual structured records when application startup configured its logging handler.
    """
    operation = admitted(stores)
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        original = db.execute(
            "SELECT manifest FROM studio_export_jobs WHERE operation_id=?", (operation,)
        ).fetchone()[0]
        db.execute(
            "UPDATE studio_export_jobs SET manifest='phi1:corrupt' WHERE operation_id=?",
            (operation,),
        )
    before = {thread.ident for thread in threading.enumerate()}
    capsys.readouterr()
    caplog.clear()
    assert stores.worker.notify()
    controllers = [
        thread
        for thread in threading.enumerate()
        if thread.ident not in before and thread.name == "studio-export-controller"
    ]
    # The actual corruption can make the thread finish before enumeration.
    for thread in controllers:
        thread.join(timeout=120)
        assert not thread.is_alive()
    assert stores.worker.stop(timeout=120)
    diagnostic = capsys.readouterr()
    output = diagnostic.out + diagnostic.err + caplog.text
    assert "studio_export_dispatch_refused" in output
    assert "phi1:corrupt" not in output and "Traceback" not in output
    for record in caplog.records:
        if record.name == "fluctara.studio.export_worker":
            assert record.exc_info is None and "exc_info" not in record.getMessage()
    assert stores.ledger.get("owner", operation).status == "reserved"
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 1
    with pytest.raises(KeyError):
        stores.results.receipt("owner", operation)
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        db.execute(
            "UPDATE studio_export_jobs SET manifest=? WHERE operation_id=?", (original, operation)
        )
    fresh = StudioExportWorker(stores.runtime, stores.ledger, stores.results, stores.jobs)
    try:
        assert fresh.run_once()
        assert stores.jobs.job("owner", operation).state == "succeeded"
    finally:
        assert fresh.stop()
