# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Route Tests
"""Real authenticated order routes, operator checks, BOLA, and recovery."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.commerce_unavailable import PURCHASES_UNAVAILABLE
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.db.deps import get_db
from fluctara.db.models import (
    Base,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

API = "/api/v1/orders"
MERCHANT = "merchant-main"
NOW = datetime(2026, 8, 8, 20, 0, tzinfo=UTC)

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> None:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", MERCHANT)
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "route-commerce-secret-material-32-bytes")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "operator")
    with _Session() as db:
        sku = ProgrammeSku(
            sku_id="sku-focus-chf",
            programme_id="programme-focus",
            version="1.0.0",
            currency="CHF",
            unit_amount_minor=4900,
            tax_behaviour=TaxBehaviour.INCLUSIVE,
            created_at=NOW,
        )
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
                reason="route test",
                changed_at=NOW,
            )
        )
        artifact_sha256 = hashlib.sha256(b"route-asset").hexdigest()
        asset = ProgrammeAsset(
            asset_id="asset-focus-flac",
            programme_id=sku.programme_id,
            version=sku.version,
            role=AssetRole.SOURCE_MASTER,
            artifact_sha256=artifact_sha256,
            media_type="audio/flac",
            byte_length=1024,
            created_at=NOW,
        )
        db.add(
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id="asset-focus-flac",
                programme_id=sku.programme_id,
                version=sku.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=artifact_sha256,
                created_at=NOW,
            )
        )
        db.commit()


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _event(
    operator: TestClient,
    order_id: str,
    attempt_id: str,
    sequence: int,
    target: str,
) -> Any:
    return operator.post(
        f"{API}/{order_id}/payment-attempts/{attempt_id}/events",
        json={
            "event_id": f"provider-event-{order_id}-{sequence}",
            "provider_sequence": sequence,
            "target": target,
            "occurred_at": (NOW + timedelta(seconds=sequence)).isoformat(),
            "reason_code": f"provider.{target}",
        },
    )


def test_purchase_to_entitlement_grant_and_refund_real_routes() -> None:
    alice = _as("alice")
    operator = _as("operator")
    created = alice.post(
        API,
        json={"idempotency_key": "route.order.account.1", "sku_id": "sku-focus-chf"},
    )
    assert created.status_code == 201
    assert created.json()["claim_token"] is None
    order_id = created.json()["order"]["order_id"]
    cross_user_replay = _as("bob").post(
        API,
        json={"idempotency_key": "route.order.account.1", "sku_id": "sku-focus-chf"},
    )
    assert cross_user_replay.status_code == 409
    assert _as("bob").get(API).json() == []
    conflict = alice.post(
        API,
        json={
            "idempotency_key": "route.order.account.1",
            "sku_id": "sku-focus-chf",
            "gift": True,
        },
    )
    assert conflict.status_code == 409
    attempt = operator.post(
        f"{API}/{order_id}/payment-attempts",
        json={"idempotency_key": "route.attempt.account.1", "attempt_id": "attempt-route"},
    )
    assert attempt.status_code == 201
    assert _event(operator, order_id, "attempt-route", 1, "pending").status_code == 200
    captured = _event(operator, order_id, "attempt-route", 2, "captured")
    assert captured.status_code == 200
    assert captured.json()["order"]["state"] == "fulfilled"
    entitlement_id = captured.json()["entitlements"][0]["entitlement_id"]

    invalid_event = _event(operator, order_id, "attempt-route", 3, "failed")
    assert invalid_event.status_code == 422

    issued = alice.post(
        f"{API}/grants",
        json={
            "idempotency_key": "route.grant.account.1",
            "entitlement_id": entitlement_id,
            "asset_ids": ["asset-focus-flac"],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "max_uses": 1,
        },
    )
    assert issued.status_code == 201
    assert "download" not in issued.text.lower()
    secret = issued.json()["secret"]
    bad_asset = alice.post(
        f"{API}/grants",
        json={
            "idempotency_key": "route.grant.badasset.1",
            "entitlement_id": entitlement_id,
            "asset_ids": ["asset-missing"],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "max_uses": 1,
        },
    )
    assert bad_asset.status_code == 404
    redeemed = alice.post(
        f"{API}/grants/redeem",
        json={"idempotency_key": "route.grant.redeem.1", "secret": secret},
    )
    assert redeemed.status_code == 200
    assert redeemed.json()["asset_ids"] == ["asset-focus-flac"]
    assert "url" not in redeemed.text.lower()
    assert "bytes" not in redeemed.text.lower()

    attacker = _as("attacker")
    assert attacker.get(f"{API}/{order_id}").status_code == 404
    assert attacker.get(API).json() == []
    assert (
        attacker.post(
            f"{API}/grants/redeem",
            json={"idempotency_key": "route.grant.attack.1", "secret": secret},
        ).status_code
        == 404
    )
    refunded = _event(operator, order_id, "attempt-route", 3, "refunded")
    assert refunded.status_code == 200
    assert refunded.json()["entitlements"][0]["state"] == "refunded"
    assert alice.get(f"{API}/{order_id}").json() == refunded.json()

    revoke_terminal = operator.post(
        f"{API}/entitlements/{entitlement_id}/revoke",
        json={
            "idempotency_key": "route.entitlement.revoke.refunded.1",
            "reason_code": "operator.revoked",
        },
    )
    assert revoke_terminal.status_code == 422


def test_guest_and_gift_claim_routes_are_single_use() -> None:
    operator = _as("operator")
    invalid_guest_gift = operator.post(
        f"{API}/guest",
        json={
            "idempotency_key": "route.order.guest.gift.invalid.1",
            "sku_id": "sku-focus-chf",
            "gift": True,
        },
    )
    assert invalid_guest_gift.status_code == 422
    guest = operator.post(
        f"{API}/guest",
        json={"idempotency_key": "route.order.guest.1", "sku_id": "sku-focus-chf"},
    )
    assert guest.status_code == 201
    assert guest.json()["claim_token"]
    claimed = _as("guest-owner").post(
        f"{API}/claim",
        json={
            "idempotency_key": "route.claim.guest.1",
            "order_id": guest.json()["order"]["order_id"],
            "claim_token": guest.json()["claim_token"],
        },
    )
    assert claimed.status_code == 200
    assert claimed.json()["order"]["purchaser_user_id"] == "guest-owner"
    assert (
        _as("attacker")
        .post(
            f"{API}/claim",
            json={
                "idempotency_key": "route.claim.guest.attack.1",
                "order_id": guest.json()["order"]["order_id"],
                "claim_token": guest.json()["claim_token"],
            },
        )
        .status_code
        == 404
    )

    gift = _as("giver").post(
        API,
        json={
            "idempotency_key": "route.order.gift.1",
            "sku_id": "sku-focus-chf",
            "gift": True,
        },
    )
    assert gift.status_code == 201
    gift_id = gift.json()["order"]["order_id"]
    premature_claim = _as("recipient").post(
        f"{API}/claim",
        json={
            "idempotency_key": "route.claim.gift.premature.1",
            "order_id": gift_id,
            "claim_token": gift.json()["claim_token"],
        },
    )
    assert premature_claim.status_code == 422
    attempt = operator.post(
        f"{API}/{gift_id}/payment-attempts",
        json={"idempotency_key": "route.attempt.gift.1", "attempt_id": "attempt-gift"},
    )
    assert attempt.status_code == 201
    assert _event(operator, gift_id, "attempt-gift", 1, "pending").status_code == 200
    assert _event(operator, gift_id, "attempt-gift", 2, "captured").status_code == 200
    recipient = _as("recipient").post(
        f"{API}/claim",
        json={
            "idempotency_key": "route.claim.gift.1",
            "order_id": gift_id,
            "claim_token": gift.json()["claim_token"],
        },
    )
    assert recipient.status_code == 200
    assert recipient.json()["order"]["gift_state"] == "claimed"
    assert recipient.json()["entitlements"][0]["subject_user_id"] == "recipient"
    entitlement_id = recipient.json()["entitlements"][0]["entitlement_id"]
    revoke_payload = {
        "idempotency_key": "route.entitlement.revoke.gift.1",
        "reason_code": "operator.revoked",
    }
    revoked = operator.post(f"{API}/entitlements/{entitlement_id}/revoke", json=revoke_payload)
    assert revoked.status_code == 200
    assert revoked.json()["entitlements"][0]["state"] == "revoked"
    assert (
        operator.post(f"{API}/entitlements/{entitlement_id}/revoke", json=revoke_payload).json()
        == revoked.json()
    )


def test_configuration_auth_operator_and_error_mapping_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = {"idempotency_key": "route.order.config.1", "sku_id": "sku-focus-chf"}
    assert TestClient(_app).post(API, json=request).status_code == 401
    assert _as("ordinary").post(f"{API}/guest", json=request).status_code == 403
    monkeypatch.delenv("FLUCTARA_COMMERCE_OWNER_ID")
    no_merchant = _as("alice").post(API, json=request)
    assert (no_merchant.status_code, no_merchant.json()["detail"]) == (503, PURCHASES_UNAVAILABLE)
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", MERCHANT)
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "short")
    no_custody = _as("alice").post(API, json=request)
    assert (no_custody.status_code, no_custody.json()["detail"]) == (503, PURCHASES_UNAVAILABLE)
    assert "configured" not in no_merchant.text + no_custody.text
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "route-commerce-secret-material-32-bytes")
    assert (
        _as("operator")
        .post(
            f"{API}/order-missing/payment-attempts",
            json={"idempotency_key": "route.attempt.missing.1"},
        )
        .status_code
        == 404
    )
    invalid = _as("alice").post(
        API,
        json={"idempotency_key": "route.order.invalid.1", "sku_id": "sku-missing"},
    )
    assert invalid.status_code == 404
