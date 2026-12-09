# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secure Commerce Delivery Route Tests
"""Real HTTP entitlement, range/resume, replay, export, and corruption journeys."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.commerce_unavailable import DELIVERY_UNAVAILABLE
from fluctara.commerce.delivery import CommerceDelivery, DeliveryConflictError
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.commerce import OrderCreate, PaymentAttemptCreate, PaymentEventApply
from fluctara.contracts.commerce_delivery import DeliveryTicketCreate
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    CommerceDeliveryRecord,
    CommerceEntitlementRecord,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

MERCHANT = "merchant-main"
SKU = "sku-offline-chf"
ASSET = "asset-offline-flac"
CONTENT = b"Fluctara paid protocol bytes for resumable offline custody."
DIGEST = hashlib.sha256(CONTENT).hexdigest()
NOW = datetime(2026, 8, 9, 1, 0, tzinfo=UTC)
API = "/api/v1/order-delivery"

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
_app = create_app()


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    asset_root = tmp_path / "paid-assets"
    asset_path = asset_root / DIGEST[:2] / DIGEST
    asset_path.parent.mkdir(parents=True)
    asset_path.write_bytes(CONTENT)
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", MERCHANT)
    monkeypatch.setenv(
        "FLUCTARA_COMMERCE_TOKEN_SECRET", "delivery-secret-material-at-least-32-bytes"
    )
    monkeypatch.setenv("FLUCTARA_COMMERCE_ASSET_ROOT", str(asset_root))
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "operator")
    sku = ProgrammeSku(
        sku_id=SKU,
        programme_id="programme-offline",
        version="1.0.0",
        currency="CHF",
        unit_amount_minor=4900,
        tax_behaviour=TaxBehaviour.INCLUSIVE,
        created_at=NOW,
    )
    asset = ProgrammeAsset(
        asset_id=ASSET,
        programme_id=sku.programme_id,
        version=sku.version,
        role=AssetRole.SOURCE_MASTER,
        artifact_sha256=DIGEST,
        media_type="audio/flac",
        byte_length=len(CONTENT),
        created_at=NOW,
    )
    with _Session() as db:
        db.add(
            ProgrammeSkuRecord(
                owner_id=MERCHANT,
                sku_id=sku.sku_id,
                programme_id=sku.programme_id,
                version=sku.version,
                sku_json=sku.model_dump_json(),
                created_at=NOW,
            )
        )
        db.add(
            ProgrammeVersionStateRecord(
                owner_id=MERCHANT,
                programme_id=sku.programme_id,
                version=sku.version,
                state_revision=1,
                lifecycle="active",
                reason="delivery route test",
                changed_at=NOW,
            )
        )
        db.add(
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id=asset.asset_id,
                programme_id=asset.programme_id,
                version=asset.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=asset.artifact_sha256,
                created_at=NOW,
            )
        )
        db.commit()


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _entitlement() -> tuple[TestClient, str]:
    alice = _as("alice")
    order = alice.post("/api/v1/orders", json={"idempotency_key": "delivery.order", "sku_id": SKU})
    assert order.status_code == 201
    order_id = cast(str, order.json()["order"]["order_id"])
    operator = _as("operator")
    attempt = operator.post(
        f"/api/v1/orders/{order_id}/payment-attempts",
        json={"idempotency_key": "delivery.attempt", "attempt_id": "attempt-delivery"},
    )
    assert attempt.status_code == 201
    for sequence, target in ((1, "pending"), (2, "captured")):
        event = operator.post(
            f"/api/v1/orders/{order_id}/payment-attempts/attempt-delivery/events",
            json={
                "event_id": f"delivery-event-{sequence}",
                "provider_sequence": sequence,
                "target": target,
                "occurred_at": (NOW + timedelta(seconds=sequence)).isoformat(),
                "reason_code": f"test.{target}",
            },
        )
        assert event.status_code == 200
    view = alice.get(f"/api/v1/orders/{order_id}")
    assert view.status_code == 200
    return alice, cast(str, view.json()["entitlements"][0]["entitlement_id"])


def _ticket(
    client: TestClient, entitlement_id: str, key: str = "delivery.ticket"
) -> dict[str, Any]:
    response = client.post(
        f"{API}/tickets",
        json={"idempotency_key": key, "entitlement_id": entitlement_id, "asset_id": ASSET},
    )
    assert response.status_code == 201
    return cast(dict[str, Any], response.json())


def test_entitled_asset_range_resume_replay_and_redownload() -> None:
    alice, entitlement_id = _entitlement()
    assets = alice.get(f"{API}/entitlements/{entitlement_id}/assets")
    assert assets.status_code == 200
    assert assets.json()[0]["artifact_sha256"] == DIGEST
    issued = _ticket(alice, entitlement_id)
    path = cast(str, issued["download_path"])
    token = cast(str, issued["token"])
    headers = {"X-Fluctara-Delivery-Token": token, "Range": "bytes=0-9"}
    first = alice.get(path, headers=headers)
    assert first.status_code == 206
    assert first.content == CONTENT[:10]
    assert first.headers["content-range"] == f"bytes 0-9/{len(CONTENT)}"
    assert first.headers["accept-ranges"] == "bytes"
    assert first.headers["etag"] == f'"{DIGEST}"'
    assert alice.get(path, headers=headers).status_code == 409
    second = alice.get(
        path,
        headers={
            "X-Fluctara-Delivery-Token": token,
            "Range": f"bytes=10-{len(CONTENT) - 1}",
        },
    )
    assert second.status_code == 206
    assert first.content + second.content == CONTENT
    assert alice.get(path, headers={"X-Fluctara-Delivery-Token": token}).status_code == 410

    replacement = _ticket(alice, entitlement_id, "delivery.ticket.recovery")
    recovered = alice.get(
        replacement["download_path"],
        headers={"X-Fluctara-Delivery-Token": replacement["token"]},
    )
    assert recovered.status_code == 200
    assert hashlib.sha256(recovered.content).hexdigest() == DIGEST


def test_browser_delivery_cors_allows_range_token_and_exposes_verification_headers() -> None:
    alice, entitlement_id = _entitlement()
    issued = _ticket(alice, entitlement_id)
    origin = "https://app.fluctara.com"
    preflight = alice.options(
        issued["download_path"],
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "range,x-fluctara-delivery-token",
        },
    )
    assert preflight.status_code == 200
    allowed = preflight.headers["access-control-allow-headers"].lower()
    assert "range" in allowed
    assert "x-fluctara-delivery-token" in allowed

    response = alice.get(
        issued["download_path"],
        headers={
            "Origin": origin,
            "X-Fluctara-Delivery-Token": issued["token"],
            "Range": "bytes=0-9",
        },
    )
    assert response.status_code == 206
    assert response.headers["access-control-allow-origin"] == origin
    exposed = response.headers["access-control-expose-headers"].lower()
    assert "content-range" in exposed
    assert "content-digest" in exposed
    assert "etag" in exposed


def test_ticket_is_account_bound_and_idempotent() -> None:
    alice, entitlement_id = _entitlement()
    first = _ticket(alice, entitlement_id)
    assert _ticket(alice, entitlement_id) == first
    foreign = _as("bob").get(
        first["download_path"],
        headers={"X-Fluctara-Delivery-Token": first["token"]},
    )
    assert foreign.status_code == 404
    assert _as("bob").get(f"{API}/entitlements/{entitlement_id}/assets").status_code == 404


def test_invalid_expired_and_corrupt_delivery_fail_closed(tmp_path: Path) -> None:
    del tmp_path
    alice, entitlement_id = _entitlement()
    issued = _ticket(alice, entitlement_id)
    assert (
        alice.get(
            issued["download_path"],
            headers={"X-Fluctara-Delivery-Token": issued["token"], "Range": "bytes=999-"},
        ).status_code
        == 416
    )
    with _Session() as db:
        row = db.query(CommerceDeliveryRecord).one()
        ticket = json.loads(row.snapshot_json)
        ticket["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        row.snapshot_json = json.dumps(ticket)
        db.commit()
    assert (
        alice.get(
            issued["download_path"], headers={"X-Fluctara-Delivery-Token": issued["token"]}
        ).status_code
        == 410
    )


def test_corrupt_asset_fails_before_ticket_consumes_a_grant(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    alice, entitlement_id = _entitlement()
    corrupt_root = tmp_path / "corrupt"
    corrupt_path = corrupt_root / DIGEST[:2] / DIGEST
    corrupt_path.parent.mkdir(parents=True)
    corrupt_path.write_bytes(b"x" * len(CONTENT))
    monkeypatch.setenv("FLUCTARA_COMMERCE_ASSET_ROOT", str(corrupt_root))
    response = alice.post(
        f"{API}/tickets",
        json={
            "idempotency_key": "delivery.corrupt",
            "entitlement_id": entitlement_id,
            "asset_id": ASSET,
        },
    )
    assert response.status_code == 503
    # The caller gets the fixed sentence; the integrity diagnostic is for operators only.
    assert response.json()["detail"] == DELIVERY_UNAVAILABLE
    assert "digest" not in response.text


def test_purchase_export_survives_provider_absence_and_is_digest_bound() -> None:
    alice, _ = _entitlement()
    response = alice.get(f"{API}/export")
    assert response.status_code == 200
    body = response.json()
    assert body["export"]["schema_name"] == "fluctara.purchase-export.v1"
    assert body["export"]["subject_user_id"] == "alice"
    assert body["export"]["assets"][0]["artifact_sha256"] == DIGEST
    canonical = json.dumps(
        body["export"], sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    assert hashlib.sha256(canonical).hexdigest() == body["export_sha256"]


def test_wrong_token_request_limit_and_idempotency_conflict_fail_closed() -> None:
    alice, entitlement_id = _entitlement()
    issued = _ticket(alice, entitlement_id)
    assert (
        alice.get(
            issued["download_path"],
            headers={"X-Fluctara-Delivery-Token": "wrong-token-material-long-enough"},
        ).status_code
        == 404
    )
    with _Session() as db:
        row = db.query(CommerceDeliveryRecord).one()
        ticket = json.loads(row.snapshot_json)
        ticket["request_count"] = 64
        row.request_count = 64
        row.snapshot_json = json.dumps(ticket)
        db.commit()
    exhausted = alice.get(
        issued["download_path"],
        headers={"X-Fluctara-Delivery-Token": issued["token"]},
    )
    assert exhausted.status_code == 410
    assert "limit" in exhausted.json()["detail"]

    replacement = _ticket(alice, entitlement_id, "delivery.identity-conflict")
    with _Session() as db:
        row = (
            db.query(CommerceDeliveryRecord)
            .filter_by(delivery_id=replacement["ticket"]["delivery_id"])
            .one()
        )
        row.subject_user_id = "mallory"
        db.commit()
    conflict = alice.post(
        f"{API}/tickets",
        json={
            "idempotency_key": "delivery.identity-conflict",
            "entitlement_id": entitlement_id,
            "asset_id": ASSET,
        },
    )
    assert conflict.status_code == 409


def test_missing_asset_root_asset_and_terminal_entitlement_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    alice, entitlement_id = _entitlement()
    missing_asset = alice.post(
        f"{API}/tickets",
        json={
            "idempotency_key": "delivery.missing-asset",
            "entitlement_id": entitlement_id,
            "asset_id": "missing-asset",
        },
    )
    assert missing_asset.status_code == 404

    empty_root = tmp_path / "empty-root"
    empty_root.mkdir()
    monkeypatch.setenv("FLUCTARA_COMMERCE_ASSET_ROOT", str(empty_root))
    unavailable = alice.post(
        f"{API}/tickets",
        json={
            "idempotency_key": "delivery.missing-root-file",
            "entitlement_id": entitlement_id,
            "asset_id": ASSET,
        },
    )
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"] == DELIVERY_UNAVAILABLE

    with _Session() as db:
        row = db.query(CommerceEntitlementRecord).one()
        entitlement = json.loads(row.snapshot_json)
        entitlement["state"] = "refunded"
        row.snapshot_json = json.dumps(entitlement)
        db.commit()
    terminal = alice.get(f"{API}/entitlements/{entitlement_id}/assets")
    assert terminal.status_code == 410


def test_gift_order_export_omits_recipient_claimed_assets() -> None:
    """A gift giver's purchase export lists the order without the recipient's asset passports."""
    alice = _as("alice")
    order = alice.post(
        "/api/v1/orders",
        json={"idempotency_key": "gift.delivery.order", "sku_id": SKU, "gift": True},
    )
    assert order.status_code == 201
    order_id = cast(str, order.json()["order"]["order_id"])
    claim_token = cast(str, order.json()["claim_token"])
    operator = _as("operator")
    attempt = operator.post(
        f"/api/v1/orders/{order_id}/payment-attempts",
        json={"idempotency_key": "gift.delivery.attempt", "attempt_id": "attempt-gift-delivery"},
    )
    assert attempt.status_code == 201
    for sequence, target in ((1, "pending"), (2, "captured")):
        event_resp = operator.post(
            f"/api/v1/orders/{order_id}/payment-attempts/attempt-gift-delivery/events",
            json={
                "event_id": f"gift-delivery-event-{sequence}",
                "provider_sequence": sequence,
                "target": target,
                "occurred_at": (NOW + timedelta(seconds=sequence)).isoformat(),
                "reason_code": f"test.{target}",
            },
        )
        assert event_resp.status_code == 200

    bob = _as("bob")
    claimed = bob.post(
        "/api/v1/orders/claim",
        json={
            "idempotency_key": "gift.delivery.claim",
            "order_id": order_id,
            "claim_token": claim_token,
        },
    )
    assert claimed.status_code == 200

    giver_export = alice.get(f"{API}/export")
    assert giver_export.status_code == 200
    assert len(giver_export.json()["export"]["orders"]) == 1
    assert giver_export.json()["export"]["assets"] == []

    recipient_export = bob.get(f"{API}/export")
    assert recipient_export.status_code == 200
    assert recipient_export.json()["export"]["assets"][0]["artifact_sha256"] == DIGEST


def test_cross_worker_delivery_races_and_inactive_completion_guard(tmp_path: Path) -> None:
    """Duplicate ticket insert, download revision race, and post-completion range exit cleanly."""
    from fluctara.contracts.commerce import PaymentState

    asset_root = tmp_path / "race-assets"
    asset_path = asset_root / DIGEST[:2] / DIGEST
    asset_path.parent.mkdir(parents=True)
    asset_path.write_bytes(CONTENT)
    token_key = b"delivery-race-key-material-at-least-32-bytes"

    db_url = sqlite_url_for_path(tmp_path / "delivery_races.db")
    engine_a = create_engine(db_url, connect_args={"check_same_thread": False})
    engine_b = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(engine_a)
        session_a_maker = sessionmaker(bind=engine_a, autoflush=False, expire_on_commit=False)
        session_b_maker = sessionmaker(bind=engine_b, autoflush=False, expire_on_commit=False)

        sku = ProgrammeSku(
            sku_id=SKU,
            programme_id="programme-offline",
            version="1.0.0",
            currency="CHF",
            unit_amount_minor=4900,
            tax_behaviour=TaxBehaviour.INCLUSIVE,
            created_at=NOW,
        )
        asset = ProgrammeAsset(
            asset_id=ASSET,
            programme_id=sku.programme_id,
            version=sku.version,
            role=AssetRole.SOURCE_MASTER,
            artifact_sha256=DIGEST,
            media_type="audio/flac",
            byte_length=len(CONTENT),
            created_at=NOW,
        )
        with session_a_maker() as seed_db:
            seed_db.add(
                ProgrammeSkuRecord(
                    owner_id=MERCHANT,
                    sku_id=sku.sku_id,
                    programme_id=sku.programme_id,
                    version=sku.version,
                    sku_json=sku.model_dump_json(),
                    created_at=NOW,
                )
            )
            seed_db.add(
                ProgrammeVersionStateRecord(
                    owner_id=MERCHANT,
                    programme_id=sku.programme_id,
                    version=sku.version,
                    state_revision=1,
                    lifecycle="active",
                    reason="delivery race test",
                    changed_at=NOW,
                )
            )
            seed_db.add(
                ProgrammeAssetRecord(
                    owner_id=MERCHANT,
                    asset_id=asset.asset_id,
                    programme_id=asset.programme_id,
                    version=asset.version,
                    asset_json=asset.model_dump_json(),
                    artifact_sha256=asset.artifact_sha256,
                    created_at=NOW,
                )
            )
            seed_db.commit()

            seed_store = CommerceStore(seed_db, token_key=token_key, now=lambda: NOW)
            created = seed_store.create_order(
                MERCHANT,
                "alice",
                OrderCreate(idempotency_key="race.order", sku_id=SKU),
            )
            view = seed_store.create_payment_attempt(
                MERCHANT,
                "operator",
                created.order.order_id,
                PaymentAttemptCreate(idempotency_key="race.attempt", attempt_id="attempt-race"),
            )
            for seq, state in ((1, PaymentState.PENDING), (2, PaymentState.CAPTURED)):
                view = seed_store.apply_payment_event(
                    MERCHANT,
                    "operator",
                    created.order.order_id,
                    "attempt-race",
                    PaymentEventApply(
                        event_id=f"race-evt-{seq}",
                        provider_sequence=seq,
                        target=state,
                        occurred_at=NOW + timedelta(seconds=seq),
                        reason_code=f"test.{state.value}",
                    ),
                )
            entitlement_id = view.entitlements[0].entitlement_id

        def _delivery(db: Any) -> CommerceDelivery:
            return CommerceDelivery(
                db,
                store=CommerceStore(db, token_key=token_key, now=lambda: NOW),
                token_key=token_key,
                asset_root=asset_root,
                now=lambda: NOW,
            )

        # 1. Cross-worker duplicate delivery insert race -> IntegrityError -> DeliveryConflictError.
        ticket_req = DeliveryTicketCreate(
            idempotency_key="race.ticket.insert",
            entitlement_id=entitlement_id,
            asset_id=ASSET,
        )
        insert_fired: list[bool] = []
        insert_prefix = f"INSERT INTO {CommerceDeliveryRecord.__tablename__.upper()}"

        def _race_insert(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not insert_fired and statement.lstrip().upper().startswith(insert_prefix):
                insert_fired.append(True)
                with session_b_maker() as worker_b:
                    _delivery(worker_b).issue_ticket(MERCHANT, "alice", ticket_req)

        event.listen(engine_a, "before_cursor_execute", _race_insert)
        try:
            with (
                session_a_maker() as worker_a,
                pytest.raises(DeliveryConflictError, match="already exists"),
            ):
                _delivery(worker_a).issue_ticket(MERCHANT, "alice", ticket_req)
        finally:
            event.remove(engine_a, "before_cursor_execute", _race_insert)
        assert insert_fired == [True]

        with session_b_maker() as reader_b:
            issued = _delivery(reader_b).issue_ticket(MERCHANT, "alice", ticket_req)

        # 2. Cross-worker optimistic revision race inside open_download.
        update_fired: list[bool] = []
        update_prefix = f"UPDATE {CommerceDeliveryRecord.__tablename__.upper()}"

        def _race_update(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not update_fired and statement.lstrip().upper().startswith(update_prefix):
                update_fired.append(True)
                with session_b_maker() as worker_b:
                    _delivery(worker_b).open_download(
                        MERCHANT, "alice", issued.ticket.delivery_id, issued.token, "bytes=0-4"
                    )

        event.listen(engine_a, "before_cursor_execute", _race_update)
        try:
            with (
                session_a_maker() as worker_a,
                pytest.raises(DeliveryConflictError, match="raced another request"),
            ):
                _delivery(worker_a).open_download(
                    MERCHANT, "alice", issued.ticket.delivery_id, issued.token, "bytes=0-9"
                )
        finally:
            event.remove(engine_a, "before_cursor_execute", _race_update)
        assert update_fired == [True]

        # 3. _complete_range sees ticket already COMPLETED after a concurrent full download.
        with session_a_maker() as worker_a, session_b_maker() as worker_b:
            svc_a = _delivery(worker_a)
            svc_b = _delivery(worker_b)
            partial = svc_a.open_download(
                MERCHANT, "alice", issued.ticket.delivery_id, issued.token, "bytes=0-9"
            )
            stream = svc_a.iter_bytes(partial)
            assert next(stream) == CONTENT[:10]

            full = svc_b.open_download(
                MERCHANT, "alice", issued.ticket.delivery_id, issued.token, None
            )
            assert b"".join(svc_b.iter_bytes(full)) == CONTENT
            assert list(stream) == []
    finally:
        engine_a.dispose()
        engine_b.dispose()
