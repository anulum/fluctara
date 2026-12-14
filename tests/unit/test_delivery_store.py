# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivery Receipt Store Tests
"""Restart, subprocess, idempotency, reconciliation and tamper evidence."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.delivery import DeliveryEvent
from fluctara.evidence import UnknownDeliveryChannel
from fluctara.evidence.delivery import (
    DeliveryIntegrityError,
    DeliveryReceiptStore,
    IdempotencyConflict,
    _event_mac,
    derive_delivery_integrity_key,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/delivery_receipt_v1_examples.json"


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


def _create(store: DeliveryReceiptStore, owner: str = "owner") -> dict[str, Any]:
    value = _fixture()
    return store.create_receipt(
        owner,
        "receipt-request-1",
        value["ir_id"],
        value["ir_digest"],
        value["expected_channel_ids"],
    )


def _event(index: int) -> DeliveryEvent:
    return DeliveryEvent.model_validate(_fixture()["events"][index])


def test_receipt_survives_close_and_reopen_with_integrity(tmp_path: Path) -> None:
    """File-backed receipts and chain verification survive process lifecycle."""
    path = tmp_path / "delivery.db"
    first = DeliveryReceiptStore(path)
    receipt_id = _create(first)["receipt_id"]
    first.append_event("owner", receipt_id, _event(0))
    first.append_event("owner", receipt_id, _event(2))
    first.close()

    reopened = DeliveryReceiptStore(path)
    receipt = reopened.get_receipt("owner", receipt_id)
    assert receipt is not None
    assert receipt["event_count"] == 2
    assert receipt["reconciliation"]["status"] == "partial"
    integrity = reopened.verify_integrity("owner", receipt_id)
    assert integrity is not None
    assert integrity.valid is True


def test_real_subprocess_append_is_visible_after_restart(tmp_path: Path) -> None:
    """A fresh Python process appends to the same durable authority."""
    path = tmp_path / "delivery.db"
    store = DeliveryReceiptStore(path)
    receipt_id = _create(store)["receipt_id"]
    store.close()
    event_json = json.dumps(_fixture()["events"][0], separators=(",", ":"))
    code = (
        "import json,sys;"
        "from fluctara.contracts.delivery import DeliveryEvent;"
        "from fluctara.evidence.delivery import DeliveryReceiptStore;"
        "s=DeliveryReceiptStore(sys.argv[1]);"
        "r=s.append_event('owner',sys.argv[2],DeliveryEvent.model_validate(json.loads(sys.argv[3])));"
        "assert r and r['event_count']==1"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    subprocess.run(
        [sys.executable, "-c", code, str(path), receipt_id, event_json],
        check=True,
        env=env,
    )

    reopened = DeliveryReceiptStore(path)
    receipt = reopened.get_receipt("owner", receipt_id)
    assert receipt is not None
    assert receipt["event_count"] == 1
    integrity = reopened.verify_integrity("owner", receipt_id)
    assert integrity is not None
    assert integrity.valid is True


def test_owner_scope_and_idempotency_conflicts_fail_closed(tmp_path: Path) -> None:
    """Foreign owners see no oracle and keys bind exact canonical content."""
    store = DeliveryReceiptStore(tmp_path / "delivery.db")
    receipt = _create(store)
    receipt_id = receipt["receipt_id"]
    assert _create(store)["receipt_id"] == receipt_id
    assert store.get_receipt("attacker", receipt_id) is None
    assert store.verify_integrity("attacker", receipt_id) is None
    with pytest.raises(IdempotencyConflict):
        store.create_receipt(
            "owner",
            "receipt-request-1",
            "different-ir",
            receipt["ir_digest"],
            receipt["expected_channel_ids"],
        )

    store.append_event("owner", receipt_id, _event(0))
    replay = store.append_event("owner", receipt_id, _event(0))
    assert replay is not None
    assert replay["event_count"] == 1
    changed_value = _event(0).model_dump(mode="json")
    changed_value["checkpoint"] = "compiled"
    changed = DeliveryEvent.model_validate(changed_value)
    with pytest.raises(IdempotencyConflict):
        store.append_event("owner", receipt_id, changed)


def test_partial_reconciliation_preserves_incidents_and_unavailable(tmp_path: Path) -> None:
    """Mixed delivery is partial and unavailable measurement is not promoted."""
    store = DeliveryReceiptStore(tmp_path / "delivery.db")
    receipt_id = _create(store)["receipt_id"]
    for index in range(5):
        store.append_event("owner", receipt_id, _event(index))
    receipt = store.get_receipt("owner", receipt_id)
    assert receipt is not None
    assert receipt["reconciliation"]["status"] == "partial"
    channels = {channel["channel_id"]: channel for channel in receipt["reconciliation"]["channels"]}
    assert channels["audio-left"]["latest_observed_checkpoint"] == "delivered"
    assert channels["audio-left"]["unavailable_checkpoints"] == ["measured"]
    assert channels["visual-main"]["incidents"]["dropped"] is True
    assert channels["tactile-wrist"]["latest_observed_checkpoint"] is None


def test_all_checkpoints_survive_and_reconcile_without_erasure(tmp_path: Path) -> None:
    """Compiled, acknowledged, clipped, delayed and stopped evidence remains visible."""
    store = DeliveryReceiptStore(tmp_path / "delivery.db")
    receipt_id = _create(store)["receipt_id"]
    fixture = _fixture()
    for value in fixture["events"]:
        store.append_event("owner", receipt_id, DeliveryEvent.model_validate(value))
    receipt = store.get_receipt("owner", receipt_id)
    assert receipt is not None
    checkpoints = {event["checkpoint"] for event in receipt["events"]}
    assert checkpoints == {
        "requested",
        "compiled",
        "scheduled",
        "acknowledged",
        "delivered",
        "measured",
        "dropped",
        "clipped",
        "delayed",
        "stopped",
    }
    audio = receipt["reconciliation"]["channels"][0]
    assert audio["latest_observed_checkpoint"] == "stopped"
    assert audio["stopped_observed"] is True
    assert audio["incidents"] == {"dropped": False, "clipped": True, "delayed": True}


@pytest.mark.parametrize(
    "tamper",
    ["header", "mutate", "insert", "reorder", "delete", "truncate"],
)
def test_mutation_and_truncation_are_detected(tmp_path: Path, tamper: str) -> None:
    """Header, event-chain and signed-head attacks all fail closed."""
    path = tmp_path / "delivery.db"
    store = DeliveryReceiptStore(path)
    receipt_id = _create(store)["receipt_id"]
    store.append_event("owner", receipt_id, _event(0))
    store.append_event("owner", receipt_id, _event(2))
    with closing(sqlite3.connect(path)) as conn, conn:
        if tamper == "header":
            conn.execute(
                "UPDATE delivery_receipts SET ir_id='tampered' WHERE receipt_id=?",
                (receipt_id,),
            )
        elif tamper == "mutate":
            conn.execute(
                "UPDATE delivery_events SET event_json='{}' WHERE receipt_id=? AND sequence=1",
                (receipt_id,),
            )
        elif tamper == "insert":
            conn.execute(
                """
                INSERT INTO delivery_events(
                    receipt_id, sequence, event_id, idempotency_key, event_json,
                    event_digest, previous_mac, event_mac, integrity_key_id
                )
                SELECT receipt_id, 3, 'event-inserted', 'event-inserted',
                       event_json, event_digest, event_mac, event_mac, integrity_key_id
                FROM delivery_events WHERE receipt_id=? AND sequence=1
                """,
                (receipt_id,),
            )
        elif tamper == "reorder":
            conn.execute(
                "UPDATE delivery_events SET sequence=sequence+10 WHERE receipt_id=?",
                (receipt_id,),
            )
            conn.execute(
                "UPDATE delivery_events SET sequence=3-sequence+10 WHERE receipt_id=?",
                (receipt_id,),
            )
        elif tamper == "delete":
            conn.execute(
                "DELETE FROM delivery_events WHERE receipt_id=? AND sequence=1",
                (receipt_id,),
            )
        else:
            conn.execute(
                "DELETE FROM delivery_events WHERE receipt_id=? AND sequence=2",
                (receipt_id,),
            )
    integrity = store.verify_integrity("owner", receipt_id)
    assert integrity is not None
    assert integrity.valid is False


@pytest.mark.parametrize("tamper", ["header", "mutate", "delete", "head"])
def test_an_access_export_refuses_a_receipt_that_no_longer_verifies(
    tmp_path: Path, tamper: str
) -> None:
    """The export replays every receipt and raises rather than export or drop a bad one.

    Evidence graphs and claim lifecycles already did; receipts were returned as stored.
    """
    path = tmp_path / "delivery.db"
    store = DeliveryReceiptStore(path)
    first = _create(store)["receipt_id"]
    store.append_event("owner", first, _event(0))
    second = store.create_receipt(
        "owner",
        "receipt-request-2",
        _fixture()["ir_id"],
        _fixture()["ir_digest"],
        _fixture()["expected_channel_ids"],
    )["receipt_id"]
    other = _create(store, owner="other")["receipt_id"]
    exported = store.export_owner("owner")
    assert [receipt["receipt_id"] for receipt in exported] == [first, second]
    assert exported == [store.get_receipt("owner", first), store.get_receipt("owner", second)]
    with closing(sqlite3.connect(path)) as conn, conn:
        if tamper == "header":
            conn.execute(
                "UPDATE delivery_receipts SET ir_id='tampered' WHERE receipt_id=?", (second,)
            )
        elif tamper == "mutate":
            conn.execute(
                "UPDATE delivery_events SET event_json='{}' WHERE receipt_id=? AND sequence=1",
                (first,),
            )
        elif tamper == "delete":
            conn.execute("DELETE FROM delivery_events WHERE receipt_id=?", (first,))
        else:
            conn.execute(
                "UPDATE delivery_receipts SET checkpoint_mac=? WHERE receipt_id=?",
                ("0" * 64, second),
            )
    with pytest.raises(DeliveryIntegrityError, match="no longer verifies"):
        store.export_owner("owner")
    assert [receipt["receipt_id"] for receipt in store.export_owner("other")] == [other]


def test_an_owner_without_receipts_exports_nothing(tmp_path: Path) -> None:
    """No receipt, no row and no error."""
    assert DeliveryReceiptStore(tmp_path / "delivery.db").export_owner("nobody") == []


class _Clock:
    """Time source advanced by the test."""

    def __init__(self) -> None:
        """Start at a fixed instant."""
        self.now = datetime(2026, 9, 15, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        """Return the current setting."""
        return self.now


def test_events_carry_server_receive_time_and_creation_uses_the_clock(tmp_path: Path) -> None:
    """Receipt creation and every append are stamped with the server clock, not the event."""
    clock = _Clock()
    store = DeliveryReceiptStore(tmp_path / "delivery.db", clock=clock)
    receipt = _create(store)
    assert receipt["created_at"] == "2026-09-15T10:00:00+00:00"
    clock.now += timedelta(minutes=3)
    store.append_event("owner", receipt["receipt_id"], _event(2))
    clock.now += timedelta(minutes=7)
    replayed = store.append_event("owner", receipt["receipt_id"], _event(2))
    assert replayed is not None
    assert [event["received_at"] for event in replayed["events"]] == ["2026-09-15T10:03:00+00:00"]
    integrity = store.verify_integrity("owner", receipt["receipt_id"])
    assert integrity is not None
    assert integrity.valid is True


@pytest.mark.parametrize("forged", ["2026-09-15T09:00:00+00:00", None])
def test_changed_or_removed_receive_time_fails_verification(
    tmp_path: Path, forged: str | None
) -> None:
    """Moving the receive time, or erasing it to pose as an older link, breaks the chain."""
    path = tmp_path / "delivery.db"
    store = DeliveryReceiptStore(path, clock=_Clock())
    receipt_id = _create(store)["receipt_id"]
    store.append_event("owner", receipt_id, _event(2))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "UPDATE delivery_events SET received_at=? WHERE receipt_id=?",
            (forged, receipt_id),
        )
    integrity = store.verify_integrity("owner", receipt_id)
    assert integrity is not None
    assert (integrity.valid, integrity.first_invalid_sequence) == (False, 1)


def test_events_stored_before_receive_times_existed_still_verify(tmp_path: Path) -> None:
    """A database from before the column gains it, and its original links keep verifying."""
    path = tmp_path / "delivery.db"
    store = DeliveryReceiptStore(path)
    receipt_id = _create(store)["receipt_id"]
    store.close()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("ALTER TABLE delivery_events DROP COLUMN received_at")
        assert "received_at" not in {
            row[1] for row in conn.execute("PRAGMA table_info(delivery_events)")
        }

    migrated = DeliveryReceiptStore(path)
    migrated.append_event("owner", receipt_id, _event(2))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM delivery_events WHERE receipt_id=? AND sequence=1", (receipt_id,)
        ).fetchone()
        legacy_mac = _event_mac(
            migrated._key,
            {
                "receipt_id": receipt_id,
                "sequence": 1,
                "event_json": row["event_json"],
                "event_digest": row["event_digest"],
                "previous_mac": row["previous_mac"],
                "integrity_key_id": row["integrity_key_id"],
            },
            None,
        )
        conn.execute(
            "UPDATE delivery_events SET received_at=NULL, event_mac=? WHERE receipt_id=?",
            (legacy_mac, receipt_id),
        )
        conn.execute(
            "UPDATE delivery_receipts SET head_event_mac=?, checkpoint_mac=? WHERE receipt_id=?",
            (legacy_mac, migrated._checkpoint_mac(receipt_id, 1, legacy_mac), receipt_id),
        )
    receipt = migrated.get_receipt("owner", receipt_id)
    assert receipt is not None
    assert receipt["events"][0]["received_at"] is None
    integrity = migrated.verify_integrity("owner", receipt_id)
    assert integrity is not None
    assert integrity.valid is True


def test_derive_delivery_integrity_key_enforces_production_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit material derives a 32-byte key; production refuses absent or short keys."""
    dev_default = derive_delivery_integrity_key("")
    explicit = derive_delivery_integrity_key("a" * 32)
    other = derive_delivery_integrity_key("b" * 32)
    assert len(dev_default) == 32
    assert len(explicit) == 32
    assert explicit != dev_default
    assert explicit != other

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_PRIVACY_HMAC_KEY must be explicit"):
        derive_delivery_integrity_key()

    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "short-key")
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        derive_delivery_integrity_key()

    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "p" * 32)
    prod_key = derive_delivery_integrity_key()
    assert len(prod_key) == 32
    assert prod_key != dev_default


def test_store_rejects_short_explicit_integrity_key(tmp_path: Path) -> None:
    """Opening a receipt store with fewer than 32 key bytes fails closed."""
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        DeliveryReceiptStore(tmp_path / "short-key.db", integrity_key=b"too-short")


def test_in_memory_store_lifecycle_create_append_verify_and_close() -> None:
    """In-memory stores share one SQLite connection across operations until closed."""
    store = DeliveryReceiptStore(":memory:")
    receipt_id = _create(store)["receipt_id"]
    appended = store.append_event("owner", receipt_id, _event(0))
    assert appended is not None
    assert appended["event_count"] == 1
    fetched = store.get_receipt("owner", receipt_id)
    assert fetched is not None
    assert fetched["event_count"] == 1
    integrity = store.verify_integrity("owner", receipt_id)
    assert integrity is not None
    assert integrity.valid is True
    store.close()


def test_append_event_rejects_missing_foreign_and_unknown_channel(tmp_path: Path) -> None:
    """Absent or foreign receipts return None; unknown channels raise and roll back."""
    store = DeliveryReceiptStore(tmp_path / "delivery.db")
    receipt_id = _create(store)["receipt_id"]
    assert store.append_event("owner", "delivery-does-not-exist", _event(0)) is None
    assert store.append_event("attacker", receipt_id, _event(0)) is None

    bad_payload = _event(0).model_dump(mode="json")
    bad_payload["channel_id"] = "channel-absent-from-header"
    bad_event = DeliveryEvent.model_validate(bad_payload)
    with pytest.raises(
        UnknownDeliveryChannel,
        match="event channel does not resolve in receipt",
    ) as exc_info:
        store.append_event("owner", receipt_id, bad_event)
    assert isinstance(exc_info.value, ValueError)

    receipt = store.get_receipt("owner", receipt_id)
    assert receipt is not None
    assert receipt["event_count"] == 0

    race_path = tmp_path / "delivery_race.db"
    race_store = DeliveryReceiptStore(race_path)
    race_receipt_id = _create(race_store)["receipt_id"]
    with closing(sqlite3.connect(race_path)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER bump_receipt_head_on_event_insert "
            "AFTER INSERT ON delivery_events "
            "BEGIN "
            "UPDATE delivery_receipts "
            "SET event_count = event_count + 1 "
            "WHERE receipt_id = NEW.receipt_id; "
            "END"
        )
    with pytest.raises(RuntimeError, match="delivery receipt chain head changed concurrently"):
        race_store.append_event("owner", race_receipt_id, _event(0))
    rolled_back = race_store.get_receipt("owner", race_receipt_id)
    assert rolled_back is not None
    assert rolled_back["event_count"] == 0
    assert rolled_back["events"] == []
    race_integrity = race_store.verify_integrity("owner", race_receipt_id)
    assert race_integrity is not None and race_integrity.valid is True


def test_list_receipts_bounds_and_cursor_pagination(tmp_path: Path) -> None:
    """Limit out of 1..200 raises; before_created_at paginates newest-first per owner."""
    clock = _Clock()
    store = DeliveryReceiptStore(tmp_path / "delivery.db", clock=clock)
    with pytest.raises(ValueError, match="between 1 and 200"):
        store.list_receipts("owner", limit=0)
    with pytest.raises(ValueError, match="between 1 and 200"):
        store.list_receipts("owner", limit=201)

    value = _fixture()
    ids: list[str] = []
    for index in range(3):
        receipt = store.create_receipt(
            "owner",
            f"receipt-page-{index}",
            value["ir_id"],
            value["ir_digest"],
            value["expected_channel_ids"],
        )
        ids.append(receipt["receipt_id"])
        clock.now += timedelta(minutes=1)
    store.create_receipt(
        "other-owner",
        "receipt-other",
        value["ir_id"],
        value["ir_digest"],
        value["expected_channel_ids"],
    )

    first_page = store.list_receipts("owner", limit=2)
    assert [row["receipt_id"] for row in first_page] == [ids[2], ids[1]]
    second_page = store.list_receipts(
        "owner",
        before_created_at=first_page[-1]["created_at"],
        limit=2,
    )
    assert [row["receipt_id"] for row in second_page] == [ids[0]]
