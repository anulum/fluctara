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
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.delivery import DeliveryEvent
from fluctara.evidence.delivery import DeliveryReceiptStore, IdempotencyConflict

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
    with sqlite3.connect(path) as conn:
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
