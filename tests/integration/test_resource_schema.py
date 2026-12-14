# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resource schema compatibility integration
"""Qualify schema adoption and refusal through the real resource-store constructors."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_queue import ResourceQueue
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_schema import ResourceSchemaError, initialise_resource_schema


def test_unversioned_custody_adoption_preserves_rows_and_replays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Adopt existing version-one tables without modifying encrypted bytes or admission identity."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-schema-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "schema", "audio_generations", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    try:
        row = ledger.reserve(intent, now=110)
        worker = ledger.start("owner", row.operation_id)
        assert worker is not None
        results.publish("owner", row.operation_id, worker, b"preserved", "application/octet-stream")
    finally:
        ledger.close()
        results.close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM schema_version")
        db.execute("DROP TABLE resource_worker_guards")
        db.execute("INSERT INTO schema_version VALUES ('billing',91,'unchanged')")
        original = db.execute("SELECT * FROM resource_results").fetchall()
        chunks = db.execute("SELECT * FROM resource_result_chunks").fetchall()
    ledger, results = ResourceLedger(path), ResourceResults(path)
    try:
        assert ledger.reserve(intent, now=210).operation_id == row.operation_id
        assert results.read("owner", row.operation_id)[1] == b"preserved"
    finally:
        ledger.close()
        results.close()
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute("SELECT * FROM resource_results").fetchall() == original
        assert db.execute("SELECT * FROM resource_result_chunks").fetchall() == chunks
        assert db.execute(
            "SELECT component,version FROM schema_version ORDER BY component"
        ).fetchall() == [
            ("billing", 91),
            ("resource-ledger", 1),
            ("resource-results", 1),
            ("resource-workers", 1),
        ]


@pytest.mark.parametrize("store", [ResourceLedger, ResourceResults, ResourceQueue])
@pytest.mark.parametrize("fault", ["future", "old", "missing", "altered"])
def test_incompatible_schema_refuses_without_mutation(
    tmp_path: Path,
    store: type[ResourceLedger] | type[ResourceResults] | type[ResourceQueue],
    fault: str,
) -> None:
    """Version mismatch or damaged schema cannot be overwritten by older store code."""
    path = str(tmp_path / "billing.db")
    opened = store(path)
    opened.close()
    table = {
        ResourceLedger: "resource_windows",
        ResourceResults: "resource_result_chunks",
        ResourceQueue: "resource_queue",
    }[store]
    with closing(sqlite3.connect(path)) as db, db:
        if fault in {"future", "old"}:
            db.execute("UPDATE schema_version SET version=?", (2 if fault == "future" else 0,))
        elif fault == "missing":
            db.execute(f"DROP TABLE {table}")
        else:
            db.execute(f"ALTER TABLE {table} ADD COLUMN unsupported TEXT")
        before = list(db.iterdump())
    with pytest.raises(ResourceSchemaError):
        store(path)
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert list(db.iterdump()) == before


def test_schema_initializer_requires_transaction() -> None:
    """The public schema initializer cannot partially write outside caller transaction custody."""
    db = sqlite3.connect(":memory:")
    try:
        with pytest.raises(ResourceSchemaError, match="transaction"):
            initialise_resource_schema(db, "resource-ledger")
        assert db.execute("SELECT name FROM sqlite_master").fetchall() == []
    finally:
        db.close()


@pytest.mark.parametrize("fault", ["future", "missing"])
def test_worker_guard_schema_refuses_incompatible_recovery(tmp_path: Path, fault: str) -> None:
    """A future or incomplete worker protocol is never silently adopted as safe quiescence."""
    path = str(tmp_path / "billing.db")
    ledger = ResourceLedger(path)
    ledger.close()
    with closing(sqlite3.connect(path)) as db, db:
        if fault == "future":
            db.execute("UPDATE schema_version SET version=2 WHERE component='resource-workers'")
        else:
            db.execute("DROP TABLE resource_worker_guards")
        before = list(db.iterdump())
    with pytest.raises(ResourceSchemaError):
        ResourceLedger(path)
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert list(db.iterdump()) == before


def test_unversioned_queue_shape_is_adopted_without_rewriting_entries(tmp_path: Path) -> None:
    """An exact pre-version queue table gains its version marker and keeps stored rows."""
    path = str(tmp_path / "billing.db")
    with closing(sqlite3.connect(path)) as db, db:
        # The shape check is exact after whitespace normalisation, by design.
        db.execute(
            "CREATE TABLE resource_queue (\n operation_id TEXT PRIMARY KEY,\n"
            " sequence INTEGER NOT NULL UNIQUE CHECK(sequence > 0),\n"
            " request TEXT, failure TEXT\n )"
        )
        db.execute("INSERT INTO resource_queue VALUES ('a', 1, 'phi1:kept', NULL)")
    ResourceQueue(path).close()
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute("SELECT * FROM resource_queue").fetchall() == [
            ("a", 1, "phi1:kept", None)
        ]
        assert db.execute(
            "SELECT version FROM schema_version WHERE component='resource-queue'"
        ).fetchone() == (1,)
