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
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.edge_runtime.codec import seal_json
from fluctara.edge_runtime.contracts import RuntimeEventKind
from fluctara.edge_runtime.storage_records import event_aad_from_header, event_header_from_row
from fluctara.edge_runtime.store import EdgeRuntimeStore, EdgeStoreError
from tests.unit.edge_runtime_test_support import NOW, package_update

KEY = b"e" * 32


def test_store_initialization_key_binding_and_runtime_ownership(tmp_path: Path) -> None:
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
    store = EdgeRuntimeStore(path, KEY, "runtime-1")
    store.close()
    store._secure_files()  # noqa: SLF001


def test_package_custody_is_encrypted_monotonic_and_idempotent(tmp_path: Path) -> None:
    with EdgeRuntimeStore(tmp_path / "edge.db", KEY, "runtime-1") as store:
        first = package_update()
        assert store.install_package(first)
        assert not store.install_package(first)
        assert store.current_package() == first
        raw = store._db.execute("SELECT ciphertext FROM packages").fetchone()[0]  # noqa: SLF001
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

    fresh = tmp_path / "fresh.db"
    with (
        EdgeRuntimeStore(fresh, KEY, "runtime-1") as store,
        pytest.raises(EdgeStoreError, match="sequence one"),
    ):
        store.install_package(package_update(sequence=2, previous="a" * 64))

    conflict = EdgeRuntimeStore(tmp_path / "conflict.db", KEY, "runtime-1")
    conflict._db.execute(  # noqa: SLF001
        "CREATE TRIGGER reject_package BEFORE INSERT ON packages "
        "BEGIN SELECT RAISE(ABORT, 'fixture conflict'); END"
    )
    with pytest.raises(EdgeStoreError, match="conflicts"):
        conflict.install_package(package_update())
    conflict.close()


def test_event_queue_filters_acknowledges_and_redacts_ciphertext(tmp_path: Path) -> None:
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
    path = tmp_path / "shared.db"
    EdgeRuntimeStore(path, KEY, "runtime-1").close()
    barrier = threading.Barrier(2)

    def append_one(reason: str) -> int:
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
    with EdgeRuntimeStore(
        tmp_path / "bounded.db",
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
        row = store._db.execute(  # noqa: SLF001
            "SELECT payload_deleted FROM events WHERE event_id = ?",
            (acknowledged.header.event_id,),
        ).fetchone()
        assert row[0] == 0


def test_store_rejects_ciphertext_chain_and_deletion_tampering(tmp_path: Path) -> None:
    def populated(name: str) -> tuple[EdgeRuntimeStore, str]:
        store = EdgeRuntimeStore(tmp_path / name, KEY, "runtime-1")
        event = store.append_event(RuntimeEventKind.OUTPUT_STOPPED, {"stop_reason": "test"})
        return store, event.header.event_id

    store, event_id = populated("cipher.db")
    store._db.execute(  # noqa: SLF001
        "UPDATE events SET ciphertext = ? WHERE event_id = ?", (b"broken", event_id)
    )
    with pytest.raises(EdgeStoreError, match="authentication"):
        store.verify_integrity()
    store.close()

    store, event_id = populated("chain.db")
    store._db.execute(  # noqa: SLF001
        "UPDATE events SET payload_sha256 = ? WHERE event_id = ?", ("f" * 64, event_id)
    )
    with pytest.raises(EdgeStoreError, match="hash chain"):
        store.verify_integrity()
    store.close()

    store, event_id = populated("deleted.db")
    store.acknowledge((event_id,))
    store.delete_acknowledged_payloads((event_id,))
    store._db.execute(  # noqa: SLF001
        "UPDATE events SET nonce = ? WHERE event_id = ?", (b"retained", event_id)
    )
    with pytest.raises(EdgeStoreError, match="retains ciphertext"):
        store.verify_integrity()
    store.close()

    store, event_id = populated("digest.db")
    row = store._db.execute(  # noqa: SLF001
        "SELECT * FROM events WHERE event_id = ?", (event_id,)
    ).fetchone()
    header = event_header_from_row(row)
    nonce, ciphertext, _ = seal_json(KEY, event_aad_from_header(header), {"changed": True})
    store._db.execute(  # noqa: SLF001
        "UPDATE events SET nonce = ?, ciphertext = ? WHERE event_id = ?",
        (nonce, ciphertext, event_id),
    )
    with pytest.raises(EdgeStoreError, match="payload digest"):
        store.pending_events((RuntimeEventKind.OUTPUT_STOPPED,), 1)
    store.close()


def test_store_rejects_authenticated_package_and_metadata_corruption(tmp_path: Path) -> None:
    path = tmp_path / "edge.db"
    store = EdgeRuntimeStore(path, KEY, "runtime-1")
    store.install_package(package_update())
    store._db.execute("UPDATE packages SET ciphertext = ?", (b"broken",))  # noqa: SLF001
    with pytest.raises(EdgeStoreError, match="package authentication"):
        store.current_package()
    store.close()

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM packages")
        db.execute("DELETE FROM metadata WHERE key = 'key_nonce'")
    with pytest.raises(EdgeStoreError, match="key authentication"):
        EdgeRuntimeStore(path, KEY, "runtime-1")

    invalid_check = tmp_path / "invalid-check.db"
    store = EdgeRuntimeStore(invalid_check, KEY, "runtime-1")
    nonce, ciphertext, _ = seal_json(KEY, b"runtime-1", {"runtime_id": "wrong"})
    store._db.executemany(  # noqa: SLF001
        "UPDATE metadata SET value = ? WHERE key = ?",
        ((nonce, "key_nonce"), (ciphertext, "key_check")),
    )
    with pytest.raises(EdgeStoreError, match="key check is invalid"):
        store.verify_integrity()
    store.close()
