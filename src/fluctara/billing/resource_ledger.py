# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable resource operation admission
"""Reserve operation capacity and retain terminal result provenance across workers.

This ledger does not choose prices, units, entitlement or window boundaries. Its
caller supplies verified policy and publishes a durable result before settlement.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from fluctara.billing.resource_results import result_identity
from fluctara.billing.resource_schema import initialise_resource_schema
from fluctara.platform.sqlite_paths import close_with_owner


class ResourceConflict(ValueError):
    """An operation identity, state or capacity conflicts with persisted custody."""


class ResourceCapacityExceeded(ResourceConflict):
    """The shared technical window has no room for a new operation."""


class ResourceReleased(ResourceConflict):
    """Confirmed terminal failure or cancellation permits a deliberate new intent."""


@dataclass(frozen=True)
class ResourceIntent:
    """Server-verified operation and admission snapshot; times are UTC epoch seconds."""

    owner: str
    intent: str
    resource: str
    request_sha256: str
    policy: str
    tier: str
    window_start: int
    window_end: int
    limit: int
    units: int = 1

    def __post_init__(self) -> None:
        """Reject ambiguous identities, digests and non-integral capacity inputs."""
        for value in (self.owner, self.intent, self.resource, self.policy, self.tier):
            if not isinstance(value, str) or not value.strip() or len(value.encode()) > 256:
                raise ValueError("Resource identity must contain 1..256 UTF-8 bytes")
        if not re.fullmatch(r"[0-9a-f]{64}", self.request_sha256):
            raise ValueError("Resource request digest must be lowercase SHA-256")
        for number in (self.window_start, self.window_end, self.limit, self.units):
            if type(number) is not int or not 0 <= number <= 2**53 - 1:
                raise ValueError("Capacity and window values must be nonnegative safe integers")
        if self.window_end <= self.window_start or self.units < 1:
            raise ValueError("Resource window must advance and units must be positive")


@dataclass(frozen=True)
class ResourceOperation:
    """Persisted operation receipt; worker credentials are deliberately absent."""

    operation_id: str
    owner: str
    intent: str
    resource: str
    status: str
    units: int
    window_start: int
    window_end: int
    artifact: str | None
    artifact_sha256: str | None


@dataclass(frozen=True)
class ResourceUsage:
    """One read snapshot of accounted units; reading never anchors a new window."""

    window_start: int | None
    window_end: int | None
    reserved: int
    started: int
    succeeded: int


TransactionCustody = Callable[[sqlite3.Connection, "ResourceOperation"], None]
"""Dependent custody run inside a ledger write transaction before it commits."""


def _operation(row: sqlite3.Row) -> ResourceOperation:
    """Project a stored row without exposing its worker settlement credential."""
    return ResourceOperation(
        **{field: row[field] for field in ResourceOperation.__dataclass_fields__}
    )


class ResourceLedger:
    """Serialise resource admission in the existing billing SQLite database."""

    def __init__(self, path: str) -> None:
        """Open the shared ledger without modifying listening or purchase tables.

        Parameters
        ----------
        path : str
            Shared billing database path, or an isolated in-memory test database.

        Raises
        ------
        BaseException
            Resource ledger initialisation failed.
        """
        self.storage_path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        close_with_owner(self, self._db)
        try:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.row_factory = sqlite3.Row
            initialise_resource_schema(self._db, "resource-ledger")
            initialise_resource_schema(self._db, "resource-workers")
            self._db.commit()
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        """Close this connection after all owned dispatch work has settled or been handed over."""
        with self._lock:
            self._db.close()

    @contextmanager
    def _write(self) -> Iterator[None]:
        """Hold database write admission until commit, rolling back every interrupted attempt."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def technical_window(self, owner: str, *, now: int) -> tuple[int, int]:
        """Resolve the durable account-wide 86400-second technical capacity window.

        Parameters
        ----------
        owner : str
            Server-authenticated account; all resource classes share its clock.
        now : int
            Server UTC epoch seconds. Clock rollback before the persisted start
            refuses admission instead of resetting consumed capacity.

        Returns
        -------
        tuple[int, int]
            Inclusive start and exclusive end. First use anchors the window;
            first use after expiry starts another, independently of billing cycles.

        Raises
        ------
        ResourceConflict
            Server time precedes the recorded resource window.
        ValueError
            The owner or window parameters are outside the accepted limits.

        Notes
        -----
        This only selects a window. Call ``reserve`` with these bounds and the
        server policy to consume capacity. Old operation retries retain their
        original bounds even after this account window advances.
        """
        if not isinstance(owner, str) or not owner.strip() or len(owner.encode()) > 256:
            raise ValueError("Resource owner must contain 1..256 UTF-8 bytes")
        if type(now) is not int or not 0 <= now <= 2**53 - 1 - 86400:
            raise ValueError("Resource time must permit a safe integer window")
        with self._write():
            prior = self._db.execute(
                "SELECT window_start, window_end FROM resource_windows WHERE owner=?", (owner,)
            ).fetchone()
            if prior is not None:
                start, end = int(prior["window_start"]), int(prior["window_end"])
                if now < start:
                    raise ResourceConflict("Server time precedes the resource window")
                if now < end:
                    return start, end
            end = now + 86400
            self._db.execute(
                "INSERT INTO resource_windows VALUES (?,?,?) "
                "ON CONFLICT(owner) DO UPDATE SET "
                "window_start=excluded.window_start, window_end=excluded.window_end",
                (owner, now, end),
            )
            return now, end

    def existing(
        self, owner: str, intent: str, resource: str, request_sha256: str, units: int = 1
    ) -> ResourceOperation | None:
        """Find an earlier exact operation for this intent without resolving any policy.

        Replay of completed, running or released work needs no entitlement lookup.

        Parameters
        ----------
        owner : str
            Account whose records may be accessed.
        intent : str
            Operation intent used to recognise a repeated request.
        resource : str
            Resource category charged by the operation.
        request_sha256 : str
            Digest used to verify that the original request is unchanged.
        units : int
            Quantity of the resource requested.

        Returns
        -------
        ResourceOperation | None
            The original receipt, or None when the intent was never admitted.

        Raises
        ------
        ResourceConflict
            The intent already names a different resource, request or unit count.
        """
        with self._lock:
            prior = self._db.execute(
                "SELECT * FROM resource_operations WHERE owner=? AND intent=?", (owner, intent)
            ).fetchone()
            if prior is None:
                return None
            if (prior["resource"], prior["request_sha256"], prior["units"]) != (
                resource,
                request_sha256,
                units,
            ):
                raise ResourceConflict("Intent already names a different resource operation")
            return _operation(prior)

    def reserve(
        self, intent: ResourceIntent, *, now: int, within: TransactionCustody | None = None
    ) -> ResourceOperation:
        """Admit units atomically, or return the original exact operation on retry.

        Parameters
        ----------
        intent : ResourceIntent
            Verified account, canonical request digest and admission policy.
        now : int
            Server UTC epoch seconds; new admission requires the supplied window.
        within : TransactionCustody | None
            Dependent custody for a still-reserved operation, executed on this
            connection before the admission transaction commits. An exception
            rolls back a new admission together with that custody.

        Returns
        -------
        ResourceOperation
            Original receipt for retries, including released or completed operations.

        Raises
        ------
        ResourceCapacityExceeded
            The operation would exceed the available resource capacity.
        ResourceConflict
            Reused intent changes the operation, the window is inactive or capacity is exhausted.
        """
        with self._write():
            prior = self._db.execute(
                "SELECT * FROM resource_operations WHERE owner=? AND intent=?",
                (intent.owner, intent.intent),
            ).fetchone()
            if prior is not None:
                if (prior["resource"], prior["request_sha256"], prior["units"]) != (
                    intent.resource,
                    intent.request_sha256,
                    intent.units,
                ):
                    raise ResourceConflict("Intent already names a different resource operation")
                existing = _operation(prior)
                if within is not None and existing.status == "reserved":
                    within(self._db, existing)
                return existing
            if type(now) is not int or not intent.window_start <= now < intent.window_end:
                raise ResourceConflict("Resource admission window is not active")
            used = self._used(intent.owner, intent.resource, intent.window_start, intent.window_end)
            if used + intent.units > intent.limit:
                raise ResourceCapacityExceeded("Resource operation capacity exhausted")
            key = uuid.uuid4().hex
            self._db.execute(
                "INSERT INTO resource_operations VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,'reserved',NULL,NULL,NULL)",
                (
                    key,
                    intent.owner,
                    intent.intent,
                    intent.resource,
                    intent.request_sha256,
                    intent.policy,
                    intent.tier,
                    intent.window_start,
                    intent.window_end,
                    intent.limit,
                    intent.units,
                ),
            )
            admitted = self.get(intent.owner, key)
            if within is not None:
                within(self._db, admitted)
            return admitted

    def get(self, owner: str, operation_id: str) -> ResourceOperation:
        """Read the authenticated owner's receipt; missing or foreign IDs raise KeyError."""
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM resource_operations WHERE owner=? AND operation_id=?",
                (owner, operation_id),
            ).fetchone()
            if row is None:
                raise KeyError("Resource operation not found")
            return _operation(row)

    def _used(self, owner: str, resource: str, start: int, end: int) -> int:
        """Count reserved, running and successful units in one persisted window."""
        row = self._db.execute(
            "SELECT COALESCE(SUM(units),0) FROM resource_operations "
            "WHERE owner=? AND resource=? AND window_start=? AND window_end=? "
            "AND status!='released'",
            (owner, resource, start, end),
        ).fetchone()
        return int(row[0])

    def used(self, owner: str, resource: str, window_start: int, window_end: int) -> int:
        """Return accounted units, including unresolved work; reading consumes nothing."""
        with self._lock:
            return self._used(owner, resource, window_start, window_end)

    def usage(self, owner: str, resource: str, *, now: int) -> ResourceUsage:
        """Read account capacity in one SQLite snapshot without advancing its clock."""
        with self._lock:
            row = self._db.execute(
                "SELECT w.window_start,w.window_end,"
                "COALESCE(SUM(CASE WHEN o.status='reserved' THEN o.units ELSE 0 END),0),"
                "COALESCE(SUM(CASE WHEN o.status='started' THEN o.units ELSE 0 END),0),"
                "COALESCE(SUM(CASE WHEN o.status='succeeded' THEN o.units ELSE 0 END),0) "
                "FROM resource_windows w LEFT JOIN resource_operations o "
                "ON o.owner=w.owner AND o.resource=? "
                "AND o.window_start=w.window_start AND o.window_end=w.window_end "
                "WHERE w.owner=? "
                "GROUP BY w.window_start,w.window_end",
                (resource, owner),
            ).fetchone()
            if row is None:
                return ResourceUsage(None, None, 0, 0, 0)
            if now < int(row[0]):
                raise ResourceConflict("Server time precedes the resource window")
            if now >= int(row[1]):
                return ResourceUsage(None, None, 0, 0, 0)
            return ResourceUsage(*(int(value) for value in row))

    def operations(
        self, owner: str, resource: str, *, after: str = "", limit: int = 25
    ) -> tuple[list[ResourceOperation], str | None]:
        """Page owned receipts in stable identifier order, including older windows.

        The cursor is an opaque operation ID, not a chronological timestamp.
        Requesting another account's cursor reveals none of its receipts.
        """
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Operation page size must be between 1 and 100")
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM resource_operations WHERE owner=? AND resource=? "
                "AND operation_id>? ORDER BY operation_id LIMIT ?",
                (owner, resource, after, limit + 1),
            ).fetchall()
            page = [_operation(row) for row in rows[:limit]]
            return page, page[-1].operation_id if len(rows) > limit else None

    def start(
        self,
        owner: str,
        operation_id: str,
        *,
        guard_identity: str | None = None,
        within: TransactionCustody | None = None,
    ) -> str | None:
        """Claim dispatch once and return its private settlement token, else None.

        A retry cannot acquire another token. Lost tokens require reconciliation;
        elapsed time and client disconnect never authorize automatic redispatch.
        A supplied guard identity is recorded atomically with the dispatch token;
        the caller must hold that kernel guard throughout computation and settlement.
        Optional dependent custody runs only for a successful claim, before commit;
        its refusal rolls back dispatch and guard provenance together. This lets an
        orchestration owner fence account erasure atomically without a second ledger.
        """
        with self._write():
            self.get(owner, operation_id)
            token = uuid.uuid4().hex
            changed = self._db.execute(
                "UPDATE resource_operations SET status='started',worker=? "
                "WHERE owner=? AND operation_id=? AND status='reserved'",
                (token, owner, operation_id),
            ).rowcount
            if changed and guard_identity is not None:
                self._db.execute(
                    "INSERT INTO resource_worker_guards VALUES (?,?,?)",
                    (operation_id, token, guard_identity),
                )
            if changed and within is not None:
                within(self._db, self.get(owner, operation_id))
            return token if changed else None

    def guarded_worker(self, owner: str, operation_id: str, lock_identity: str) -> str:
        """Read recovery fencing only for the exact persisted kernel-guard identity.

        The recovery caller must hold that guard exclusively until release ends.
        Old admissions without guard provenance cannot be inferred abandoned.
        """
        with self._lock:
            self.get(owner, operation_id)
            row = self._db.execute(
                "SELECT g.worker,g.lock_identity,o.worker FROM resource_worker_guards g "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.owner=? AND o.operation_id=?",
                (owner, operation_id),
            ).fetchone()
            if row is None or row[1] != lock_identity or row[0] != row[2]:
                raise ResourceConflict("Worker quiescence provenance is unavailable")
            return str(row[0])

    def finish(
        self, owner: str, operation_id: str, worker: str, *, artifact: str, sha256: str
    ) -> ResourceOperation:
        """Settle once after durable result publication; refuse different replayed results.

        The artifact is an internal storage reference, never a client-supplied URL.
        The dispatch owner must verify that it exists and matches its digest.
        """
        if (
            not artifact
            or len(artifact.encode()) > 1024
            or not re.fullmatch(r"[0-9a-f]{64}", sha256)
        ):
            raise ValueError("Durable artifact reference and SHA-256 are required")
        with self._write():
            self.get(owner, operation_id)
            row = self._db.execute(
                "SELECT worker FROM resource_operations WHERE owner=? AND operation_id=?",
                (owner, operation_id),
            ).fetchone()
            if not worker or row["worker"] != worker:
                raise ResourceConflict("Only the admitted worker may settle this operation")
            current = self.get(owner, operation_id)
            if current.status == "succeeded" and (current.artifact, current.artifact_sha256) == (
                artifact,
                sha256,
            ):
                return current
            if current.status != "started":
                raise ResourceConflict("Resource operation cannot accept this result")
            self._db.execute(
                "UPDATE resource_operations SET status='succeeded',artifact=?,artifact_sha256=? "
                "WHERE owner=? AND operation_id=?",
                (artifact, sha256, owner, operation_id),
            )
            return self.get(owner, operation_id)

    def release(
        self,
        owner: str,
        operation_id: str,
        *,
        worker: str | None = None,
        within: TransactionCustody | None = None,
    ) -> ResourceOperation:
        """Release pre-dispatch work or a worker-confirmed failure; never refund success.

        Omitting worker cancels only reserved work. Running work requires its
        settlement token and external confirmation that no result was produced.
        A supplied ``within`` check runs in the same transaction immediately before
        the status change and may refuse the release by raising.
        """
        with self._write():
            current = self.get(owner, operation_id)
            if current.status == "released":
                return current
            if current.status == "succeeded":
                raise ResourceConflict("Completed resource operations cannot be released")
            has_results = self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_results'"
            ).fetchone()
            if (
                has_results
                and self._db.execute(
                    "SELECT 1 FROM resource_results WHERE identity=?",
                    (result_identity(owner, operation_id),),
                ).fetchone()
            ):
                raise ResourceConflict("Published resource results cannot be released")
            row = self._db.execute(
                "SELECT worker FROM resource_operations WHERE owner=? AND operation_id=?",
                (owner, operation_id),
            ).fetchone()
            if current.status == "started" and (not worker or row["worker"] != worker):
                raise ResourceConflict("Running work needs worker-confirmed failure")
            if within is not None:
                within(self._db, current)
            self._db.execute(
                "UPDATE resource_operations SET status='released' WHERE owner=? AND operation_id=?",
                (owner, operation_id),
            )
            return self.get(owner, operation_id)

    def requeue_abandoned(
        self,
        owner: str,
        operation_id: str,
        *,
        worker: str,
        within: TransactionCustody | None = None,
    ) -> ResourceOperation:
        """Return a kernel-fenced, unpublished started operation to ``reserved`` once.

        Parameters
        ----------
        owner : str
            Exact started operation owned by ``owner``.
        operation_id : str
            Exact started operation owned by ``owner``.
        worker : str
            Verified worker settlement token proved abandoned via kernel fencing.
        within : TransactionCustody | None
            Optional dependent custody callback (for example updating lease counts
            and clearing the prior launch attempt) executed atomically before commit.

        Returns
        -------
        ResourceOperation
            Updated receipt back in ``reserved`` status, keeping its original quota unit.

        Raises
        ------
        ResourceConflict
            Operation is not ``started``, worker token mismatches, a published result
            already exists, or dependent custody refuses re-leasing.
        """
        with self._write():
            current = self.get(owner, operation_id)
            if current.status != "started":
                raise ResourceConflict("Only started resource operations can be re-leased")
            has_results = self._db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_results'"
            ).fetchone()
            if (
                has_results
                and self._db.execute(
                    "SELECT 1 FROM resource_results WHERE identity=?",
                    (result_identity(owner, operation_id),),
                ).fetchone()
            ):
                raise ResourceConflict("Published resource results cannot be re-leased")
            row = self._db.execute(
                "SELECT worker FROM resource_operations WHERE owner=? AND operation_id=?",
                (owner, operation_id),
            ).fetchone()
            if not worker or row["worker"] != worker:
                raise ResourceConflict("Running work needs worker-confirmed failure")
            if within is not None:
                within(self._db, current)
            self._db.execute(
                "DELETE FROM resource_worker_guards WHERE operation_id=?",
                (operation_id,),
            )
            self._db.execute(
                "UPDATE resource_operations SET status='reserved',worker=NULL "
                "WHERE owner=? AND operation_id=? AND status='started' AND worker=?",
                (owner, operation_id, worker),
            )
            return self.get(owner, operation_id)
