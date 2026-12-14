# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable Studio export orchestration custody
"""Keep frozen inputs and cancellation subordinate to the existing resource ledger.

This store owns no quota, worker credential or settlement status. Admission and
confirmed failure callbacks execute inside the ledger's write transaction. Job
states are a projection of that ledger plus private output/failure custody.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Literal, cast

from fluctara.billing.resource_ledger import (
    ResourceConflict,
    ResourceLedger,
    ResourceOperation,
    TransactionCustody,
)
from fluctara.billing.resource_schema import initialise_resource_schema
from fluctara.contracts.studio_export import (
    ExportState,
    StudioExportJob,
    StudioExportManifest,
    StudioExportPage,
    StudioExportReceipt,
    studio_export_manifest_digest,
)
from fluctara.db.field_seal import PHISealCorruption
from fluctara.platform.sqlite_paths import close_with_owner
from fluctara.studio.export_custody import (
    open_export_failure,
    open_export_manifest,
    open_export_receipt,
    seal_export_failure,
    seal_export_manifest,
    seal_export_receipt,
)
from fluctara.studio.export_fence import assert_studio_exports_open

STUDIO_EXPORT_RESOURCE = "exports"
ExitKind = Literal["failed", "cancelled"]


@dataclass(frozen=True)
class QueuedStudioExport:
    """One observed FIFO input, runnable only after the ledger grants dispatch."""

    operation: ResourceOperation
    manifest: StudioExportManifest


class StudioExportStore:
    """Retain private job custody in the existing file-backed billing database.

    The caller initializes and owns the resource ledger on the same path. Stores
    must remain open while a worker owns dispatch. Unknown schema versions refuse
    construction without altering existing customer or result custody.
    """

    def __init__(self, path: str) -> None:
        """Open one thread-safe connection and validate the versioned job schema."""
        if path == ":memory:":
            raise ValueError("Studio export jobs require durable file-backed storage")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        close_with_owner(self, self._db)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("BEGIN IMMEDIATE")
            initialise_resource_schema(self._db, "studio-exports")
            initialise_resource_schema(self._db, "studio-export-fences")
            initialise_resource_schema(self._db, "studio-export-attempts")
            self._db.commit()
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        """Close custody only after the owned worker has stopped using it."""
        with self._lock:
            self._db.close()

    def admission(self, manifest: StudioExportManifest) -> TransactionCustody:
        """Freeze a job in the same transaction that reserves its export resource.

        Exact replays keep their original FIFO position and encrypted input. A
        ledger digest/resource mismatch refuses the whole admission transaction.
        """
        frozen = StudioExportManifest.model_validate_json(manifest.model_dump_json())
        digest = studio_export_manifest_digest(frozen)

        def enqueue(db: sqlite3.Connection, operation: ResourceOperation) -> None:
            """Bind the exact sealed input to the ledger-selected operation identity."""
            assert_studio_exports_open(db, operation.owner)
            row = db.execute(
                "SELECT request_sha256,resource FROM resource_operations WHERE operation_id=?",
                (operation.operation_id,),
            ).fetchone()
            if row is None or tuple(row) != (digest, STUDIO_EXPORT_RESOURCE):
                raise ResourceConflict("Studio export input differs from its admission")
            existing = db.execute(
                "SELECT manifest FROM studio_export_jobs WHERE operation_id=?",
                (operation.operation_id,),
            ).fetchone()
            if existing is not None:
                open_export_manifest(operation.owner, operation.operation_id, digest, existing[0])
                return
            payload = seal_export_manifest(operation.owner, operation.operation_id, frozen)
            db.execute(
                "INSERT INTO studio_export_jobs (operation_id,sequence,manifest) "
                "VALUES (?,(SELECT COALESCE(MAX(sequence),0)+1 FROM studio_export_jobs),?)",
                (operation.operation_id, payload),
            )

        return enqueue

    def assert_account_open(self, owner: str) -> None:
        """Fence product access for a retired account, including still-valid legacy tokens."""
        with self._lock:
            assert_studio_exports_open(self._db, owner)

    def has_unfinished(self) -> bool:
        """Observe durable pending work without decrypting it or acquiring dispatch."""
        with self._lock:
            return (
                self._db.execute(
                    "SELECT 1 FROM studio_export_jobs j "
                    "JOIN resource_operations o USING(operation_id) "
                    "WHERE o.status IN ('reserved','started') LIMIT 1"
                ).fetchone()
                is not None
            )

    def queue_counts(self) -> tuple[int, int]:
        """Return ``(queued, active)`` counts of durable Studio export jobs."""
        with self._lock:
            rows = self._db.execute(
                "SELECT o.status, COUNT(*) FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.status IN ('reserved','started') GROUP BY o.status"
            ).fetchall()
        counts = {str(status): int(total) for status, total in rows}
        return counts.get("reserved", 0), counts.get("started", 0)

    def dispatch_custody(self) -> TransactionCustody:
        """Fence erasure/cancellation in the ledger's exact successful dispatch transaction."""

        def dispatch(db: sqlite3.Connection, operation: ResourceOperation) -> None:
            """Verify original job ownership and account retirement before committing a worker."""
            assert_studio_exports_open(db, operation.owner)
            row = db.execute(
                "SELECT cancellation_requested FROM studio_export_jobs WHERE operation_id=?",
                (operation.operation_id,),
            ).fetchone()
            if operation.resource != STUDIO_EXPORT_RESOURCE or row is None or row[0]:
                raise ResourceConflict("Studio export dispatch was cancelled or is unavailable")

        return dispatch

    def _row(self, owner: str, operation_id: str) -> sqlite3.Row:
        """Read an owned job and its ledger status in one consistent SQLite snapshot."""
        with self._lock:
            row = self._db.execute(
                "SELECT j.*,o.owner,o.status,o.request_sha256,o.artifact_sha256 "
                "FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.owner=? AND o.operation_id=? AND o.resource=?",
                (owner, operation_id, STUDIO_EXPORT_RESOURCE),
            ).fetchone()
        if row is None:
            raise KeyError(operation_id)
        return cast(sqlite3.Row, row)

    def manifest(self, owner: str, operation_id: str) -> StudioExportManifest:
        """Return the original manifest after all encrypted admission bindings verify."""
        row = self._row(owner, operation_id)
        return open_export_manifest(owner, operation_id, row["request_sha256"], row["manifest"])

    def job(self, owner: str, operation_id: str) -> StudioExportJob:
        """Project real ledger state; prepared output is visible only after settlement."""
        row = self._row(owner, operation_id)
        manifest = open_export_manifest(owner, operation_id, row["request_sha256"], row["manifest"])
        status = row["status"]
        state: ExportState
        if status == "reserved":
            state = "queued"
        elif status == "started":
            state = "running"
        elif status == "succeeded":
            state = "succeeded"
        elif row["exit_kind"] in ("failed", "cancelled"):
            state = cast(ExitKind, row["exit_kind"])
        else:
            raise PHISealCorruption("Released Studio export lacks confirmed terminal custody")
        receipt = (
            open_export_receipt(owner, operation_id, manifest, row["receipt"])
            if state == "succeeded"
            else None
        )
        if receipt is not None and receipt.artifact.artifact_sha256 != row["artifact_sha256"]:
            raise PHISealCorruption("Studio export output differs from its settlement")
        failure = (
            open_export_failure(owner, operation_id, row["failure"]) if state == "failed" else None
        )
        return StudioExportJob(
            operation_id=operation_id,
            state=state,
            cancellation_requested=bool(row["cancellation_requested"]),
            manifest=manifest,
            manifest_sha256=row["request_sha256"],
            receipt=receipt,
            failure=failure,
        )

    def pending(self, ledger: ResourceLedger, *, limit: int = 25) -> list[QueuedStudioExport]:
        """Observe bounded FIFO entries without acquiring dispatch or reserving again."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Export queue page must contain between 1 and 100 jobs")
        with self._lock:
            rows = self._db.execute(
                "SELECT o.owner,o.operation_id,o.request_sha256,j.manifest "
                "FROM studio_export_jobs j JOIN resource_operations o USING(operation_id) "
                "WHERE o.resource=? AND o.status='reserved' AND NOT EXISTS "
                "(SELECT 1 FROM studio_export_attempts a WHERE a.operation_id=o.operation_id) "
                "ORDER BY j.sequence LIMIT ?",
                (STUDIO_EXPORT_RESOURCE, limit),
            ).fetchall()
        return [
            QueuedStudioExport(
                ledger.get(row["owner"], row["operation_id"]),
                open_export_manifest(
                    row["owner"], row["operation_id"], row["request_sha256"], row["manifest"]
                ),
            )
            for row in rows
        ]

    def cancellation_requested(self, owner: str, operation_id: str) -> bool:
        """Read cooperative cancellation without interpreting it as a stopped worker."""
        with self._lock:
            row = self._db.execute(
                "SELECT j.cancellation_requested "
                "FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.owner=? AND o.operation_id=? AND o.resource=?",
                (owner, operation_id, STUDIO_EXPORT_RESOURCE),
            ).fetchone()
        if row is None:
            raise KeyError(operation_id)
        return bool(row[0])

    def dispatch_owner(self, operation_id: str) -> str:
        """Resolve internal dispatch ownership without putting account data in child argv.

        This is a trusted worker lookup, never public authorization. HTTP handlers
        must continue to use authenticated owner-scoped methods.
        """
        with self._lock:
            row = self._db.execute(
                "SELECT o.owner FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.operation_id=? AND o.resource=?",
                (operation_id, STUDIO_EXPORT_RESOURCE),
            ).fetchone()
        if row is None:
            raise KeyError(operation_id)
        return str(row[0])

    def for_intent(self, owner: str, intent: str) -> StudioExportJob | None:
        """Read original replay custody before current renderer, disk or quota checks."""
        with self._lock:
            row = self._db.execute(
                "SELECT operation_id,resource FROM resource_operations WHERE owner=? AND intent=?",
                (owner, intent),
            ).fetchone()
        if row is None:
            return None
        if row[1] != STUDIO_EXPORT_RESOURCE:
            raise ResourceConflict("Intent already names a different resource operation")
        try:
            return self.job(owner, row[0])
        except KeyError as exc:
            raise ResourceConflict("Intent does not name a Studio export") from exc

    def page(self, owner: str, *, after: str = "", limit: int = 25) -> StudioExportPage:
        """Page only actual Studio jobs, excluding other exports sharing the same quota."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Export page must contain between 1 and 100 jobs")
        with self._lock:
            rows = self._db.execute(
                "SELECT o.operation_id FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.owner=? AND o.resource=? AND o.operation_id>? "
                "ORDER BY o.operation_id LIMIT ?",
                (owner, STUDIO_EXPORT_RESOURCE, after, limit + 1),
            ).fetchall()
        identifiers = [str(row[0]) for row in rows[:limit]]
        return StudioExportPage(
            jobs=[self.job(owner, operation_id) for operation_id in identifiers],
            next_cursor=identifiers[-1] if len(rows) > limit else None,
        )

    def started(self, ledger: ResourceLedger, *, limit: int = 25) -> list[ResourceOperation]:
        """Observe bounded admitted work for kernel-fenced recovery, without redispatch."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Export recovery page must contain between 1 and 100 jobs")
        with self._lock:
            rows = self._db.execute(
                "SELECT o.owner,o.operation_id FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.resource=? AND o.status='started' ORDER BY j.sequence LIMIT ?",
                (STUDIO_EXPORT_RESOURCE, limit),
            ).fetchall()
        return [ledger.get(row[0], row[1]) for row in rows]

    def request_cancel(
        self, ledger: ResourceLedger, owner: str, operation_id: str
    ) -> StudioExportJob:
        """Cancel unstarted work atomically or request a confirmed running cancellation.

        Completed assets and their charge always survive. A running reservation is
        never released here; only its admitted worker or fenced recovery can do so.
        """
        self._row(owner, operation_id)

        def cancel_unstarted(db: sqlite3.Connection, operation: ResourceOperation) -> None:
            """Record terminal cancellation in the ledger's unstarted release transaction."""
            # Ledger.release without a worker invokes custody only for reserved
            # work; started work refuses before this callback can run.
            db.execute(
                "UPDATE studio_export_jobs SET cancellation_requested=1,exit_kind='cancelled' "
                "WHERE operation_id=?",
                (operation_id,),
            )

        try:
            ledger.release(owner, operation_id, within=cancel_unstarted)
        except ResourceConflict:
            with self._lock, self._db:
                self._db.execute(
                    "UPDATE studio_export_jobs SET cancellation_requested=1 WHERE operation_id=? "
                    "AND EXISTS (SELECT 1 FROM resource_operations WHERE owner=? AND "
                    "operation_id=? AND status='started')",
                    (operation_id, owner, operation_id),
                )
        return self.job(owner, operation_id)

    def prepare_receipt(
        self, owner: str, operation_id: str, worker: str, receipt: StudioExportReceipt
    ) -> None:
        """Persist measured output before publication, requiring admitted worker custody."""
        manifest = self.manifest(owner, operation_id)
        payload = seal_export_receipt(owner, operation_id, receipt)
        open_export_receipt(owner, operation_id, manifest, payload)
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            existing = self._db.execute(
                "SELECT j.receipt FROM studio_export_jobs j JOIN resource_operations o "
                "USING(operation_id) WHERE o.owner=? AND o.operation_id=? AND "
                "o.status='started' AND o.worker=?",
                (owner, operation_id, worker),
            ).fetchone()
            if existing is None:
                raise ResourceConflict("Only the admitted export worker can prepare output")
            if existing[0] is not None:
                if open_export_receipt(owner, operation_id, manifest, existing[0]) != receipt:
                    raise ResourceConflict("Studio export already owns different output provenance")
                return
            self._db.execute(
                "UPDATE studio_export_jobs SET receipt=? WHERE operation_id=?",
                (payload, operation_id),
            )

    def prepared_receipt(self, owner: str, operation_id: str) -> StudioExportReceipt | None:
        """Read prepared provenance for recovery without claiming retained bytes exist."""
        row = self._row(owner, operation_id)
        if row["receipt"] is None:
            return None
        manifest = open_export_manifest(owner, operation_id, row["request_sha256"], row["manifest"])
        return open_export_receipt(owner, operation_id, manifest, row["receipt"])

    def terminal_custody(self, kind: ExitKind, reason: str | None = None) -> TransactionCustody:
        """Build confirmed failure/cancellation custody for the ledger's release transaction."""
        if kind not in ("failed", "cancelled") or (kind == "failed") != (reason is not None):
            raise ValueError("Only a confirmed failed export holds a public failure reason")
        if reason is not None and (not reason or len(reason) > 256):
            raise ValueError("Invalid public export failure reason")

        def record(db: sqlite3.Connection, operation: ResourceOperation) -> None:
            """Attach the confirmed terminal reason before its resource release commits."""
            if operation.resource != STUDIO_EXPORT_RESOURCE:
                raise ResourceConflict("Terminal custody does not belong to a Studio export")
            payload = (
                None
                if reason is None
                else seal_export_failure(operation.owner, operation.operation_id, reason)
            )
            changed = db.execute(
                "UPDATE studio_export_jobs SET exit_kind=?,failure=? WHERE operation_id=? "
                "AND exit_kind IS NULL",
                (kind, payload, operation.operation_id),
            ).rowcount
            if not changed:
                raise ResourceConflict("Export terminal custody is missing or already recorded")

        return record
