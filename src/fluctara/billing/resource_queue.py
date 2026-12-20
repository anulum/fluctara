# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable render queue custody
"""Persist validated render requests so admitted work survives disconnect and restart.

The queue is subordinate to :class:`~fluctara.billing.resource_ledger.ResourceLedger`.
It owns no quota, ownership, settlement or refund state: an entry is runnable only
while its ledger operation is ``reserved``, dispatch is claimed only through the
ledger's ``start`` transition, and outcomes are only those the ledger records.
The queue adds three things the ledger cannot hold: the encrypted canonical
request needed to render after the admitting HTTP request is gone, a durable
first-in first-out sequence, and the public reason a confirmed failure released
its reservation.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fluctara.billing.resource_execution import ResourceQueueWaiting
from fluctara.billing.resource_ledger import (
    ResourceConflict,
    ResourceOperation,
    TransactionCustody,
)
from fluctara.billing.resource_schema import initialise_resource_schema
from fluctara.db.field_seal import (
    PHISealCorruption,
    PHISealError,
    PHISealKeyUnset,
    phi_seal_enabled,
    seal,
    unseal,
)
from fluctara.platform.sqlite_paths import close_with_owner

QUEUE_ENTRY_SCHEMA = "fluctara.resource-queue-entry.v1"
QUEUE_FAILURE_SCHEMA = "fluctara.resource-queue-failure.v1"
_FAILURE_DETAIL_BYTES = 16384


def canonical_request(request: Mapping[str, Any]) -> bytes:
    """Serialise a validated request exactly as its admission digest was formed.

    Parameters
    ----------
    request : Mapping[str, Any]
        JSON-compatible request with finite numbers only.

    Returns
    -------
    bytes
        Compact UTF-8 JSON with sorted keys.

    Notes
    -----
    ``ValueError`` — A value is not finite or not representable as JSON.
    """
    return json.dumps(request, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def request_digest(request: Mapping[str, Any]) -> str:
    """Return the lowercase SHA-256 admission digest of a canonical request."""
    return hashlib.sha256(canonical_request(request)).hexdigest()


@dataclass(frozen=True)
class RenderFailure:
    """Public reason a worker confirmed failure and released the reservation.

    Attributes
    ----------
    status : int
        HTTP status the admitting request would have received, 400..599.
    detail : str | dict[str, Any]
        JSON-compatible public detail, at most 16 KiB when serialised. It never
        contains credentials, worker tokens or retained audio.
    """

    status: int
    detail: str | dict[str, Any]

    def __post_init__(self) -> None:
        """Refuse non-error statuses and unbounded or non-JSON details."""
        if type(self.status) is not int or not 400 <= self.status <= 599:
            raise ValueError("Render failure status must be an HTTP error status")
        if not isinstance(self.detail, str | dict):
            raise ValueError("Render failure detail must be a string or JSON object")
        if len(canonical_request({"detail": self.detail})) > _FAILURE_DETAIL_BYTES:
            raise ValueError("Render failure detail exceeds its storage bound")


@dataclass(frozen=True)
class QueuedWork:
    """One runnable entry: a still-reserved operation and its verified request.

    ``request`` is None and ``error`` is set when the stored entry cannot be
    decrypted or no longer matches its admitted digest. Such work is skipped,
    never rendered from guessed input and never released by the queue.
    """

    operation: ResourceOperation
    request: dict[str, Any] | None
    error: PHISealError | None = None


@dataclass(frozen=True)
class QueueState:
    """Queue projection of one owned operation for status responses.

    Attributes
    ----------
    queued : bool
        The operation is reserved and holds a runnable request.
    ahead : int | None
        Runnable entries admitted earlier, across all accounts; None unless queued.
    failure : RenderFailure | None
        Recorded public reason for a confirmed failed render, if any.
    """

    queued: bool
    ahead: int | None
    failure: RenderFailure | None


def _projection(row: sqlite3.Row) -> ResourceOperation:
    """Project ledger columns without the worker settlement credential."""
    return ResourceOperation(
        **{field: row[field] for field in ResourceOperation.__dataclass_fields__}
    )


class ResourceQueue:
    """Hold encrypted render requests for reserved operations in the billing database."""

    def __init__(self, path: str) -> None:
        """Open queue custody and initialise its versioned schema atomically.

        Parameters
        ----------
        path : str
            File-backed billing SQLite database shared with the resource ledger. A
            volatile database cannot survive restart and is refused.

        Raises
        ------
        BaseException
            Resource queue initialisation failed.
        ValueError
            The path is not file-backed.

        Notes
        -----
        ``ResourceSchemaError`` — Existing queue custody has an unknown version or
        shape.
        """
        if path == ":memory:":
            raise ValueError("A durable render queue requires file-backed storage")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        close_with_owner(self, self._db)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("BEGIN IMMEDIATE")
            initialise_resource_schema(self._db, "resource-queue")
            self._db.commit()
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        """Close this connection after the dispatcher has stopped claiming work."""
        with self._lock:
            self._db.close()

    def admission(self, request: Mapping[str, Any]) -> TransactionCustody:
        """Build the custody that enqueues a request inside ledger admission.

        Parameters
        ----------
        request : Mapping[str, Any]
            Validated canonical request whose digest the ledger intent carries.

        Returns
        -------
        TransactionCustody
            Pass as ``within`` to ``ResourceLedger.reserve``. A new reservation
            and its sealed request commit together; an existing reserved
            operation without an entry gains one; an existing entry is kept
            with its original sequence.

        Raises
        ------
        PHISealKeyUnset
            Encryption is not configured, so no request may be persisted.
        """
        if not phi_seal_enabled():
            raise PHISealKeyUnset("Queued render requests require encrypted custody")
        frozen = json.loads(canonical_request(request))

        def enqueue(db: sqlite3.Connection, operation: ResourceOperation) -> None:
            """Insert one sealed entry unless this operation already owns a sequence."""
            admitted = db.execute(
                "SELECT request_sha256 FROM resource_operations WHERE operation_id=?",
                (operation.operation_id,),
            ).fetchone()
            if admitted is None or request_digest(frozen) != admitted[0]:
                raise ResourceConflict("Queued request does not match its admitted digest")
            if db.execute(
                "SELECT 1 FROM resource_queue WHERE operation_id=?", (operation.operation_id,)
            ).fetchone():
                return
            sequence = db.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM resource_queue"
            ).fetchone()[0]
            payload = seal(
                json.dumps(
                    {
                        "schema": QUEUE_ENTRY_SCHEMA,
                        "owner": operation.owner,
                        "operation_id": operation.operation_id,
                        "request": frozen,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                )
            )
            db.execute(
                "INSERT INTO resource_queue (operation_id,sequence,request,failure) "
                "VALUES (?,?,?,NULL)",
                (operation.operation_id, sequence, payload),
            )

        return enqueue

    def pending(self, *, limit: int, exclude: Collection[str] = ()) -> list[QueuedWork]:
        """Read runnable entries in durable sequence order, oldest first.

        Parameters
        ----------
        limit : int
            Maximum entries returned after exclusions, 1..1000.
        exclude : Collection[str]
            Operation IDs this process is already dispatching.

        Returns
        -------
        list[QueuedWork]
            Reserved operations with stored requests. Reading claims nothing:
            dispatch still requires the ledger's ``start`` transition.

        Raises
        ------
        ValueError
            The page size is outside the interval from 1 to 1000.
        """
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Queue page size must be between 1 and 1000")
        with self._lock:
            rows = self._db.execute(
                "SELECT o.*, q.request AS queued_request FROM resource_queue q "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.status='reserved' AND q.request IS NOT NULL "
                "ORDER BY q.sequence LIMIT ?",
                (limit + len(exclude),),
            ).fetchall()
        work: list[QueuedWork] = []
        for row in rows:
            if row["operation_id"] in exclude:
                continue
            operation = _projection(row)
            try:
                request = self.decode_request(
                    operation, row["request_sha256"], row["queued_request"]
                )
                work.append(QueuedWork(operation, request))
            except PHISealError as exc:
                work.append(QueuedWork(operation, None, exc))
            if len(work) == limit:
                break
        return work

    @staticmethod
    def decode_request(
        operation: ResourceOperation, admitted_sha256: str, stored: object
    ) -> dict[str, Any]:
        """Decrypt and bind one stored request to the exact admitted operation and digest.

        Parameters
        ----------
        operation : ResourceOperation
            Ledger receipt whose owner and operation ID the entry must name.
        admitted_sha256 : str
            Request digest recorded when the ledger admitted the operation.
        stored : object
            Value of ``resource_queue.request`` read on any connection.

        Returns
        -------
        dict[str, Any]
            The canonical request exactly as it was admitted.

        Raises
        ------
        PHISealCorruption
            The stored render request lacks the required encryption.

        Notes
        -----
        ``PHISealError`` — The key is unset, or the entry is plaintext, malformed, bound
        to other custody or no longer matches its admitted digest.
        """
        if not isinstance(stored, str) or not stored.startswith("phi1:"):
            raise PHISealCorruption("Queued render request is not encrypted")
        try:
            value = json.loads(unseal(stored))
        except ValueError as exc:
            raise PHISealCorruption("Queued render request is malformed") from exc
        if (
            not isinstance(value, dict)
            or set(value) != {"schema", "owner", "operation_id", "request"}
            or value["schema"] != QUEUE_ENTRY_SCHEMA
            or value["owner"] != operation.owner
            or value["operation_id"] != operation.operation_id
            or not isinstance(value["request"], dict)
        ):
            raise PHISealCorruption("Queued render request identity or version mismatch")
        try:
            digest = request_digest(value["request"])
        except ValueError as exc:
            raise PHISealCorruption("Queued render request is not canonical JSON") from exc
        if digest != admitted_sha256:
            raise PHISealCorruption("Queued render request does not match its admission")
        return value["request"]

    def detach(self, operation_id: str) -> None:
        """Erase the stored request once its operation has left the reserved state.

        A claimed operation is never rendered again, so its settings are no
        longer needed. Reserved work keeps its request; this is not a cancel.
        """
        with self._lock, self._db:
            self._db.execute(
                "UPDATE resource_queue SET request=NULL WHERE operation_id=? AND EXISTS "
                "(SELECT 1 FROM resource_operations o WHERE o.operation_id=? "
                "AND o.status!='reserved')",
                (operation_id, operation_id),
            )

    def prune(self) -> int:
        """Erase requests of every claimed or terminal operation; return the count."""
        with self._lock, self._db:
            return self._db.execute(
                "UPDATE resource_queue SET request=NULL WHERE request IS NOT NULL AND "
                "operation_id IN (SELECT operation_id FROM resource_operations "
                "WHERE status!='reserved')"
            ).rowcount

    def record_failure(self, owner: str, operation_id: str, failure: RenderFailure) -> bool:
        """Retain the public reason for a failed render; keep the first one recorded.

        Record it while the operation is still started, immediately before the
        worker releases it, so no reader observes the release without a reason.

        Parameters
        ----------
        owner : str
            Account whose records may be accessed.
        operation_id : str
            Identifier of the queued operation that failed.
        failure : RenderFailure
            Render error to associate with the operation.

        Returns
        -------
        bool
            True when stored. A reserved, succeeded or foreign operation, or one
            that already has a reason, is left unchanged.
        """
        payload = seal(
            json.dumps(
                {
                    "schema": QUEUE_FAILURE_SCHEMA,
                    "operation_id": operation_id,
                    "status": failure.status,
                    "detail": failure.detail,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        with self._lock, self._db:
            return bool(
                self._db.execute(
                    "UPDATE resource_queue SET failure=?,request=NULL WHERE operation_id=? "
                    "AND failure IS NULL AND EXISTS (SELECT 1 FROM resource_operations o "
                    "WHERE o.operation_id=? AND o.owner=? AND o.status IN ('started','released'))",
                    (payload, operation_id, operation_id, owner),
                ).rowcount
            )

    def states(self, owner: str, operation_ids: Collection[str]) -> dict[str, QueueState]:
        """Project queue position and failure reasons for owned operations.

        Foreign or unknown IDs are omitted. Unreadable failure custody raises
        PHISealCorruption instead of being shown as an absent reason. A reserved
        request is decrypted and checked against its admission before it can be
        reported as runnable; unreadable request custody raises PHISealError.
        """
        if not operation_ids:
            return {}
        with self._lock:
            rows = self._db.execute(
                "SELECT o.*, q.request AS queued_request, "
                "q.failure, (SELECT COUNT(*) FROM resource_queue q2 "
                "JOIN resource_operations o2 USING(operation_id) "
                "WHERE o2.status='reserved' AND q2.request IS NOT NULL "
                "AND q2.sequence<q.sequence) AS ahead "
                "FROM resource_operations o LEFT JOIN resource_queue q USING(operation_id) "
                "WHERE o.owner=? AND o.operation_id IN (SELECT value FROM json_each(?))",
                (owner, json.dumps(sorted(operation_ids))),
            ).fetchall()
        states: dict[str, QueueState] = {}
        for row in rows:
            queued = row["status"] == "reserved" and row["queued_request"] is not None
            if queued:
                self.decode_request(_projection(row), row["request_sha256"], row["queued_request"])
            states[row["operation_id"]] = QueueState(
                queued=queued,
                ahead=int(row["ahead"]) if queued else None,
                failure=self.decode_failure(row["operation_id"], row["failure"]),
            )
        return states

    @staticmethod
    def decode_failure(operation_id: str, stored: object) -> RenderFailure | None:
        """Decrypt one recorded failure reason bound to its operation.

        Parameters
        ----------
        operation_id : str
            Operation the stored reason must name.
        stored : object
            Value of ``resource_queue.failure`` read on any connection.

        Returns
        -------
        RenderFailure | None
            The public reason, or None when no failure was recorded.

        Raises
        ------
        PHISealCorruption
            The stored failure reason lacks the required encryption.
        ValueError
            The failure identity or version does not match.

        Notes
        -----
        ``PHISealError`` — The key is unset, or the reason is plaintext, malformed or
        names another operation.
        """
        if stored is None:
            return None
        if not isinstance(stored, str) or not stored.startswith("phi1:"):
            raise PHISealCorruption("Render failure reason is not encrypted")
        try:
            value = json.loads(unseal(stored))
            if (
                not isinstance(value, dict)
                or set(value) != {"schema", "operation_id", "status", "detail"}
                or value["schema"] != QUEUE_FAILURE_SCHEMA
                or value["operation_id"] != operation_id
            ):
                raise ValueError("Render failure identity or version mismatch")
            return RenderFailure(value["status"], value["detail"])
        except ValueError as exc:
            raise PHISealCorruption("Render failure reason is malformed") from exc

    def refuse_queued(self, db: sqlite3.Connection, operation: ResourceOperation) -> None:
        """Refuse releasing reserved work that still holds a runnable request.

        Pass as ``within`` to ``ResourceLedger.release`` from recovery paths, so the
        check and the release share one transaction with the dispatcher's claim.
        """
        if operation.status != "reserved":
            return
        if db.execute(
            "SELECT 1 FROM resource_queue WHERE operation_id=? AND request IS NOT NULL",
            (operation.operation_id,),
        ).fetchone():
            raise ResourceQueueWaiting("Render is queued and has not started yet")
