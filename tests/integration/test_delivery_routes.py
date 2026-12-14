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
import sqlite3
from collections.abc import Iterator
from contextlib import closing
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


def test_delivery_routes_reject_invalid_channels_and_absent_or_foreign_append(
    delivery_app: Any,
) -> None:
    """Invalid or duplicate header channels and unknown event channels return 422, not 500."""
    owner = _client(delivery_app, "owner")
    attacker = _client(delivery_app, "attacker")

    dup_header = {**_header(), "idempotency_key": "dup-ch", "expected_channel_ids": ["a", "a"]}
    assert owner.post("/api/v1/delivery/receipts", json=dup_header).status_code == 422

    empty_header = {**_header(), "idempotency_key": "empty-ch", "expected_channel_ids": [""]}
    assert owner.post("/api/v1/delivery/receipts", json=empty_header).status_code == 422

    receipt_id = owner.post("/api/v1/delivery/receipts", json=_header()).json()["receipt_id"]
    unknown_channel_event = {**_fixture()["events"][0], "channel_id": "unknown-channel"}
    unknown_resp = owner.post(
        f"/api/v1/delivery/receipts/{receipt_id}/events",
        json=unknown_channel_event,
    )
    assert (unknown_resp.status_code, unknown_resp.json()) == (
        422,
        {"detail": "event channel does not resolve in receipt"},
    )

    valid_event = _fixture()["events"][0]
    foreign_resp = attacker.post(
        f"/api/v1/delivery/receipts/{receipt_id}/events",
        json=valid_event,
    )
    assert foreign_resp.status_code == 404
    absent_resp = owner.post(
        "/api/v1/delivery/receipts/delivery-absent/events",
        json=valid_event,
    )
    assert absent_resp.status_code == 404


def test_delivery_routes_cursor_pagination_and_store_path_rotation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """List pagination walks before_created_at and rotating DB path closes the prior store."""
    first_db = tmp_path / "delivery-one.db"
    second_db = tmp_path / "delivery-two.db"
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(first_db))
    reset_delivery_store()
    try:
        app = create_app()
        client = _client(app, "owner")
        r1 = client.post(
            "/api/v1/delivery/receipts",
            json={**_header(), "idempotency_key": "page-1"},
        ).json()
        r2 = client.post(
            "/api/v1/delivery/receipts",
            json={**_header(), "idempotency_key": "page-2"},
        ).json()

        first_page = client.get("/api/v1/delivery/receipts", params={"limit": 1}).json()
        assert [row["receipt_id"] for row in first_page] == [r2["receipt_id"]]
        second_page = client.get(
            "/api/v1/delivery/receipts",
            params={"before_created_at": first_page[0]["created_at"], "limit": 1},
        ).json()
        assert [row["receipt_id"] for row in second_page] == [r1["receipt_id"]]

        monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(second_db))
        rotated_list = client.get("/api/v1/delivery/receipts")
        assert rotated_list.status_code == 200
        assert rotated_list.json() == []
    finally:
        reset_delivery_store()


def test_delivery_append_does_not_mask_corrupt_header_json_as_422(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Internal ValueError/JSONDecodeError from corrupt storage surfaces as 500, not 422."""
    db_path = tmp_path / "corrupt-delivery.db"
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(db_path))
    reset_delivery_store()
    try:
        app = create_app()
        client = TestClient(app, raise_server_exceptions=False)
        client.headers["Authorization"] = f"Bearer {create_token('owner', _AUTH_SECRET)}"
        receipt_id = client.post("/api/v1/delivery/receipts", json=_header()).json()["receipt_id"]

        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute(
                "UPDATE delivery_receipts SET expected_channel_ids_json=? WHERE receipt_id=?",
                ("{not-json", receipt_id),
            )

        response = client.post(
            f"/api/v1/delivery/receipts/{receipt_id}/events",
            json=_fixture()["events"][0],
        )
        assert response.status_code == 500
    finally:
        reset_delivery_store()
