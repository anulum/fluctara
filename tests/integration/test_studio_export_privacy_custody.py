# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Studio privacy terminal and corrupted settlement custody
"""Export actual terminal records and refuse inconsistent retained account data."""

import sqlite3
from contextlib import closing

import pytest

from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger, ResourceOperation
from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.contracts.studio_export import studio_export_manifest_digest
from fluctara.privacy.adapters import SQLiteBillingRightsAdapter
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from fluctara.studio.export_privacy import retire_studio_export_processing
from fluctara.studio.export_recovery import recover_studio_export
from tests.integration.test_studio_export_privacy import PrivacyStores, reserve
from tests.integration.test_studio_export_privacy import stores as stores


def test_terminal_privacy_records_preserve_real_cancelled_and_failed_input(
    stores: PrivacyStores,
) -> None:
    """Original releases retain private inputs and sealed failure text for portability."""
    failed = reserve(stores, "pre-dispatch-failure")
    stores.ledger.release(
        "owner",
        failed,
        within=stores.jobs.terminal_custody("failed", "Studio export stopped before dispatch"),
    )
    cancelled = reserve(stores, "cancelled-before-launch")
    assert stores.jobs.request_cancel(stores.ledger, "owner", cancelled).state == "cancelled"
    result = SQLiteBillingRightsAdapter(stores.runtime.billing_path).process(
        RightsOperation.PORTABILITY, "owner", "terminal-portability"
    )
    assert result.status == ComponentStatus.COMPLETED
    assert isinstance(result.artifact, dict)
    jobs = {row["operation_id"]: row for row in result.artifact["studio_exports"]}
    assert jobs[failed]["state"] == "failed"
    assert jobs[failed]["failure"] == "Studio export stopped before dispatch"
    assert jobs[cancelled]["state"] == "cancelled" and jobs[cancelled]["failure"] is None
    assert all(row["receipt"] is None and row["prepared_receipt"] is None for row in jobs.values())
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0


@pytest.mark.parametrize(
    "fault",
    [
        "missing-terminal",
        "unknown-status",
        "foreign-resource",
        "missing-receipt",
        "settlement-digest",
    ],
)
def test_inconsistent_custody_refuses_portability_without_erasing_original_data(
    stores: PrivacyStores, fault: str
) -> None:
    """SQLite custody damage gives an unreadable receipt instead of an empty export."""
    operation = reserve(stores, "actual-private-record")
    retained = None
    if fault in {"missing-receipt", "settlement-digest"}:
        assert stores.worker.run_once()
        retained = stores.results.read("owner", operation)
    elif fault == "missing-terminal":
        stores.ledger.release("owner", operation)
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        if fault == "unknown-status":
            db.execute("PRAGMA ignore_check_constraints=ON")
            db.execute(
                "UPDATE resource_operations SET status='unknown' WHERE operation_id=?", (operation,)
            )
        elif fault == "foreign-resource":
            db.execute(
                "UPDATE resource_operations SET resource='sessions' WHERE operation_id=?",
                (operation,),
            )
        elif fault == "missing-receipt":
            db.execute(
                "UPDATE studio_export_jobs SET receipt=NULL WHERE operation_id=?", (operation,)
            )
        elif fault == "settlement-digest":
            db.execute(
                "UPDATE resource_operations SET artifact_sha256=? WHERE operation_id=?",
                ("0" * 64, operation),
            )
        before = list(db.iterdump())
    result = SQLiteBillingRightsAdapter(stores.runtime.billing_path).process(
        RightsOperation.PORTABILITY, "owner", "inconsistent-record"
    )
    assert result.status == ComponentStatus.FAILED
    assert result.exception_code == "custody.unreadable" and result.artifact is None
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        assert list(db.iterdump()) == before
    if retained is not None:
        assert stores.results.read("owner", operation) == retained


def test_retirement_preserves_charge_if_a_legacy_worker_claims_after_the_observed_page(
    stores: PrivacyStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale listing cannot refund a real worker that bypassed the newer Studio dispatch fence."""
    operation = reserve(stores, "legacy-concurrent-claim")
    original_page = ResourceLedger.operations
    with resource_worker_guard(stores.runtime.billing_path) as identity:

        def claim_after_real_page(
            ledger: ResourceLedger,
            owner: str,
            resource: str,
            *,
            after: str = "",
            limit: int = 25,
        ) -> tuple[list[ResourceOperation], str | None]:
            """Return the actual observed page after committing the racing legacy public claim."""
            result = original_page(ledger, owner, resource, after=after, limit=limit)
            if any(row.operation_id == operation and row.status == "reserved" for row in result[0]):
                assert ledger.start(owner, operation, guard_identity=identity) is not None
            return result

        with monkeypatch.context() as race:
            race.setattr(ResourceLedger, "operations", claim_after_real_page)
            assert retire_studio_export_processing(stores.runtime.billing_path, "owner")
        assert stores.ledger.get("owner", operation).status == "started"
        assert stores.ledger.usage("owner", "exports", now=100).started == 1
        assert stores.jobs.cancellation_requested("owner", operation)
    assert (
        recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation).state
        == "cancelled"
    )
    assert stores.ledger.usage("owner", "exports", now=100).started == 0


def test_retirement_crosses_real_ledger_pages_and_preserves_other_export_products(
    stores: PrivacyStores,
) -> None:
    """Retire every original Studio reservation beyond a page without cancelling another product."""
    first = reserve(stores, "first-page")
    manifest = stores.jobs.manifest("owner", first)
    digest = studio_export_manifest_digest(manifest)
    identifiers = [first]
    for index in range(101):
        operation = stores.ledger.reserve(
            ResourceIntent(
                "owner",
                f"studio-page-{index}",
                "exports",
                digest,
                "technical-capacity.v1",
                "FREE",
                100,
                86500,
                500,
            ),
            now=100,
            within=stores.jobs.admission(manifest),
        )
        identifiers.append(operation.operation_id)
    other = stores.ledger.reserve(
        ResourceIntent(
            "owner",
            "other-export-product",
            "exports",
            "a" * 64,
            "technical-capacity.v1",
            "FREE",
            100,
            86500,
            500,
        ),
        now=100,
    )
    assert retire_studio_export_processing(stores.runtime.billing_path, "owner")
    assert all(
        stores.jobs.job("owner", operation).state == "cancelled" for operation in identifiers
    )
    assert stores.ledger.get("owner", other.operation_id) == other
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 1
    assert not retire_studio_export_processing(stores.runtime.billing_path, "owner")
    portable = SQLiteBillingRightsAdapter(stores.runtime.billing_path).process(
        RightsOperation.PORTABILITY, "owner", "after-paged-retirement"
    )
    assert portable.status == ComponentStatus.COMPLETED and isinstance(portable.artifact, dict)
    assert portable.artifact["studio_export_processing"] == [{"retired": True}]
    assert len(portable.artifact["studio_exports"]) == len(identifiers)


def test_unknown_job_schema_refuses_retirement_and_releases_opened_connections(
    stores: PrivacyStores,
) -> None:
    """Unknown job schema never creates a fence or leaks an opened ledger connection."""
    reserve(stores, "preserved-unknown-schema")
    with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
        db.execute("UPDATE schema_version SET version=2 WHERE component='studio-exports'")
        before = list(db.iterdump())
    with pytest.raises(ResourceSchemaError):
        retire_studio_export_processing(stores.runtime.billing_path, "owner")
    with closing(sqlite3.connect(stores.runtime.billing_path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert list(db.iterdump()) == before
