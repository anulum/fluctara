# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual Studio export privacy and retirement
"""Qualify real rights/billing retirement under held content and SQLite backup/restore."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.privacy.adapters import SQLiteBillingRightsAdapter
from fluctara.privacy.registry import COMPONENTS
from fluctara.privacy.rights import (
    ComponentStatus,
    RightsAdapter,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
)
from fluctara.studio.export_fence import StudioExportAccountRetired
from fluctara.studio.export_store import StudioExportStore
from tests.integration.test_studio_export_privacy import PrivacyStores, reserve
from tests.integration.test_studio_export_privacy import stores as stores
from tests.unit.privacy_rights_support import ScriptedAdapter


def test_central_billing_hold_retires_optional_work_and_backup_preserves_fence(
    stores: PrivacyStores, tmp_path: Path
) -> None:
    """Real billing/rights authorities retain original content while retiring held optional jobs.

    Other manifest domains use the existing public adapter-protocol test implementations;
    this qualifies billing processing retirement, not their content-erasure behavior.
    """
    completed = reserve(stores, "held-completed")
    assert stores.worker.run_once()
    before = stores.results.read("owner", completed)
    queued = reserve(stores, "held-queued")
    foreign = reserve(stores, "held-foreign", owner="foreign")
    rights = RightsJobStore(str(tmp_path / "rights.db"), hmac_key=b"synthetic-held-rights-key")
    try:
        adapters: list[RightsAdapter] = [
            SQLiteBillingRightsAdapter(stores.runtime.billing_path)
            if component.id == "CMP-BILLING"
            else ScriptedAdapter(component.id)
            for component in COMPONENTS
        ]
        coordinator = RightsCoordinator(rights, adapters)
        review = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        rights.record_hold(
            "owner",
            "CMP-BILLING",
            reason_code="billing.statutory_record",
            authority_code="privacy.owner",
            authority_version="local-test.v1",
            review_at=review,
        )
        rights.record_hold(
            "owner",
            "CMP-ORM",
            reason_code="billing.statutory_record",
            authority_code="privacy.owner",
            authority_version="local-test.v1",
            review_at=review,
        )
        job = coordinator.create_job("owner", RightsOperation.ERASURE, "held-erasure")
        outcome = coordinator.run_job("owner", job["job_id"])
        assert outcome is not None
        result = next(
            row for row in outcome.receipt["components"] if row["component_id"] == "CMP-BILLING"
        )
        assert result["component_status"] == "retained"
        assert result["action_code"] == "hold.billing.statutory_record"
        assert result["next_review_at"] == review
        assert stores.jobs.job("owner", queued).state == "cancelled"
        assert stores.ledger.get("foreign", foreign).status == "reserved"
        assert stores.results.read("owner", completed) == before
        with pytest.raises(StudioExportAccountRetired):
            stores.jobs.assert_account_open("owner")
        # Copy through SQLite's actual snapshot API; never overwrite an active authority.
        restored_path = tmp_path / "restored-billing.db"
        with (
            closing(sqlite3.connect(stores.runtime.billing_path)) as original,
            closing(sqlite3.connect(restored_path)) as restored,
        ):
            original.backup(restored)
        restored_jobs = StudioExportStore(str(restored_path))
        restored_results = ResourceResults(str(restored_path))
        try:
            with pytest.raises(StudioExportAccountRetired):
                restored_jobs.assert_account_open("owner")
            assert restored_results.read("owner", completed) == before
            assert restored_jobs.job("owner", queued).state == "cancelled"
        finally:
            restored_results.close()
            restored_jobs.close()
    finally:
        rights.close()


def test_held_retirement_failure_is_journalled_and_retried_without_claiming_retention_success(
    stores: PrivacyStores, tmp_path: Path
) -> None:
    """An actual unreadable SQLite authority cannot become a successful held-component receipt."""
    queued = reserve(stores, "held-refusal")
    invalid = tmp_path / "unreadable-billing.db"
    invalid.write_bytes(b"Synthetic unreadable database; never include this content in a receipt")
    adapter = SQLiteBillingRightsAdapter(str(invalid))
    rights = RightsJobStore(str(tmp_path / "rights.db"), hmac_key=b"synthetic-held-rights-key")
    try:
        adapters: list[RightsAdapter] = [
            adapter if component.id == "CMP-BILLING" else ScriptedAdapter(component.id)
            for component in COMPONENTS
        ]
        coordinator = RightsCoordinator(rights, adapters)
        rights.record_hold(
            "owner",
            "CMP-BILLING",
            reason_code="billing.statutory_record",
            authority_code="privacy.owner",
            authority_version="local-test.v1",
            review_at=(datetime.now(UTC) + timedelta(days=1)).isoformat(),
        )
        job = coordinator.create_job("owner", RightsOperation.ERASURE, "held-refusal")
        outcome = coordinator.run_job("owner", job["job_id"])
        assert outcome is not None
        row = next(
            row for row in outcome.receipt["components"] if row["component_id"] == "CMP-BILLING"
        )
        assert row["component_status"] == "failed"
        assert row["action_code"] == "hold.processing_retirement_failed"
        assert row["retryable"] is True
        assert "Synthetic unreadable" not in json.dumps(outcome.receipt)
        assert stores.ledger.get("owner", queued).status == "reserved"
        # Correct the configured authority, retaining the actual original job/journal.
        adapters[adapters.index(adapter)] = SQLiteBillingRightsAdapter(stores.runtime.billing_path)
        retried = RightsCoordinator(rights, adapters).run_job("owner", job["job_id"])
        assert retried is not None
        held = next(
            row for row in retried.receipt["components"] if row["component_id"] == "CMP-BILLING"
        )
        assert held["component_status"] == "retained"
        assert stores.jobs.job("owner", queued).state == "cancelled"
    finally:
        rights.close()


def test_hold_retirement_does_not_create_an_inactive_billing_database(tmp_path: Path) -> None:
    """A hold over inactive custody performs no invented store activation."""
    path = tmp_path / "inactive-billing.db"
    SQLiteBillingRightsAdapter(str(path)).retire_held_processing("owner")
    assert not path.exists()


@pytest.mark.parametrize("held", [False, True])
def test_existing_billing_authority_retires_account_before_first_studio_export(
    tmp_path: Path, held: bool
) -> None:
    """An account with no earlier Studio jobs cannot regain optional exports after erasure."""
    path = str(tmp_path / "billing.db")
    ledger = ResourceLedger(path)
    try:
        with closing(sqlite3.connect(path)) as db, db:
            assert not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='studio_export_jobs'"
            ).fetchone()
        adapter = SQLiteBillingRightsAdapter(path)
        if held:
            adapter.retire_held_processing("owner")
        else:
            result = adapter.process(RightsOperation.ERASURE, "owner", "erase")
            assert result.status == ComponentStatus.COMPLETED
            assert result.record_count == 0
            assert (
                adapter.process(RightsOperation.ERASURE, "owner", "repeat").status
                == ComponentStatus.COMPLETED
            )
        jobs = StudioExportStore(path)
        try:
            with pytest.raises(StudioExportAccountRetired):
                jobs.assert_account_open("owner")
            jobs.assert_account_open("foreign")
        finally:
            jobs.close()
    finally:
        ledger.close()
