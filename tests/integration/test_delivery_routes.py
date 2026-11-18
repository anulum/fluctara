# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivery Receipt Route Tests
"""Authenticated HTTP proof for owner-scoped delivery evidence."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.delivery import reset_delivery_store
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/delivery_receipt_v1_examples.json"


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


@pytest.fixture
def delivery_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Create an app with a file-backed isolated delivery authority."""
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(tmp_path / "delivery.db"))
    reset_delivery_store()
    try:
        yield create_app()
    finally:
        reset_delivery_store()


def _client(app: Any, owner: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, _AUTH_SECRET)}"
    return client


def _header() -> dict[str, Any]:
    value = _fixture()
    return {
        "idempotency_key": "http-receipt-1",
        "ir_id": value["ir_id"],
        "ir_digest": value["ir_digest"],
        "expected_channel_ids": value["expected_channel_ids"],
    }


def test_delivery_routes_reconcile_and_verify_integrity(delivery_app: Any) -> None:
    """Authenticated create, append, list, read and verify form one flow."""
    client = _client(delivery_app, "owner")
    created = client.post("/api/v1/delivery/receipts", json=_header())
    assert created.status_code == 201
    receipt_id = created.json()["receipt_id"]
    for event in _fixture()["events"]:
        response = client.post(
            f"/api/v1/delivery/receipts/{receipt_id}/events",
            json=event,
        )
        assert response.status_code == 200
    receipt = client.get(f"/api/v1/delivery/receipts/{receipt_id}").json()
    assert receipt["event_count"] == 10
    assert receipt["reconciliation"]["status"] == "partial"
    assert client.get("/api/v1/delivery/receipts").json()[0]["receipt_id"] == receipt_id
    integrity = client.get(f"/api/v1/delivery/receipts/{receipt_id}/integrity").json()
    assert integrity["valid"] is True
    assert integrity["verified_events"] == 10


def test_delivery_routes_enforce_auth_owner_scope_and_idempotency(
    delivery_app: Any,
) -> None:
    """Anonymous and foreign callers gain no receipt-ID oracle."""
    owner = _client(delivery_app, "owner")
    attacker = _client(delivery_app, "attacker")
    receipt_id = owner.post("/api/v1/delivery/receipts", json=_header()).json()["receipt_id"]
    assert (
        TestClient(delivery_app).get(f"/api/v1/delivery/receipts/{receipt_id}").status_code == 401
    )
    assert attacker.get(f"/api/v1/delivery/receipts/{receipt_id}").status_code == 404
    assert attacker.get(f"/api/v1/delivery/receipts/{receipt_id}/integrity").status_code == 404
    replay = owner.post("/api/v1/delivery/receipts", json=_header())
    assert replay.status_code == 201
    assert replay.json()["receipt_id"] == receipt_id
    changed = {**_header(), "ir_id": "different-ir"}
    conflict = owner.post("/api/v1/delivery/receipts", json=changed)
    assert (conflict.status_code, conflict.json()) == (
        409,
        {"detail": "receipt idempotency key is bound to different content"},
    )


def test_delivery_event_identity_conflict_reads_exactly(delivery_app: Any) -> None:
    """Reusing an event identity for different content is refused with the sentence."""
    client = _client(delivery_app, "owner")
    receipt_id = client.post("/api/v1/delivery/receipts", json=_header()).json()["receipt_id"]
    event = _fixture()["events"][0]
    first = client.post(f"/api/v1/delivery/receipts/{receipt_id}/events", json=event)
    assert first.status_code < 300, first.text
    changed = {
        **event,
        "observed_at": {**event["observed_at"], "ticks": event["observed_at"]["ticks"] + 1},
    }
    conflict = client.post(f"/api/v1/delivery/receipts/{receipt_id}/events", json=changed)
    assert (conflict.status_code, conflict.json()) == (
        409,
        {"detail": "event identity is bound to different content"},
    )


def test_delivery_route_rejects_waveform_side_channel(delivery_app: Any) -> None:
    """HTTP validation rejects waveform-like metadata before persistence."""
    client = _client(delivery_app, "owner")
    receipt_id = client.post("/api/v1/delivery/receipts", json=_header()).json()["receipt_id"]
    event = _fixture()["events"][0]
    event["metadata"]["waveform_samples"] = 100
    response = client.post(
        f"/api/v1/delivery/receipts/{receipt_id}/events",
        json=event,
    )
    assert response.status_code == 422
