# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Intervention Evidence Graph Store
"""Owner-scoped pseudonymous graph revisions with authenticated chain heads."""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from fluctara.config import is_production, privacy_hmac_key
from fluctara.contracts.evidence_graph import (
    EvidenceGraphRevision,
    EvidenceObject,
    EvidenceObjectKind,
    EvidenceObjectState,
    EvidenceRelation,
    EvidenceRelationType,
    canonical_evidence_graph_json,
    evidence_graph_digest,
    summarize_evidence_graph,
)
from fluctara.platform.sqlite_paths import close_with_owner, ensure_sqlite_parent

_DEV_KEY = b"fluctara-evidence-graph-development-only-key-v1"
_MAX_QUERY_SCAN = 10_000

_CREATE_SUBJECTS = """
CREATE TABLE IF NOT EXISTS evidence_subject_mappings (
    owner_id TEXT NOT NULL,
    subject_hash TEXT NOT NULL,
    subject_ref TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(owner_id, subject_hash),
    UNIQUE(owner_id, subject_ref)
)
"""

_CREATE_HEADS = """
CREATE TABLE IF NOT EXISTS evidence_graph_heads (
    graph_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    subject_ref TEXT NOT NULL,
    purpose_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    latest_revision INTEGER NOT NULL,
    head_digest TEXT NOT NULL,
    head_revision_mac TEXT NOT NULL,
    head_mac TEXT NOT NULL,
    integrity_key_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_id, idempotency_key)
)
"""

_CREATE_REVISIONS = """
CREATE TABLE IF NOT EXISTS evidence_graph_revisions (
    graph_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    revision_json TEXT NOT NULL,
    revision_digest TEXT NOT NULL,
    previous_digest TEXT,
    previous_mac TEXT NOT NULL,
    revision_mac TEXT NOT NULL,
    integrity_key_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY(graph_id, revision),
    FOREIGN KEY(graph_id) REFERENCES evidence_graph_heads(graph_id)
)
"""


class EvidenceIdempotencyConflict(ValueError):
    """An idempotency key was reused with different canonical content."""


class EvidenceRevisionConflict(ValueError):
    """A correction did not target the current exact revision."""


class EvidenceIntegrityError(RuntimeError):
    """Stored graph evidence failed authenticated replay."""


@dataclass(frozen=True)
class EvidenceGraphIntegrity:
    """Authenticated replay result for one complete graph history."""

    valid: bool
    verified_revisions: int
    revision_count: int
    head_digest: str | None
    first_invalid_revision: int | None = None


def derive_evidence_graph_integrity_key(material: str | None = None) -> bytes:
    """Derive a domain-separated evidence key from privacy HMAC material."""
    configured = material if material is not None else privacy_hmac_key()
    if not configured:
        if is_production():
            raise RuntimeError(
                "FLUCTARA_PRIVACY_HMAC_KEY must be explicit for evidence graphs "
                "when FLUCTARA_PRODUCTION=true"
            )
        source = _DEV_KEY
    else:
        source = configured.encode("utf-8")
    if is_production() and len(source) < 32:
        raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must contain at least 32 bytes")
    return hmac.new(
        source,
        b"fluctara-intervention-evidence-graph-integrity-v1",
        hashlib.sha256,
    ).digest()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _mac(key: bytes, label: bytes, value: object) -> str:
    return hmac.new(
        key,
        label + b"\0" + _canonical(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class EvidenceGraphStore:
    """SQLite authority for pseudonymous append-only evidence graph revisions."""

    def __init__(self, path: str | Path, *, integrity_key: bytes | None = None) -> None:
        """Open the evidence graph with its integrity key."""
        self.path = str(path)
        self._in_memory = self.path == ":memory:"
        self._key = bytes(integrity_key or derive_evidence_graph_integrity_key())
        if len(self._key) < 32:
            raise RuntimeError("evidence graph integrity key must be at least 32 bytes")
        self._key_id = hashlib.sha256(
            b"fluctara-evidence-graph-key-id-v1\0" + self._key
        ).hexdigest()[:16]
        self._lock = threading.RLock()
        ensure_sqlite_parent(self.path)
        self._shared: sqlite3.Connection | None = None
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._configure(self._shared)
        with self._connection() as conn:
            conn.execute(_CREATE_SUBJECTS)
            conn.execute(_CREATE_HEADS)
            conn.execute(_CREATE_REVISIONS)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_evidence_owner_updated "
                "ON evidence_graph_heads(owner_id, updated_at DESC)"
            )
            conn.commit()

    @staticmethod
    def _configure(conn: sqlite3.Connection) -> None:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            yield self._shared
            return
        conn = sqlite3.connect(self.path, timeout=5.0)
        self._configure(conn)
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    @contextmanager
    def _transaction(conn: sqlite3.Connection) -> Iterator[None]:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            conn.rollback()
            raise

    def close(self) -> None:
        """Close the shared in-memory connection, if one exists."""
        with self._lock:
            if self._shared is not None:
                self._shared.close()
                self._shared = None

    def create_graph(
        self,
        owner_id: str,
        subject_id: str,
        idempotency_key: str,
        purpose_id: str,
        objects: Sequence[EvidenceObject],
        relations: Sequence[EvidenceRelation],
    ) -> dict[str, Any]:
        """Create or idempotently replay one initial graph revision."""
        _validate_private_identifier(subject_id, "subject_id")
        _validate_private_identifier(owner_id, "owner_id")
        _validate_private_identifier(idempotency_key, "idempotency_key", maximum=128)
        subject_hash = self._subject_hash(owner_id, subject_id)
        request_digest = _digest(
            {
                "subject_hash": subject_hash,
                "purpose_id": purpose_id,
                "objects": [item.model_dump(mode="json") for item in objects],
                "relations": [item.model_dump(mode="json") for item in relations],
            }
        )
        with self._lock, self._connection() as conn, self._transaction(conn):
            replay = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE owner_id=? AND idempotency_key=?",
                (owner_id, idempotency_key),
            ).fetchone()
            if replay is not None:
                if str(replay["request_digest"]) != request_digest:
                    raise EvidenceIdempotencyConflict(
                        "evidence graph idempotency key conflicts with canonical request"
                    )
                # Keep the head and its history in the same snapshot until verified.
                payload = self._graph_from_head(conn, replay)
                conn.rollback()
                return payload
            subject_ref = self._subject_ref(conn, owner_id, subject_hash)
            graph_id = f"graph-{uuid.uuid4().hex}"
            recorded_at = _now()
            graph = EvidenceGraphRevision(
                schema="fluctara.evidence-graph.v1",
                graph_id=graph_id,
                revision=1,
                subject_ref=subject_ref,
                purpose_id=purpose_id,
                recorded_at=recorded_at,
                previous_revision_digest=None,
                correction_reason=None,
                objects=list(objects),
                relations=list(relations),
            )
            digest = evidence_graph_digest(graph)
            initial_previous_mac = self._initial_previous_mac(graph_id)
            revision_mac = self._revision_mac(graph, digest, initial_previous_mac)
            head_mac = self._head_mac(
                graph_id=graph_id,
                owner_id=owner_id,
                subject_ref=subject_ref,
                purpose_id=purpose_id,
                idempotency_key=idempotency_key,
                request_digest=request_digest,
                revision=1,
                digest=digest,
                revision_mac=revision_mac,
                created_at=recorded_at,
                updated_at=recorded_at,
            )
            conn.execute(
                """
                INSERT INTO evidence_graph_heads(
                    graph_id, owner_id, subject_ref, purpose_id, idempotency_key,
                    request_digest, latest_revision, head_digest, head_revision_mac,
                    head_mac, integrity_key_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
                """,
                (
                    graph_id,
                    owner_id,
                    subject_ref,
                    purpose_id,
                    idempotency_key,
                    request_digest,
                    digest,
                    revision_mac,
                    head_mac,
                    self._key_id,
                    recorded_at,
                    recorded_at,
                ),
            )
            self._insert_revision(conn, graph, digest, initial_previous_mac, revision_mac)
            row = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE graph_id=?",
                (graph_id,),
            ).fetchone()
            if row is None:
                raise EvidenceIntegrityError("created evidence graph head disappeared")
            payload = self._graph_from_head(conn, row)
            conn.commit()
            return payload

    def correct_graph(
        self,
        owner_id: str,
        graph_id: str,
        expected_revision: int,
        correction_reason: str,
        objects: Sequence[EvidenceObject],
        relations: Sequence[EvidenceRelation],
    ) -> dict[str, Any] | None:
        """Append one exact correction to the current owned graph."""
        with self._lock, self._connection() as conn, self._transaction(conn):
            head = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE graph_id=? AND owner_id=?",
                (graph_id, owner_id),
            ).fetchone()
            if head is None:
                conn.rollback()
                return None
            latest_revision = int(head["latest_revision"])
            if latest_revision != expected_revision:
                conn.rollback()
                raise EvidenceRevisionConflict(
                    f"expected revision {expected_revision}, current revision is {latest_revision}"
                )
            previous = self._revision_row(conn, graph_id, latest_revision)
            # A correction must never replace an inconsistent head or extend damaged history.
            self._require_integrity(conn, head)
            previous_graph = EvidenceGraphRevision.model_validate_json(
                str(previous["revision_json"])
            )
            changed = {
                "objects": [item.model_dump(mode="json") for item in objects],
                "relations": [item.model_dump(mode="json") for item in relations],
            }
            existing = {
                "objects": [item.model_dump(mode="json") for item in previous_graph.objects],
                "relations": [item.model_dump(mode="json") for item in previous_graph.relations],
            }
            if changed == existing:
                conn.rollback()
                raise EvidenceRevisionConflict("correction must change canonical graph content")
            graph = EvidenceGraphRevision(
                schema="fluctara.evidence-graph.v1",
                graph_id=graph_id,
                revision=latest_revision + 1,
                subject_ref=str(head["subject_ref"]),
                purpose_id=str(head["purpose_id"]),
                recorded_at=_now(),
                previous_revision_digest=str(previous["revision_digest"]),
                correction_reason=correction_reason,
                objects=list(objects),
                relations=list(relations),
            )
            digest = evidence_graph_digest(graph)
            previous_mac = str(previous["revision_mac"])
            revision_mac = self._revision_mac(graph, digest, previous_mac)
            head_mac = self._head_mac(
                graph_id=graph_id,
                owner_id=owner_id,
                subject_ref=str(head["subject_ref"]),
                purpose_id=str(head["purpose_id"]),
                idempotency_key=str(head["idempotency_key"]),
                request_digest=str(head["request_digest"]),
                revision=graph.revision,
                digest=digest,
                revision_mac=revision_mac,
                created_at=str(head["created_at"]),
                updated_at=graph.recorded_at,
            )
            self._insert_revision(conn, graph, digest, previous_mac, revision_mac)
            conn.execute(
                """
                UPDATE evidence_graph_heads
                SET latest_revision=?, head_digest=?, head_revision_mac=?,
                    head_mac=?, updated_at=?
                WHERE graph_id=? AND owner_id=?
                """,
                (
                    graph.revision,
                    digest,
                    revision_mac,
                    head_mac,
                    graph.recorded_at,
                    graph_id,
                    owner_id,
                ),
            )
            refreshed = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE graph_id=? AND owner_id=?",
                (graph_id, owner_id),
            ).fetchone()
            if refreshed is None:
                raise EvidenceIntegrityError("corrected evidence graph head disappeared")
            payload = self._graph_from_head(conn, refreshed)
            conn.commit()
            return payload

    def get_graph(self, owner_id: str, graph_id: str) -> dict[str, Any] | None:
        """Return one owned latest graph; foreign and absent IDs are indistinguishable."""
        with self._lock, self._connection() as conn:
            head = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE graph_id=? AND owner_id=?",
                (graph_id, owner_id),
            ).fetchone()
            return self._graph_from_head(conn, head) if head is not None else None

    def list_history(self, owner_id: str, graph_id: str) -> list[dict[str, Any]] | None:
        """Return every immutable revision for one owned graph."""
        with self._lock, self._connection() as conn:
            head = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE graph_id=? AND owner_id=?",
                (graph_id, owner_id),
            ).fetchone()
            if head is None:
                return None
            self._require_integrity(conn, head)
            rows = conn.execute(
                "SELECT * FROM evidence_graph_revisions WHERE graph_id=? ORDER BY revision",
                (graph_id,),
            ).fetchall()
            return [self._revision_payload(row) for row in rows]

    def comparison_sources(
        self,
        owner_id: str,
        graph_id: str,
        base_revision: int,
        target_revision: int,
        expected_current_revision: int,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
        """Read three revisions in one owner-scoped integrity-checked snapshot.

        A stale expected head is a conflict, not a request to compare whatever
        happens to be current. Historical revisions remain immutable.
        """
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN")
            try:
                head = conn.execute(
                    "SELECT * FROM evidence_graph_heads WHERE graph_id=? AND owner_id=?",
                    (graph_id, owner_id),
                ).fetchone()
                if head is None:
                    return None
                self._require_integrity(conn, head)
                current_revision = int(head["latest_revision"])
                if current_revision != expected_current_revision:
                    raise EvidenceRevisionConflict(
                        "Evidence graph revision changed; reload comparison"
                    )
                if not 1 <= base_revision < target_revision <= current_revision:
                    raise ValueError(
                        "comparison revisions must be ascending and at or below current"
                    )
                return (
                    self._revision_payload(self._revision_row(conn, graph_id, base_revision)),
                    self._revision_payload(self._revision_row(conn, graph_id, target_revision)),
                    self._revision_payload(self._revision_row(conn, graph_id, current_revision)),
                )
            finally:
                conn.rollback()

    def query_graphs(
        self,
        owner_id: str,
        *,
        object_kind: EvidenceObjectKind | None = None,
        object_id: str | None = None,
        object_state: EvidenceObjectState | None = None,
        relation_type: EvidenceRelationType | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Query latest owned graphs by exact typed provenance fields."""
        if not 1 <= limit <= 200:
            raise ValueError("evidence graph limit must be between 1 and 200")
        with self._lock, self._connection() as conn:
            heads = conn.execute(
                """
                SELECT * FROM evidence_graph_heads
                WHERE owner_id=?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (owner_id, _MAX_QUERY_SCAN + 1),
            ).fetchall()
            if len(heads) > _MAX_QUERY_SCAN:
                raise ValueError("evidence graph query scan exceeds 10000 owned graphs")
            matched: list[dict[str, Any]] = []
            for head in heads:
                payload = self._graph_from_head(conn, head)
                graph = EvidenceGraphRevision.model_validate(payload["graph"])
                if object_kind is not None and not any(
                    item.kind is object_kind for item in graph.objects
                ):
                    continue
                if object_id is not None and not any(
                    item.object_id == object_id for item in graph.objects
                ):
                    continue
                if object_state is not None and not any(
                    item.state is object_state for item in graph.objects
                ):
                    continue
                if relation_type is not None and not any(
                    item.relation_type is relation_type for item in graph.relations
                ):
                    continue
                matched.append(payload)
                if len(matched) == limit:
                    break
            return matched

    def export_graph(self, owner_id: str, graph_id: str) -> dict[str, Any] | None:
        """Export pseudonymous immutable history with no raw subject mapping."""
        history = self.list_history(owner_id, graph_id)
        if history is None:
            return None
        return self._export_document(graph_id, history)

    def export_owner(self, owner_id: str) -> list[dict[str, Any]]:
        """Every graph of ``owner_id``, oldest first, each as :meth:`export_graph` exports it.

        Access and portability requests use this (since 2026-11-24). The subject
        mappings stay out, as in a single export, and a graph whose chain no longer
        verifies raises :class:`EvidenceIntegrityError` instead of being left out.
        """
        with self._lock, self._connection() as conn:
            heads = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE owner_id=? ORDER BY created_at, graph_id",
                (owner_id,),
            ).fetchall()
            documents = []
            for head in heads:
                self._require_integrity(conn, head)
                rows = conn.execute(
                    "SELECT * FROM evidence_graph_revisions WHERE graph_id=? ORDER BY revision",
                    (str(head["graph_id"]),),
                ).fetchall()
                history = [self._revision_payload(row) for row in rows]
                documents.append(self._export_document(str(head["graph_id"]), history))
            return documents

    @staticmethod
    def _export_document(graph_id: str, history: list[dict[str, Any]]) -> dict[str, Any]:
        """Return the pseudonymous export document of one graph's verified history."""
        return {
            "schema": "fluctara.evidence-graph-export.v1",
            "graph_id": graph_id,
            "causal_conclusion": "not_inferred",
            "subject_identity_included": False,
            "revisions": history,
        }

    def pseudonymise_subject(self, owner_id: str, subject_id: str) -> dict[str, Any]:
        """Delete the raw-subject mapping while retaining immutable pseudonymous evidence."""
        _validate_private_identifier(subject_id, "subject_id")
        subject_hash = self._subject_hash(owner_id, subject_id)
        with self._lock, self._connection() as conn, self._transaction(conn):
            mapping = conn.execute(
                """
                SELECT subject_ref FROM evidence_subject_mappings
                WHERE owner_id=? AND subject_hash=?
                """,
                (owner_id, subject_hash),
            ).fetchone()
            if mapping is None:
                conn.rollback()
                return {"mapping_deleted": False, "retained_graphs": 0}
            subject_ref = str(mapping["subject_ref"])
            retained = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM evidence_graph_heads
                    WHERE owner_id=? AND subject_ref=?
                    """,
                    (owner_id, subject_ref),
                ).fetchone()[0]
            )
            conn.execute(
                """
                DELETE FROM evidence_subject_mappings
                WHERE owner_id=? AND subject_hash=?
                """,
                (owner_id, subject_hash),
            )
            conn.commit()
            return {"mapping_deleted": True, "retained_graphs": retained}

    def verify_integrity(
        self,
        owner_id: str,
        graph_id: str,
    ) -> EvidenceGraphIntegrity | None:
        """Replay one owned graph history and authenticated chain head."""
        with self._lock, self._connection() as conn:
            head = conn.execute(
                "SELECT * FROM evidence_graph_heads WHERE graph_id=? AND owner_id=?",
                (graph_id, owner_id),
            ).fetchone()
            if head is None:
                return None
            revisions = conn.execute(
                "SELECT * FROM evidence_graph_revisions WHERE graph_id=? ORDER BY revision",
                (graph_id,),
            ).fetchall()
            return self._verify_rows(head, revisions)

    def _subject_hash(self, owner_id: str, subject_id: str) -> str:
        return hmac.new(
            self._key,
            b"fluctara-evidence-subject-lookup-v1\0"
            + owner_id.encode("utf-8")
            + b"\0"
            + subject_id.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _subject_ref(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        subject_hash: str,
    ) -> str:
        existing = conn.execute(
            """
            SELECT subject_ref FROM evidence_subject_mappings
            WHERE owner_id=? AND subject_hash=?
            """,
            (owner_id, subject_hash),
        ).fetchone()
        if existing is not None:
            return str(existing["subject_ref"])
        subject_ref = f"subject:{uuid.uuid4().hex}"
        conn.execute(
            """
            INSERT INTO evidence_subject_mappings(
                owner_id, subject_hash, subject_ref, created_at
            ) VALUES (?, ?, ?, ?)
            """,
            (owner_id, subject_hash, subject_ref, _now()),
        )
        return subject_ref

    def _initial_previous_mac(self, graph_id: str) -> str:
        return _mac(
            self._key,
            b"evidence-graph-genesis-v1",
            {"graph_id": graph_id, "integrity_key_id": self._key_id},
        )

    def _revision_mac(
        self,
        graph: EvidenceGraphRevision,
        digest: str,
        previous_mac: str,
    ) -> str:
        return _mac(
            self._key,
            b"evidence-graph-revision-v1",
            {
                "graph_id": graph.graph_id,
                "revision": graph.revision,
                "revision_json": canonical_evidence_graph_json(graph),
                "revision_digest": digest,
                "previous_digest": graph.previous_revision_digest,
                "previous_mac": previous_mac,
                "integrity_key_id": self._key_id,
            },
        )

    def _head_mac(
        self,
        *,
        graph_id: str,
        owner_id: str,
        subject_ref: str,
        purpose_id: str,
        idempotency_key: str,
        request_digest: str,
        revision: int,
        digest: str,
        revision_mac: str,
        created_at: str,
        updated_at: str,
    ) -> str:
        return _mac(
            self._key,
            b"evidence-graph-head-v1",
            {
                "graph_id": graph_id,
                "owner_id": owner_id,
                "subject_ref": subject_ref,
                "purpose_id": purpose_id,
                "idempotency_key": idempotency_key,
                "request_digest": request_digest,
                "latest_revision": revision,
                "head_digest": digest,
                "head_revision_mac": revision_mac,
                "integrity_key_id": self._key_id,
                "created_at": created_at,
                "updated_at": updated_at,
            },
        )

    def _insert_revision(
        self,
        conn: sqlite3.Connection,
        graph: EvidenceGraphRevision,
        digest: str,
        previous_mac: str,
        revision_mac: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO evidence_graph_revisions(
                graph_id, revision, revision_json, revision_digest,
                previous_digest, previous_mac, revision_mac, integrity_key_id,
                recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                graph.graph_id,
                graph.revision,
                canonical_evidence_graph_json(graph),
                digest,
                graph.previous_revision_digest,
                previous_mac,
                revision_mac,
                self._key_id,
                graph.recorded_at,
            ),
        )

    @staticmethod
    def _revision_row(
        conn: sqlite3.Connection,
        graph_id: str,
        revision: int,
    ) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT * FROM evidence_graph_revisions
            WHERE graph_id=? AND revision=?
            """,
            (graph_id, revision),
        ).fetchone()
        if row is None:
            raise EvidenceIntegrityError("evidence graph revision is missing")
        return cast(sqlite3.Row, row)

    def _graph_from_head(
        self,
        conn: sqlite3.Connection,
        head: sqlite3.Row,
    ) -> dict[str, Any]:
        self._require_integrity(conn, head)
        row = self._revision_row(conn, str(head["graph_id"]), int(head["latest_revision"]))
        payload = self._revision_payload(row)
        payload["created_at"] = str(head["created_at"])
        payload["updated_at"] = str(head["updated_at"])
        return payload

    @staticmethod
    def _revision_payload(row: sqlite3.Row) -> dict[str, Any]:
        graph = EvidenceGraphRevision.model_validate_json(str(row["revision_json"]))
        return {
            "graph": graph.model_dump(by_alias=True, mode="json"),
            "revision_digest": str(row["revision_digest"]),
            "revision_mac": str(row["revision_mac"]),
            "integrity_key_id": str(row["integrity_key_id"]),
            "summary": summarize_evidence_graph(graph).model_dump(mode="json"),
        }

    def _require_integrity(self, conn: sqlite3.Connection, head: sqlite3.Row) -> None:
        rows = conn.execute(
            "SELECT * FROM evidence_graph_revisions WHERE graph_id=? ORDER BY revision",
            (str(head["graph_id"]),),
        ).fetchall()
        integrity = self._verify_rows(head, rows)
        if not integrity.valid:
            raise EvidenceIntegrityError(
                f"evidence graph integrity failed at revision {integrity.first_invalid_revision}"
            )

    def _verify_rows(
        self,
        head: sqlite3.Row,
        revisions: Sequence[sqlite3.Row],
    ) -> EvidenceGraphIntegrity:
        graph_id = str(head["graph_id"])
        latest_revision = int(head["latest_revision"])
        if str(head["integrity_key_id"]) != self._key_id:
            return EvidenceGraphIntegrity(False, 0, latest_revision, None, 1)
        previous_mac = self._initial_previous_mac(graph_id)
        previous_digest: str | None = None
        verified = 0
        head_digest: str | None = None
        for row in revisions:
            revision = int(row["revision"])
            if revision != verified + 1 or str(row["integrity_key_id"]) != self._key_id:
                return EvidenceGraphIntegrity(
                    False,
                    verified,
                    latest_revision,
                    head_digest,
                    revision,
                )
            try:
                graph = EvidenceGraphRevision.model_validate_json(str(row["revision_json"]))
            except ValueError:
                return EvidenceGraphIntegrity(
                    False,
                    verified,
                    latest_revision,
                    head_digest,
                    revision,
                )
            digest = evidence_graph_digest(graph)
            if (
                graph.graph_id != graph_id
                or graph.revision != revision
                or graph.previous_revision_digest != previous_digest
                or str(row["revision_digest"]) != digest
                or row["previous_digest"] != previous_digest
                or str(row["previous_mac"]) != previous_mac
                or str(row["recorded_at"]) != graph.recorded_at
            ):
                return EvidenceGraphIntegrity(
                    False,
                    verified,
                    latest_revision,
                    head_digest,
                    revision,
                )
            expected_mac = self._revision_mac(graph, digest, previous_mac)
            if not hmac.compare_digest(str(row["revision_mac"]), expected_mac):
                return EvidenceGraphIntegrity(
                    False,
                    verified,
                    latest_revision,
                    head_digest,
                    revision,
                )
            previous_digest = digest
            previous_mac = expected_mac
            head_digest = digest
            verified += 1
        expected_head_mac = self._head_mac(
            graph_id=graph_id,
            owner_id=str(head["owner_id"]),
            subject_ref=str(head["subject_ref"]),
            purpose_id=str(head["purpose_id"]),
            idempotency_key=str(head["idempotency_key"]),
            request_digest=str(head["request_digest"]),
            revision=verified,
            digest=head_digest or "",
            revision_mac=previous_mac,
            created_at=str(head["created_at"]),
            updated_at=str(head["updated_at"]),
        )
        valid = (
            verified == latest_revision
            and head_digest == str(head["head_digest"])
            and hmac.compare_digest(previous_mac, str(head["head_revision_mac"]))
            and hmac.compare_digest(expected_head_mac, str(head["head_mac"]))
        )
        return EvidenceGraphIntegrity(
            valid,
            verified,
            latest_revision,
            head_digest,
            None if valid else verified + 1,
        )


def _validate_private_identifier(value: str, field: str, *, maximum: int = 256) -> None:
    if (
        not value
        or len(value) > maximum
        or any(ord(character) < 32 or 127 <= ord(character) <= 159 for character in value)
    ):
        raise ValueError(f"{field} must be bounded non-control text")


__all__ = [
    "EvidenceGraphIntegrity",
    "EvidenceGraphStore",
    "EvidenceIdempotencyConflict",
    "EvidenceIntegrityError",
    "EvidenceRevisionConflict",
    "derive_evidence_graph_integrity_key",
]
