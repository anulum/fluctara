# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Owner-scoped Studio export privacy custody
"""Export frozen personal data and retire processing under billing's retention policy."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from typing import cast

from fluctara.billing.resource_ledger import ResourceConflict, ResourceLedger
from fluctara.contracts.studio_export import ExportState, StudioExportJob
from fluctara.db.field_seal import PHISealCorruption
from fluctara.studio.export_custody import (
    open_export_failure,
    open_export_manifest,
    open_export_receipt,
)
from fluctara.studio.export_fence import studio_export_owner_ref
from fluctara.studio.export_store import StudioExportStore

_PAGE_SIZE = 256
_QUERY = (
    "SELECT j.*,o.owner,o.resource,o.status,o.request_sha256,o.artifact_sha256 "
    "FROM studio_export_jobs j JOIN resource_operations o USING(operation_id) "
    "WHERE o.owner=? AND o.operation_id>? ORDER BY o.operation_id LIMIT ?"
)


def _rows(db: sqlite3.Connection, owner: str) -> Iterator[sqlite3.Row]:
    """Read complete bounded pages before decrypting any owner's private job input."""
    cursor = ""
    while page := db.execute(_QUERY, (owner, cursor, _PAGE_SIZE)).fetchall():
        cursor = str(page[-1]["operation_id"])
        yield from page


def _job(row: sqlite3.Row, owner: str) -> dict[str, object]:
    """Verify all original input/output/state bindings without exposing worker credentials."""
    identity = str(row["operation_id"])
    manifest = open_export_manifest(owner, identity, row["request_sha256"], row["manifest"])
    prepared = (
        None
        if row["receipt"] is None
        else open_export_receipt(owner, identity, manifest, row["receipt"])
    )
    states: dict[str, ExportState] = {
        "reserved": "queued",
        "started": "running",
        "succeeded": "succeeded",
    }
    state = states.get(row["status"])
    if state is None:
        if row["status"] != "released":
            raise PHISealCorruption("Studio export terminal privacy custody is unavailable")
        # The closed job contract validates released detail, including missing custody.
        state = cast(ExportState, row["exit_kind"])
    if row["resource"] != "exports" or (
        state == "succeeded"
        and (prepared is None or prepared.artifact.artifact_sha256 != row["artifact_sha256"])
    ):
        raise PHISealCorruption("Studio export privacy custody differs from its ledger")
    failure = open_export_failure(owner, identity, row["failure"]) if state == "failed" else None
    try:
        job = StudioExportJob(
            operation_id=identity,
            state=state,
            cancellation_requested=bool(row["cancellation_requested"]),
            manifest=manifest,
            manifest_sha256=row["request_sha256"],
            receipt=prepared if state == "succeeded" else None,
            failure=failure,
        )
    except ValueError as exc:
        raise PHISealCorruption("Studio export privacy record is inconsistent") from exc
    exported: dict[str, object] = job.model_dump(mode="json")
    # Prepared provenance is personal data even when publication was interrupted.
    exported["prepared_receipt"] = None if prepared is None else prepared.model_dump(mode="json")
    return exported


def studio_export_privacy_records(
    db: sqlite3.Connection, tables: set[str], owner: str
) -> dict[str, list[dict[str, object]]]:
    """Return validated owner-only frozen inputs, receipts and value-free retirement state.

    The billing adapter owns the read-only connection/snapshot. Audio bytes and
    worker tokens remain outside its JSON artifact; private files use authenticated
    product delivery while the account remains active. Missing keys/corruption raise
    their existing sealed-custody errors, never an invented empty export.
    """
    result: dict[str, list[dict[str, object]]] = {}
    if {"studio_export_jobs", "resource_operations"} <= tables:
        jobs = [_job(row, owner) for row in _rows(db, owner)]
        if jobs:
            result["studio_exports"] = jobs
    if (
        "studio_export_account_fences" in tables
        and db.execute(
            "SELECT 1 FROM studio_export_account_fences WHERE owner_ref=?",
            (studio_export_owner_ref(owner),),
        ).fetchone()
    ):
        result["studio_export_processing"] = [{"retired": True}]
    return result


def studio_export_privacy_count(db: sqlite3.Connection, tables: set[str], owner: str) -> int:
    """Count owned input/output records without decrypting or requiring a PHI key.

    Processing fences are minimal control tombstones, not retained audio content.
    They remain visible in portability but do not invent retained billing content
    for an account that had none before its erasure request.
    """
    count = 0
    if {"studio_export_jobs", "resource_operations"} <= tables:
        count = int(
            db.execute(
                "SELECT COUNT(*) FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) WHERE o.owner=?",
                (owner,),
            ).fetchone()[0]
        )
    return count


def retire_studio_export_processing(path: str, owner: str) -> bool:
    """Persist an account-erasure fence and cancel optional pending processing keylessly.

    Returns True only when the minimal owner-reference fence was newly created.
    Admission and dispatch check it inside their ledger write transactions, so a
    child cannot race retirement into new computation. Running work receives a
    cancellation request and remains charged until actual process/encoder quiescence;
    queued work is released through the original ledger. Completed bytes, receipts,
    manifests and named partials remain under the existing owner retention decision.
    This never claims that billing records or retained audio have been erased.
    """
    ledger = ResourceLedger(path)
    jobs: StudioExportStore | None = None
    try:
        jobs = StudioExportStore(path)
        with closing(sqlite3.connect(path, timeout=15)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            created = (
                db.execute(
                    "INSERT OR IGNORE INTO studio_export_account_fences VALUES (?)",
                    (studio_export_owner_ref(owner),),
                ).rowcount
                > 0
            )
            db.execute(
                "UPDATE studio_export_jobs SET cancellation_requested=1 "
                "WHERE operation_id IN (SELECT operation_id FROM resource_operations "
                "WHERE owner=? AND status IN ('reserved','started'))",
                (owner,),
            )
        cursor = ""
        while True:
            page, next_cursor = ledger.operations(owner, "exports", after=cursor, limit=100)
            for operation in page:
                if operation.status != "reserved":
                    continue
                # Other export products share quota but have no Studio cancellation custody.
                with closing(sqlite3.connect(path)) as probe:
                    is_studio = probe.execute(
                        "SELECT 1 FROM studio_export_jobs WHERE operation_id=?",
                        (operation.operation_id,),
                    ).fetchone()
                if is_studio:
                    try:
                        ledger.release(
                            owner, operation.operation_id, within=jobs.terminal_custody("cancelled")
                        )
                    except ResourceConflict:
                        # A claim committed before retirement remains charged until stopped.
                        continue
            if next_cursor is None:
                return created
            cursor = next_cursor
    finally:
        if jobs is not None:
            jobs.close()
        ledger.close()
