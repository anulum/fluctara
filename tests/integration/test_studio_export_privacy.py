# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual Studio export privacy and retirement
"""Prove owner-bound portability, keyless retention and atomic processing retirement."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest

from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.contracts.studio_export import (
    ExportSettings,
    StudioExportManifest,
    studio_export_manifest_digest,
)
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.privacy.adapters import SQLiteBillingRightsAdapter
from fluctara.privacy.rights import (
    ComponentStatus,
    RightsOperation,
)
from fluctara.studio.export_fence import StudioExportAccountRetired
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_worker import StudioExportWorker
from fluctara.studio.validation import normalize_studio_settings


@dataclass
class PrivacyStores:
    """Actual isolated billing connections and one owned export child controller."""

    runtime: StudioExportRuntime
    ledger: ResourceLedger
    results: ResourceResults
    jobs: StudioExportStore
    worker: StudioExportWorker


@pytest.fixture
def stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PrivacyStores]:
    """Keep private Samsung custody open until its real worker has confirmed shutdown."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-export-privacy-key")
    runtime = StudioExportRuntime(
        billing_path=str(tmp_path / "billing.db"),
        export_root=str(tmp_path / "exports"),
        job_seconds=15,
    )
    ledger, results, jobs = (
        ResourceLedger(runtime.billing_path),
        ResourceResults(runtime.billing_path),
        StudioExportStore(runtime.billing_path),
    )
    worker = StudioExportWorker(runtime, ledger, results, jobs)
    for owner in ("owner", "foreign"):
        ledger.technical_window(owner, now=100)
    try:
        yield PrivacyStores(runtime, ledger, results, jobs, worker)
    finally:
        assert worker.stop(cancel=True, timeout=120)
        jobs.close()
        results.close()
        ledger.close()


def reserve(stores: PrivacyStores, key: str, *, owner: str = "owner", duration: float = 0.2) -> str:
    """Freeze a genuine normalized generator under the sole account quota authority."""
    content = StudioProjectContent.model_validate(
        {
            "title": "Private original " + owner,
            "settings": {"generator": "binaural", "parameters": {"duration_s": duration}},
        }
    )
    content = content.model_copy(update={"settings": normalize_studio_settings(content.settings)})
    manifest = StudioExportManifest(
        project_id="studio-" + "a" * 32,
        revision=1,
        portable=portable_studio_document(content),
        settings=ExportSettings(),
        renderer=studio_renderer_identity(),
        sample_rate_hz=44100,
        frame_count=int(duration * 44100),
    )
    return stores.ledger.reserve(
        ResourceIntent(
            owner,
            key,
            "exports",
            studio_export_manifest_digest(manifest),
            "technical-capacity.v1",
            "FREE",
            100,
            86500,
            500,
        ),
        now=100,
        within=stores.jobs.admission(manifest),
    ).operation_id


@pytest.mark.parametrize("operation", [RightsOperation.ACCESS, RightsOperation.PORTABILITY])
def test_privacy_exports_original_input_and_measured_receipt_for_only_its_owner(
    stores: PrivacyStores,
    operation: RightsOperation,
) -> None:
    """The real CMP-BILLING adapter includes every frozen record without foreign data or tokens."""
    completed = reserve(stores, "completed")
    assert stores.worker.run_once()
    queued = reserve(stores, "queued")
    foreign = reserve(stores, "foreign", owner="foreign")
    result = SQLiteBillingRightsAdapter(stores.runtime.billing_path).process(
        operation, "owner", "job"
    )
    assert result.status == ComponentStatus.COMPLETED
    exported = result.artifact
    assert isinstance(exported, dict)
    rows = exported["studio_exports"]
    assert {row["operation_id"] for row in rows} == {completed, queued}
    by_id = {row["operation_id"]: row for row in rows}
    assert by_id[queued]["manifest"]["portable"]["content_json"].find("Private original owner") >= 0
    receipt = stores.jobs.job("owner", completed).receipt
    assert receipt is not None
    assert by_id[completed]["receipt"] == receipt.model_dump(mode="json")
    assert by_id[completed]["prepared_receipt"] == by_id[completed]["receipt"]
    assert by_id[queued]["receipt"] is None
    serialised = json.dumps(exported)
    assert foreign not in serialised and "Private original foreign" not in serialised
    assert '"worker"' not in serialised and "RIFF" not in serialised


def test_keyless_erasure_retires_processing_and_refunds_queued_work_but_retains_existing_assets(
    stores: PrivacyStores,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Billing retention stays explicit while optional processing cannot resurrect on restart."""
    completed = reserve(stores, "completed")
    assert stores.worker.run_once()
    before_receipt, before_audio = stores.results.read("owner", completed)
    queued = reserve(stores, "queued")
    foreign = reserve(stores, "foreign", owner="foreign")
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    adapter = SQLiteBillingRightsAdapter(stores.runtime.billing_path)
    erased = adapter.process(RightsOperation.ERASURE, "owner", "erase")
    assert erased.status == ComponentStatus.RETAINED
    assert erased.action_code == "billing.owner_decision_required"
    assert erased.next_review_at == "market_profile_owner_decision_required"
    assert stores.ledger.get("owner", queued).status == "released"
    assert stores.ledger.get("owner", completed).status == "succeeded"
    assert stores.ledger.get("foreign", foreign).status == "reserved"
    assert (
        adapter.process(RightsOperation.ERASURE, "owner", "replay").record_count
        == erased.record_count
    )
    with pytest.raises(StudioExportAccountRetired):
        stores.jobs.assert_account_open("owner")
    stores.jobs.assert_account_open("foreign")
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-export-privacy-key")
    assert stores.results.read("owner", completed) == (before_receipt, before_audio)
    assert stores.jobs.job("owner", queued).state == "cancelled"
    with pytest.raises(StudioExportAccountRetired):
        reserve(stores, "after-erasure")
    reopened = StudioExportStore(stores.runtime.billing_path)
    try:
        with pytest.raises(StudioExportAccountRetired):
            reopened.assert_account_open("owner")
    finally:
        reopened.close()
    assert stores.worker.run_once()  # Only the foreign owner's original queue remains runnable.
    assert stores.jobs.job("foreign", foreign).state == "succeeded"


def test_erasure_stops_actual_running_child_and_never_refunds_before_confirmation(
    stores: PrivacyStores,
) -> None:
    """An erasure fence requests cancellation while the real child keeps worker custody."""
    running = reserve(stores, "running", duration=300.0)
    assert stores.worker.notify()
    deadline = time.monotonic() + 120
    while stores.jobs.job("owner", running).state == "queued" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert stores.jobs.job("owner", running).state == "running"
    result = SQLiteBillingRightsAdapter(stores.runtime.billing_path).process(
        RightsOperation.ERASURE, "owner", "erase"
    )
    assert result.status == ComponentStatus.RETAINED
    assert stores.jobs.cancellation_requested("owner", running)
    assert stores.worker.stop(cancel=True, timeout=120)
    assert stores.jobs.job("owner", running).state == "cancelled"
    assert stores.ledger.usage("owner", "exports", now=100).started == 0


def test_atomic_dispatch_refusal_rolls_back_worker_and_guard_provenance(
    stores: PrivacyStores,
) -> None:
    """Cancellation inside dispatch custody cannot leave a charged started worker or stale token."""
    queued = reserve(stores, "queued")
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        db.execute(
            "UPDATE studio_export_jobs SET cancellation_requested=1 WHERE operation_id=?", (queued,)
        )
    with resource_worker_guard(stores.runtime.billing_path) as identity, pytest.raises(ValueError):
        stores.ledger.start(
            "owner", queued, guard_identity=identity, within=stores.jobs.dispatch_custody()
        )
    assert stores.ledger.get("owner", queued).status == "reserved"
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM resource_worker_guards WHERE operation_id=?", (queued,)
            ).fetchone()[0]
            == 0
        )
    assert stores.jobs.request_cancel(stores.ledger, "owner", queued).state == "cancelled"


@pytest.mark.parametrize("fault", ["key", "manifest", "receipt"])
def test_privacy_refuses_missing_key_and_altered_sealed_custody(
    stores: PrivacyStores,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    """Unreadable private Studio custody is an explicit failure rather than an empty export."""
    operation = reserve(stores, "complete")
    assert stores.worker.run_once()
    if fault == "key":
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    else:
        statement = (
            "UPDATE studio_export_jobs SET manifest='plaintext' WHERE operation_id=?"
            if fault == "manifest"
            else "UPDATE studio_export_jobs SET receipt='plaintext' WHERE operation_id=?"
        )
        with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
            db.execute(statement, (operation,))
    result = SQLiteBillingRightsAdapter(stores.runtime.billing_path).process(
        RightsOperation.ACCESS, "owner", "access"
    )
    assert result.status == ComponentStatus.FAILED
    assert result.retryable is (fault == "key")
    assert result.artifact is None
