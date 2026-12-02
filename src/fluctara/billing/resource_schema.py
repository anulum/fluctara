# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Versioned resource database schema
"""Validate and version resource tables inside their caller-owned initialisation transaction."""

import sqlite3
from datetime import UTC, datetime
from functools import lru_cache
from typing import Literal

ResourceComponent = Literal[
    "resource-ledger",
    "resource-results",
    "resource-workers",
    "resource-queue",
    "studio-exports",
    "studio-export-fences",
    "studio-export-attempts",
    "studio-export-leases",
]


class ResourceSchemaError(sqlite3.OperationalError):
    """An unknown version or incompatible table shape prevents resource-store admission."""


_SCHEMAS: dict[str, tuple[str, ...]] = {
    "studio-export-leases": (
        """
        CREATE TABLE IF NOT EXISTS studio_export_leases (
            operation_id TEXT PRIMARY KEY,
            slot_index INTEGER NOT NULL CHECK(slot_index >= 0),
            slot_lock_identity TEXT NOT NULL,
            lease_count INTEGER NOT NULL CHECK(lease_count >= 1),
            clean_exit INTEGER NOT NULL DEFAULT 0 CHECK(clean_exit IN (0,1))
        )
        """,
    ),
    "studio-export-attempts": (
        """
        CREATE TABLE IF NOT EXISTS studio_export_attempts (
            operation_id TEXT PRIMARY KEY, lock_identity TEXT NOT NULL
        )
        """,
    ),
    "studio-export-fences": (
        """
        CREATE TABLE IF NOT EXISTS studio_export_account_fences (
            owner_ref TEXT PRIMARY KEY CHECK(length(owner_ref)=64)
        )
        """,
    ),
    "studio-exports": (
        """
        CREATE TABLE IF NOT EXISTS studio_export_jobs (
            operation_id TEXT PRIMARY KEY,
            sequence INTEGER NOT NULL UNIQUE CHECK(sequence > 0),
            manifest TEXT NOT NULL, receipt TEXT,
            cancellation_requested INTEGER NOT NULL DEFAULT 0
                CHECK(cancellation_requested IN (0,1)),
            exit_kind TEXT CHECK(exit_kind IN ('failed','cancelled')),
            failure TEXT
        )
        """,
    ),
    "resource-queue": (
        """
        CREATE TABLE IF NOT EXISTS resource_queue (
            operation_id TEXT PRIMARY KEY,
            sequence INTEGER NOT NULL UNIQUE CHECK(sequence > 0),
            request TEXT, failure TEXT
        )
        """,
    ),
    "resource-workers": (
        """
        CREATE TABLE IF NOT EXISTS resource_worker_guards (
            operation_id TEXT PRIMARY KEY, worker TEXT NOT NULL,
            lock_identity TEXT NOT NULL
        )
        """,
    ),
    "resource-ledger": (
        """
        CREATE TABLE IF NOT EXISTS resource_operations (
            operation_id TEXT PRIMARY KEY, owner TEXT NOT NULL, intent TEXT NOT NULL,
            resource TEXT NOT NULL, request_sha256 TEXT NOT NULL,
            policy TEXT NOT NULL, tier TEXT NOT NULL,
            window_start INTEGER NOT NULL, window_end INTEGER NOT NULL,
            admitted_limit INTEGER NOT NULL, units INTEGER NOT NULL CHECK(units > 0),
            status TEXT NOT NULL
                CHECK(status IN ('reserved','started','succeeded','released')),
            worker TEXT, artifact TEXT, artifact_sha256 TEXT,
            UNIQUE(owner, intent), CHECK(window_end > window_start)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS resource_window_usage
        ON resource_operations(owner, resource, window_start, window_end, status)
        """,
        """
        CREATE TABLE IF NOT EXISTS resource_windows (
            owner TEXT PRIMARY KEY,
            window_start INTEGER NOT NULL,
            window_end INTEGER NOT NULL,
            CHECK(window_end = window_start + 86400)
        )
        """,
    ),
    "resource-results": (
        """
        CREATE TABLE IF NOT EXISTS resource_results
        (identity TEXT PRIMARY KEY, receipt TEXT NOT NULL)
        """,
        """
        CREATE TABLE IF NOT EXISTS resource_result_chunks (
            identity TEXT NOT NULL REFERENCES resource_results(identity),
            position INTEGER NOT NULL CHECK(position >= 0), payload TEXT NOT NULL,
            PRIMARY KEY(identity, position)
        )
        """,
    ),
}


@lru_cache(maxsize=8)
def _expected_schema(component: ResourceComponent) -> tuple[tuple[str, str], ...]:
    """Let SQLite canonicalize this version's declared table and index definitions."""
    reference = sqlite3.connect(":memory:")
    try:
        for statement in _SCHEMAS[component]:
            reference.execute(statement)
        return tuple(
            (name, " ".join(sql.split()))
            for name, sql in reference.execute(
                "SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name"
            )
        )
    finally:
        reference.close()


def initialise_resource_schema(db: sqlite3.Connection, component: ResourceComponent) -> None:
    """Create version one, adopt its exact unversioned shape or refuse incompatible custody.

    Parameters
    ----------
    db : sqlite3.Connection
        Connection already holding the caller's write transaction. This function
        never commits, rolls back or closes it.
    component : ResourceComponent
        Independent ledger, encrypted-results, worker-guard, render-queue or
        Studio export orchestration schema owner.

    Raises
    ------
    ResourceSchemaError
        Version or table definitions differ, or an existing schema is incomplete.

    Notes
    -----
    Adoption changes metadata only. Unknown versions cannot be downgraded, and
    unrelated billing components, extra indexes and triggers are left intact.
    """
    if not db.in_transaction:
        raise ResourceSchemaError("Resource schema initialisation requires a write transaction")
    db.execute(
        "CREATE TABLE IF NOT EXISTS schema_version "
        "(component TEXT PRIMARY KEY, version INTEGER NOT NULL, applied_at TEXT NOT NULL)"
    )
    version = db.execute(
        "SELECT version FROM schema_version WHERE component=?", (component,)
    ).fetchone()
    if version is not None and version[0] != 1:
        raise ResourceSchemaError("Unsupported resource schema version")
    expected = _expected_schema(component)
    existing = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL"))
    present = [name for name, _ in expected if name in existing]
    if present or version is not None:
        if len(present) != len(expected) or any(
            " ".join(existing[name].split()) != sql for name, sql in expected
        ):
            raise ResourceSchemaError("Resource schema differs from its supported definition")
    else:
        for statement in _SCHEMAS[component]:
            db.execute(statement)
    if version is None:
        db.execute(
            "INSERT INTO schema_version (component,version,applied_at) VALUES (?,1,?)",
            (component, datetime.now(UTC).isoformat()),
        )
