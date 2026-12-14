# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Encrypted Edge Runtime Store Tests
"""Real SQLite, encryption, bounds, deletion, and recovery tests."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.edge_runtime.codec import EdgeCodecError, seal_json
from fluctara.edge_runtime.contracts import RuntimeEventKind
from fluctara.edge_runtime.storage_records import (
    event_aad,
    event_aad_from_header,
    event_digest,
    event_header_from_row,
    package_aad,
)
from fluctara.edge_runtime.store import EdgeRuntimeStore, EdgeStoreError
from tests.unit.edge_runtime_test_support import NOW, package_update

KEY = b"e" * 32


def _tamper_sqlite(
    db_path: Path,
    statement: str,
    parameters: tuple[object, ...] = (),
) -> None:
    """Apply a raw SQL mutation directly to an on-disk store database."""

    with closing(sqlite3.connect(db_path)) as raw_db, raw_db:
        raw_db.execute(statement, parameters)


def _tamper_sqlite_many(
    db_path: Path,
    statement: str,
    rows: Iterable[tuple[object, ...]],
) -> None:
    """Apply a batch raw SQL mutation directly to an on-disk store database."""

    with closing(sqlite3.connect(db_path)) as raw_db, raw_db:
        raw_db.executemany(statement, rows)


def _fetch_sqlite_row(
    db_path: Path,
    query: str,
    parameters: tuple[object, ...] = (),
) -> sqlite3.Row:
    """Fetch one row from an on-disk store database with explicit connection closure."""

    with closing(sqlite3.connect(db_path)) as raw_db:
        raw_db.row_factory = sqlite3.Row
        row = raw_db.execute(query, parameters).fetchone()
    assert isinstance(row, sqlite3.Row)
    return row


def test_store_initialization_key_binding_and_runtime_ownership(tmp_path: Path) -> None:
    """Verify initial custody permissions, key binding, runtime ownership, and ceiling checks."""

    path = tmp_path / "private" / "edge.db"
    with EdgeRuntimeStore(path, KEY, "runtime-1") as store:
        assert store.counts() == (0, 0, 0, None)
        assert store.current_package() is None
        assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(EdgeStoreError, match="different edge runtime"):
        EdgeRuntimeStore(path, KEY, "runtime-2")
    with pytest.raises(EdgeStoreError, match="key authentication"):
        EdgeRuntimeStore(path, b"x" * 32, "runtime-1")
    with pytest.raises(EdgeStoreError, match="ceiling"):
        EdgeRuntimeStore(tmp_path / "bad.db", KEY, "runtime-1", max_pending_events=0)
    with EdgeRuntimeStore(path, KEY, "runtime-1") as reopened:
        assert reopened.counts() == (0, 0, 0, None)


def test_package_custody_is_encrypted_monotonic_and_idempotent(tmp_path: Path) -> None:
    """Verify monotonic encrypted package installs, idempotency, and conflict handling."""

    edge_path = tmp_path / "edge.db"
    with EdgeRuntimeStore(edge_path, KEY, "runtime-1") as store:
        first = package_update()
        assert store.install_package(first)
        assert not store.install_package(first)
        assert store.current_package() == first
        raw = _fetch_sqlite_row(edge_path, "SELECT ciphertext FROM packages")["ciphertext"]
        assert first.package.package_id.encode() not in raw

        third = package_update(
            sequence=3,
            previous=first.package.package_sha256,
        )
        with pytest.raises(EdgeStoreError, match="sequence"):
            store.install_package(third)
        wrong_predecessor = package_update(sequence=2, previous="f" * 64)
        with pytest.raises(EdgeStoreError, match="predecessor"):
            store.install_package(wrong_predecessor)
        second = package_update(sequence=2, previous=first.package.package_sha256)
        assert store.install_package(second)
        assert store.current_package() == second
        store.verify_integrity()

    fresh = tmp_path / "fresh.db"
    with (
        EdgeRuntimeStore(fresh, KEY, "runtime-1") as store,
        pytest.raises(EdgeStoreError, match="sequence one"),
    ):
        store.install_package(package_update(sequence=2, previous="a" * 64))

    conflict_path = tmp_path / "conflict.db"
    with EdgeRuntimeStore(conflict_path, KEY, "runtime-1") as conflict:
        _tamper_sqlite(
            conflict_path,
            "CREATE TRIGGER reject_package BEFORE INSERT ON packages "
            "BEGIN SELECT RAISE(ABORT, 'fixture conflict'); END",
        )
        with pytest.raises(EdgeStoreError, match="conflicts"):
            conflict.install_package(package_update())


def test_event_queue_filters_acknowledges_and_redacts_ciphertext(tmp_path: Path) -> None:
    """Verify pending event filtering, queue ceiling, acknowledgement, and redaction."""

    with EdgeRuntimeStore(tmp_path / "edge.db", KEY, "runtime-1", max_pending_events=2) as store:
        first = store.append_event(
            RuntimeEventKind.PACKAGE_INSTALLED,
            {"package_sha256": "a" * 64},
            created_at=NOW,
        )
        second = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "offline"},
            created_at=NOW,
        )
        assert first.header.sequence == 1
        assert second.header.previous_event_sha256 == first.header.event_sha256
        assert store.pending_events((RuntimeEventKind.PACKAGE_INSTALLED,), 10) == (first,)
        assert store.pending_events((), 10) == ()
        assert store.pending_events((RuntimeEventKind.PACKAGE_INSTALLED,), 0) == ()
        with pytest.raises(EdgeStoreError, match="ceiling"):
            store.append_event(RuntimeEventKind.OUTPUT_STOPPED, {"stop_reason": "full"})

        with pytest.raises(EdgeStoreError, match="non-empty and unique"):
            store.acknowledge(())
        with pytest.raises(EdgeStoreError, match="pending local events"):
            store.acknowledge(("evt-missing",))
        store.acknowledge((first.header.event_id,))
        with pytest.raises(EdgeStoreError, match="pending local events"):
            store.acknowledge((first.header.event_id,))
        assert store.counts()[:3] == (1, 1, 0)
        assert store.delete_acknowledged_payloads((first.header.event_id,)) == 1
        assert store.delete_acknowledged_payloads((first.header.event_id,)) == 0
        with pytest.raises(EdgeStoreError, match="only acknowledged"):
            store.delete_acknowledged_payloads((second.header.event_id,))
        assert store.counts()[:3] == (1, 1, 1)
        store.verify_integrity()


def test_concurrent_process_style_writers_keep_one_event_chain(tmp_path: Path) -> None:
    """Verify concurrent SQLite handles serialise into one unbroken hash chain."""

    path = tmp_path / "shared.db"
    EdgeRuntimeStore(path, KEY, "runtime-1").close()
    barrier = threading.Barrier(2)

    def append_one(reason: str) -> int:
        """Append one event after both worker handles reach the barrier."""

        with EdgeRuntimeStore(path, KEY, "runtime-1") as store:
            barrier.wait()
            return store.append_event(
                RuntimeEventKind.OUTPUT_STOPPED,
                {"stop_reason": reason},
            ).header.sequence

    with ThreadPoolExecutor(max_workers=2) as pool:
        sequences = tuple(pool.map(append_one, ("first", "second")))
    assert sorted(sequences) == [1, 2]
    with EdgeRuntimeStore(path, KEY, "runtime-1") as store:
        store.verify_integrity()


def test_deletion_rolls_back_when_its_receipt_cannot_be_queued(tmp_path: Path) -> None:
    """Verify atomic redaction rolls back when the deletion receipt hits queue ceiling."""

    bounded_path = tmp_path / "bounded.db"
    with EdgeRuntimeStore(
        bounded_path,
        KEY,
        "runtime-1",
        max_pending_events=1,
    ) as store:
        acknowledged = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "acknowledged"},
        )
        store.acknowledge((acknowledged.header.event_id,))
        store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "still-pending"},
        )
        with pytest.raises(EdgeStoreError, match="pending-event ceiling"):
            store.redact_with_deletion_receipt(
                (acknowledged.header.event_id,),
                "d" * 64,
            )
        row = _fetch_sqlite_row(
            bounded_path,
            "SELECT payload_deleted FROM events WHERE event_id = ?",
            (acknowledged.header.event_id,),
        )
        assert row["payload_deleted"] == 0


def test_store_rejects_ciphertext_chain_and_deletion_tampering(tmp_path: Path) -> None:
    """Verify integrity checks reject ciphertext, digest chain, and tombstone tampering."""

    def populated(name: str) -> tuple[Path, str]:
        """Create one encrypted store seeded with a single pending event."""

        db_path = tmp_path / name
        with EdgeRuntimeStore(db_path, KEY, "runtime-1") as seeded:
            event = seeded.append_event(RuntimeEventKind.OUTPUT_STOPPED, {"stop_reason": "test"})
            return db_path, event.header.event_id

    cipher_path, event_id = populated("cipher.db")
    _tamper_sqlite(
        cipher_path,
        "UPDATE events SET ciphertext = ? WHERE event_id = ?",
        (b"broken", event_id),
    )
    with pytest.raises(EdgeStoreError, match="authentication"):
        EdgeRuntimeStore(cipher_path, KEY, "runtime-1")

    chain_path, event_id = populated("chain.db")
    _tamper_sqlite(
        chain_path,
        "UPDATE events SET payload_sha256 = ? WHERE event_id = ?",
        ("f" * 64, event_id),
    )
    with pytest.raises(EdgeStoreError, match="hash chain"):
        EdgeRuntimeStore(chain_path, KEY, "runtime-1")

    deleted_path, event_id = populated("deleted.db")
    with EdgeRuntimeStore(deleted_path, KEY, "runtime-1") as store:
        store.acknowledge((event_id,))
        store.delete_acknowledged_payloads((event_id,))
    _tamper_sqlite(
        deleted_path,
        "UPDATE events SET nonce = ? WHERE event_id = ?",
        (b"retained", event_id),
    )
    with pytest.raises(EdgeStoreError, match="retains ciphertext"):
        EdgeRuntimeStore(deleted_path, KEY, "runtime-1")

    digest_path, event_id = populated("digest.db")
    with EdgeRuntimeStore(digest_path, KEY, "runtime-1") as store:
        row = _fetch_sqlite_row(
            digest_path,
            "SELECT * FROM events WHERE event_id = ?",
            (event_id,),
        )
        header = event_header_from_row(row)
        nonce, ciphertext, _ = seal_json(KEY, event_aad_from_header(header), {"changed": True})
        _tamper_sqlite(
            digest_path,
            "UPDATE events SET nonce = ?, ciphertext = ? WHERE event_id = ?",
            (nonce, ciphertext, event_id),
        )
        with pytest.raises(EdgeStoreError, match="payload digest"):
            store.pending_events((RuntimeEventKind.OUTPUT_STOPPED,), 1)


def test_store_rejects_authenticated_package_and_metadata_corruption(tmp_path: Path) -> None:
    """Verify package authentication failure and missing or forged metadata checks."""

    path = tmp_path / "edge.db"
    with EdgeRuntimeStore(path, KEY, "runtime-1") as store:
        store.install_package(package_update())
        _tamper_sqlite(path, "UPDATE packages SET ciphertext = ?", (b"broken",))
        with pytest.raises(EdgeStoreError, match="package authentication"):
            store.current_package()

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM packages")
        db.execute("DELETE FROM metadata WHERE key = 'key_nonce'")
    with pytest.raises(EdgeStoreError, match="key authentication"):
        EdgeRuntimeStore(path, KEY, "runtime-1")

    invalid_check = tmp_path / "invalid-check.db"
    with EdgeRuntimeStore(invalid_check, KEY, "runtime-1") as store:
        nonce, ciphertext, _ = seal_json(KEY, b"runtime-1", {"runtime_id": "wrong"})
        _tamper_sqlite_many(
            invalid_check,
            "UPDATE metadata SET value = ? WHERE key = ?",
            ((nonce, "key_nonce"), (ciphertext, "key_check")),
        )
        with pytest.raises(EdgeStoreError, match="key check is invalid"):
            store.verify_integrity()


def test_store_validates_constructor_bounds_pending_limits_and_deletion_receipts(
    tmp_path: Path,
) -> None:
    """Verify fail-closed constructor checks, strict pending limits, and atomic redaction."""

    bool_dir = tmp_path / "bool-max"
    with pytest.raises(EdgeStoreError, match="ceiling"):
        EdgeRuntimeStore(bool_dir / "edge.db", KEY, "runtime-1", max_pending_events=True)
    assert not bool_dir.exists()

    bad_id_dir = tmp_path / "bad-id"
    for invalid_id in ("", "Runtime With Spaces", "r" * 129):
        with pytest.raises(EdgeStoreError, match="runtime identifier"):
            EdgeRuntimeStore(bad_id_dir / "edge.db", KEY, invalid_id)
    assert not bad_id_dir.exists()

    bad_key_dir = tmp_path / "bad-key"
    with pytest.raises(EdgeCodecError, match="32 bytes"):
        EdgeRuntimeStore(bad_key_dir / "edge.db", b"short", "runtime-1")
    assert not bad_key_dir.exists()

    with EdgeRuntimeStore(tmp_path / "receipts.db", KEY, "runtime-1") as store:
        first = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "done"},
            created_at=NOW,
        )
        store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "second"},
            created_at=NOW,
        )
        with pytest.raises(EdgeStoreError, match="limit"):
            store.pending_events((RuntimeEventKind.OUTPUT_STOPPED,), True)
        assert store.pending_events((RuntimeEventKind.OUTPUT_STOPPED,), -1) == ()

        with pytest.raises(EdgeStoreError, match="deletion receipt"):
            store.redact_with_deletion_receipt((first.header.event_id,), "not-a-sha256")
        with pytest.raises(EdgeStoreError, match="only acknowledged"):
            store.redact_with_deletion_receipt((first.header.event_id,), "d" * 64)

        store.acknowledge((first.header.event_id,))
        assert store.redact_with_deletion_receipt((first.header.event_id,), "d" * 64) == 1
        assert store.redact_with_deletion_receipt((first.header.event_id,), "e" * 64) == 0

        receipts = store.pending_events((RuntimeEventKind.PAYLOADS_DELETED,), 10)
        assert [event.payload for event in receipts] == [
            {"deletion_receipt": "d" * 64, "deleted_payloads": 1},
            {"deletion_receipt": "e" * 64, "deleted_payloads": 0},
        ]
        store.verify_integrity()


def test_verify_integrity_rejects_package_chain_header_sequence_and_tombstone_tampering(
    tmp_path: Path,
) -> None:
    """Verify full package chain, event sequence, flag, header, and tombstone custody checks."""

    first = package_update()
    second = package_update(sequence=2, previous=first.package.package_sha256)

    pkg_hist = tmp_path / "pkg_hist.db"
    with EdgeRuntimeStore(pkg_hist, KEY, "runtime-1") as store:
        store.install_package(first)
        store.install_package(second)
        _tamper_sqlite(
            pkg_hist,
            "UPDATE packages SET ciphertext = ? WHERE release_sequence = 1",
            (b"broken",),
        )
        with pytest.raises(EdgeStoreError, match="package authentication"):
            store.verify_integrity()

    pkg_gap = tmp_path / "pkg_gap.db"
    with EdgeRuntimeStore(pkg_gap, KEY, "runtime-1") as store:
        store.install_package(first)
        store.install_package(second)
        _tamper_sqlite(pkg_gap, "DELETE FROM packages WHERE release_sequence = 1")
        with pytest.raises(EdgeStoreError, match="package chain"):
            store.verify_integrity()

    pkg_type = tmp_path / "pkg_type.db"
    with EdgeRuntimeStore(pkg_type, KEY, "runtime-1") as store:
        store.install_package(first)
        _tamper_sqlite(
            pkg_type,
            "UPDATE packages SET nonce = 'not-bytes' WHERE release_sequence = 1",
        )
        with pytest.raises(EdgeStoreError, match="package authentication"):
            store.current_package()

    pkg_meta = tmp_path / "pkg_meta.db"
    with EdgeRuntimeStore(pkg_meta, KEY, "runtime-1") as store:
        store.install_package(first)
        forged_sha = "f" * 64
        nonce, ciphertext, _ = seal_json(
            KEY,
            package_aad(1, forged_sha),
            first.model_dump(mode="json", by_alias=True),
        )
        _tamper_sqlite(
            pkg_meta,
            "UPDATE packages SET update_sha256 = ?, nonce = ?, ciphertext = ? "
            "WHERE release_sequence = 1",
            (forged_sha, nonce, ciphertext),
        )
        with pytest.raises(EdgeStoreError, match="package metadata"):
            store.current_package()

    seq_gap = tmp_path / "seq_gap.db"
    with EdgeRuntimeStore(seq_gap, KEY, "runtime-1") as store:
        event = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "test"},
            created_at=NOW,
        )
        forged_event_sha = event_digest(
            event.header.event_id,
            2,
            RuntimeEventKind.OUTPUT_STOPPED,
            NOW,
            event.header.payload_sha256,
            None,
        )
        forged_aad = event_aad(
            event.header.event_id,
            2,
            RuntimeEventKind.OUTPUT_STOPPED,
            NOW,
            event.header.payload_sha256,
            None,
            forged_event_sha,
        )
        nonce, ciphertext, _ = seal_json(KEY, forged_aad, {"stop_reason": "test"})
        _tamper_sqlite(
            seq_gap,
            "UPDATE events SET sequence = 2, event_sha256 = ?, nonce = ?, ciphertext = ? "
            "WHERE event_id = ?",
            (forged_event_sha, nonce, ciphertext, event.header.event_id),
        )
        with pytest.raises(EdgeStoreError, match="hash chain"):
            store.verify_integrity()

    unack_path = tmp_path / "unack_tombstone.db"
    with EdgeRuntimeStore(unack_path, KEY, "runtime-1") as store:
        event = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "test"},
            created_at=NOW,
        )
        _tamper_sqlite(
            unack_path,
            "UPDATE events SET payload_deleted = 1, nonce = NULL, ciphertext = NULL "
            "WHERE event_id = ?",
            (event.header.event_id,),
        )
        with pytest.raises(EdgeStoreError, match="unacknowledged"):
            store.verify_integrity()

    bad_flags = tmp_path / "bad_flags.db"
    with EdgeRuntimeStore(bad_flags, KEY, "runtime-1") as store:
        event = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "test"},
            created_at=NOW,
        )
        _tamper_sqlite(
            bad_flags,
            "UPDATE events SET acknowledged = 2 WHERE event_id = ?",
            (event.header.event_id,),
        )
        with pytest.raises(EdgeStoreError, match="state flags"):
            store.verify_integrity()

    bad_header = tmp_path / "bad_header.db"
    with EdgeRuntimeStore(bad_header, KEY, "runtime-1") as store:
        event = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "test"},
            created_at=NOW,
        )
        _tamper_sqlite(
            bad_header,
            "UPDATE events SET kind = 'not_a_kind' WHERE event_id = ?",
            (event.header.event_id,),
        )
        with pytest.raises(EdgeStoreError, match="event header"):
            store.verify_integrity()

    null_live = tmp_path / "null_live.db"
    with EdgeRuntimeStore(null_live, KEY, "runtime-1") as store:
        event = store.append_event(
            RuntimeEventKind.OUTPUT_STOPPED,
            {"stop_reason": "test"},
            created_at=NOW,
        )
        _tamper_sqlite(
            null_live,
            "UPDATE events SET nonce = NULL WHERE event_id = ?",
            (event.header.event_id,),
        )
        with pytest.raises(EdgeStoreError, match="event authentication"):
            store.verify_integrity()
