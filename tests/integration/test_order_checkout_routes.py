# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Checkout Route Tests
"""Real HTTP checkout, signature, replay, BOLA, and fulfilment journeys."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from httpx2 import Response as ClientResponse
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from standardwebhooks import Webhook

from fluctara.api.v1.commerce_unavailable import CHECKOUT_UNAVAILABLE
from fluctara.api.v1.order_checkout import payment_provider
from fluctara.commerce.provider import CheckoutEnvironment, PolarProvider, PolarSandboxProvider
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.db.deps import get_db
from fluctara.db.models import (
    Base,
    CommerceCheckoutRecord,
    CommerceProviderEventRecord,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

MERCHANT = "merchant-main"
SKU = "sku-focus-chf"
PRODUCT = "polar-product-focus"
NOW = datetime(2026, 8, 9, 0, 0, tzinfo=UTC)
SECRET = "whsec_" + base64.b64encode(b"checkout-route-secret-material!!").decode()
API = "/api/v1/order-checkout"

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


def _transport(request: httpx.Request) -> httpx.Response:
    if request.method == "POST" and request.url.path == "/v1/checkouts/":
        body = json.loads(request.content)
        assert isinstance(body["products"], list) and len(body["products"]) == 1
        assert body["currency"] == "chf"
        assert body["allow_trial"] is False
        assert body["allow_discount_codes"] is False
        assert request.headers["authorization"] == "Bearer sandbox-token"
        return httpx.Response(
            201,
            json={
                "id": "polar-checkout-1",
                "amount": 4900,
                "discount_amount": 0,
                "url": "https://sandbox.polar.sh/checkout/polar_c_checkout_1",
                "status": "open",
                "currency": "chf",
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                "product_id": PRODUCT,
            },
        )
    if request.method == "GET" and request.url.path.startswith("/v1/orders/"):
        return httpx.Response(503, json={"detail": "reconciliation unavailable"})
    return httpx.Response(404)


_provider_instance = PolarSandboxProvider(
    access_token="sandbox-token",
    webhook_secret=SECRET,
    success_url="https://fluctara.com/purchase/confirmation?checkout_id={CHECKOUT_ID}",
    return_url="https://fluctara.com/programmes",
    client=httpx.Client(transport=httpx.MockTransport(_transport)),
)
_app = create_app()
_app.dependency_overrides[get_db] = _override_db
_app.dependency_overrides[payment_provider] = lambda: _provider_instance


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> None:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", MERCHANT)
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "route-commerce-secret-material-32-bytes")
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", json.dumps({SKU: PRODUCT}))
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "operator")
    with _Session() as db:
        sku = ProgrammeSku(
            sku_id=SKU,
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
                sku_id=SKU,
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
                reason="checkout route test",
                changed_at=NOW,
            )
        )
        digest = hashlib.sha256(b"route-checkout-asset").hexdigest()
        asset = ProgrammeAsset(
            asset_id="asset-focus-flac",
            programme_id=sku.programme_id,
            version=sku.version,
            role=AssetRole.SOURCE_MASTER,
            artifact_sha256=digest,
            media_type="audio/flac",
            byte_length=1024,
            created_at=NOW,
        )
        db.add(
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id=asset.asset_id,
                programme_id=asset.programme_id,
                version=asset.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=digest,
                created_at=NOW,
            )
        )
        db.commit()


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _start(client: TestClient, *, environment: str = "sandbox") -> tuple[str, str]:
    order = client.post(
        "/api/v1/orders",
        json={"idempotency_key": "checkout.order.1", "sku_id": SKU},
    )
    assert order.status_code == 201
    order_id = cast(str, order.json()["order"]["order_id"])
    checkout = client.post(
        f"{API}/{order_id}",
        json={"idempotency_key": "checkout.start.1"},
    )
    assert checkout.status_code == 201
    assert checkout.json()["environment"] == environment
    assert checkout.json()["state"] == "open"
    return order_id, cast(str, checkout.json()["checkout_id"])


def _event(
    *,
    event_id: str,
    event_type: str,
    order_id: str,
    paid: bool,
    total: int = 4900,
    refunded: int = 0,
    occurred_at: datetime | None = None,
) -> dict[str, object]:
    return {
        "id": event_id,
        "type": event_type,
        "timestamp": (occurred_at or datetime.now(UTC)).isoformat(),
        "data": {
            "id": "polar-order-1",
            "paid": paid,
            "currency": "chf",
            "subtotal_amount": 4900,
            "tax_amount": 350,
            "total_amount": total,
            "refunded_amount": refunded,
            "invoice_number": "INV-TEST-1",
            "is_invoice_generated": True,
            "checkout_id": "polar-checkout-1",
            "product_id": PRODUCT,
            "metadata": {
                "fluctara_order_id": order_id,
                "fluctara_attempt_id": _attempt_id(),
            },
        },
    }


def _attempt_id() -> str:
    with _Session() as db:
        from fluctara.db.models import CommerceCheckoutRecord

        return db.query(CommerceCheckoutRecord).one().attempt_id


def _signed_post(client: TestClient, event: Mapping[str, object]) -> ClientResponse:
    body = json.dumps(event, sort_keys=True).encode()
    timestamp = datetime.now(UTC)
    message_id = f"msg-{event['id']}"
    signature = Webhook(SECRET).sign(message_id, timestamp, body.decode())
    return client.post(
        f"{API}/webhooks/polar",
        content=body,
        headers={
            "webhook-id": message_id,
            "webhook-timestamp": str(int(timestamp.timestamp())),
            "webhook-signature": signature,
            "content-type": "application/json",
        },
    )


def test_signed_paid_event_is_the_only_entitlement_authority() -> None:
    alice = _as("alice")
    order_id, checkout_id = _start(alice)

    status = alice.get(f"{API}/{checkout_id}")
    assert status.status_code == 200
    assert status.json()["state"] == "open"
    assert alice.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []
    confirmation = alice.get("/purchase/confirmation", params={"checkout_id": checkout_id})
    assert confirmation.status_code == 404

    forged = alice.post(
        f"{API}/webhooks/polar",
        content=json.dumps(
            _event(
                event_id="evt-forged",
                event_type="order.paid",
                order_id=order_id,
                paid=True,
            )
        ),
        headers={"webhook-signature": "v1,forged"},
    )
    assert forged.status_code == 400
    assert alice.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []

    paid_event = _event(event_id="evt-paid", event_type="order.paid", order_id=order_id, paid=True)
    paid = _signed_post(alice, paid_event)
    assert paid.status_code == 200
    assert paid.json() == {"event_id": "evt-paid", "state": "processed", "duplicate": False}
    view = alice.get(f"/api/v1/orders/{order_id}").json()
    assert view["order"]["state"] == "fulfilled"
    assert len(view["entitlements"]) == 1
    assert alice.get(f"{API}/{checkout_id}").json()["state"] == "succeeded"

    duplicate = _signed_post(alice, paid_event)
    assert duplicate.json() == {"event_id": "evt-paid", "state": "processed", "duplicate": True}
    assert len(alice.get(f"/api/v1/orders/{order_id}").json()["entitlements"]) == 1


def test_checkout_and_operations_are_owner_scoped() -> None:
    alice = _as("alice")
    order_id, checkout_id = _start(alice)
    assert _as("bob").get(f"{API}/{checkout_id}").status_code == 404
    assert (
        _as("bob")
        .post(f"{API}/{order_id}", json={"idempotency_key": "checkout.attack.1"})
        .status_code
        == 404
    )
    assert alice.get(f"{API}/operations/events").status_code == 403
    assert _as("operator").get(f"{API}/operations/events").status_code == 200

    replay = alice.post(f"{API}/{order_id}", json={"idempotency_key": "checkout.start.1"})
    assert replay.status_code == 201
    assert replay.json()["checkout_id"] == checkout_id


@contextmanager
def _database_refuses() -> Iterator[None]:
    """Take the entitlement table away, so that the database refuses what a payment writes."""
    with _engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE commerce_entitlements RENAME TO set_aside")
    try:
        yield
    finally:
        with _engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE set_aside RENAME TO commerce_entitlements")


@contextmanager
def _damaged_entry(event_id: str) -> Iterator[None]:
    """Damage the stored event of a journal entry, so that nothing can read it."""
    with _Session() as db:
        row = db.query(CommerceProviderEventRecord).filter_by(event_id=event_id).one()
        stored, row.event_json = row.event_json, "{}"
        db.commit()
    try:
        yield
    finally:
        with _Session() as db:
            row = db.query(CommerceProviderEventRecord).filter_by(event_id=event_id).one()
            row.event_json = stored
            db.commit()


def _interrupted_payment(client: TestClient) -> tuple[str, dict[str, object]]:
    """Deliver a paid event that stops between its journal entry and its processing."""
    order_id, _ = _start(client)
    event = _event(event_id="evt-cut", event_type="order.paid", order_id=order_id, paid=True)
    with _database_refuses(), pytest.raises(OperationalError):
        _signed_post(client, event)
    with _Session() as db:
        assert db.query(CommerceProviderEventRecord).one().state == "received"
    assert client.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []
    return order_id, event


def test_an_interrupted_payment_is_finished_when_the_provider_sends_it_again() -> None:
    alice = _as("alice")
    order_id, event = _interrupted_payment(alice)

    again = _signed_post(alice, event)

    assert again.json() == {"event_id": "evt-cut", "state": "processed", "duplicate": True}
    view = alice.get(f"/api/v1/orders/{order_id}").json()
    assert view["order"]["state"] == "fulfilled"
    assert len(view["entitlements"]) == 1


def test_an_operator_finishes_an_interrupted_payment_after_five_minutes() -> None:
    alice = _as("alice")
    order_id, _ = _interrupted_payment(alice)
    recover = f"{API}/operations/recover"

    # A delivery that may still be running is left alone.
    early = _as("operator").post(recover, json={"limit": 10})
    assert early.json()["examined"] == 0
    with _Session() as db:
        row = db.query(CommerceProviderEventRecord).one()
        row.received_at = datetime.now(UTC) - timedelta(minutes=6)
        db.commit()

    late = _as("operator").post(recover, json={"limit": 10})

    assert late.json() == {"examined": 1, "processed": 1, "retried": 0, "dead_lettered": 0}
    view = _as("alice").get(f"/api/v1/orders/{order_id}").json()
    assert view["order"]["state"] == "fulfilled"
    assert len(view["entitlements"]) == 1


def test_an_entry_that_the_database_refuses_does_not_stop_the_recovery() -> None:
    """The next entry is finished, and the refused one keeps the kind of the error only."""
    alice = _as("alice")
    order_id, _ = _interrupted_payment(alice)
    created = _event(event_id="evt-new", event_type="order.created", order_id=order_id, paid=False)
    assert _signed_post(alice, created).json()["state"] == "ignored"
    with _Session() as db:
        for row in db.query(CommerceProviderEventRecord):
            row.state = "received"
            row.received_at -= timedelta(minutes=6)
        db.commit()

    with _database_refuses():
        result = _as("operator").post(f"{API}/operations/recover", json={"limit": 10})

    assert result.json() == {"examined": 2, "processed": 1, "retried": 1, "dead_lettered": 0}
    with _Session() as db:
        row = db.query(CommerceProviderEventRecord).filter_by(event_id="evt-cut").one()
        assert (row.state, row.last_error) == ("retry", "OperationalError")


def _plan_retry(when: datetime) -> None:
    """Move the next attempt of the only entry, so that no test depends on two real seconds."""
    with _Session() as db:
        row = db.query(CommerceProviderEventRecord).one()
        row.next_retry_at = when
        db.commit()


def test_mismatched_total_is_journaled_for_recovery_without_access() -> None:
    alice = _as("alice")
    order_id, _ = _start(alice)
    before = datetime.now(UTC)
    result = _signed_post(
        alice,
        _event(
            event_id="evt-wrong-total",
            event_type="order.paid",
            order_id=order_id,
            paid=True,
            total=9999,
        ),
    )
    after = datetime.now(UTC)
    assert result.status_code == 200
    assert result.json()["state"] == "retry"
    assert alice.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []
    events = _as("operator").get(f"{API}/operations/events").json()
    assert events[0]["state"] == "retry"
    assert events[0]["payload_sha256"]
    assert "customer" not in json.dumps(events[0]).lower()
    planned = datetime.fromisoformat(events[0]["next_retry_at"])
    assert before <= planned - timedelta(seconds=2) <= after
    _plan_retry(datetime.now(UTC) + timedelta(hours=1))
    not_due = _as("operator").post(f"{API}/operations/recover", json={"limit": 10})
    assert not_due.json() == {
        "examined": 0,
        "processed": 0,
        "retried": 0,
        "dead_lettered": 0,
    }
    _plan_retry(datetime.now(UTC) - timedelta(seconds=1))
    retried = _as("operator").post(f"{API}/operations/recover", json={"limit": 10})
    assert retried.json()["retried"] == 1


def test_a_refund_delivered_before_the_payment_is_applied_with_it() -> None:
    """The provider does not send the refund again, so nobody else would end the access."""
    alice = _as("alice")
    order_id, _ = _start(alice)
    base_time = datetime.now(UTC)
    refund = _event(
        event_id="evt-refund",
        event_type="order.refunded",
        order_id=order_id,
        paid=True,
        refunded=4900,
        occurred_at=base_time + timedelta(seconds=2),
    )
    assert _signed_post(alice, refund).json()["state"] == "retry"
    paid = _event(
        event_id="evt-paid-late",
        event_type="order.paid",
        order_id=order_id,
        paid=True,
        occurred_at=base_time + timedelta(seconds=1),
    )
    assert _signed_post(alice, paid).json()["state"] == "processed"
    with _Session() as db:
        row = db.query(CommerceProviderEventRecord).filter_by(event_id="evt-refund").one()
        assert (row.state, row.last_error) == ("processed", "")
    view = alice.get(f"/api/v1/orders/{order_id}").json()
    assert view["order"]["state"] == "refunded"
    assert view["entitlements"][0]["state"] == "refunded"


def test_a_waiting_refund_that_cannot_be_read_leaves_the_payment_alone() -> None:
    """The refund is deferred on its own, and the payment sent again finishes it."""
    alice = _as("alice")
    order_id, _ = _start(alice)
    paid_at = datetime.now(UTC)
    refund = _event(
        event_id="evt-refund",
        event_type="order.refunded",
        order_id=order_id,
        paid=True,
        refunded=4900,
        occurred_at=paid_at + timedelta(seconds=1),
    )
    assert _signed_post(alice, refund).json()["state"] == "retry"
    paid = _event(
        event_id="evt-paid",
        event_type="order.paid",
        order_id=order_id,
        paid=True,
        occurred_at=paid_at,
    )
    with _damaged_entry("evt-refund"):
        assert _signed_post(alice, paid).json()["state"] == "processed"
        with _Session() as db:
            rows = db.query(CommerceProviderEventRecord).all()
            states = {row.event_id: (row.state, row.last_error) for row in rows}
    assert states == {"evt-paid": ("processed", ""), "evt-refund": ("retry", "ValidationError")}
    assert alice.get(f"/api/v1/orders/{order_id}").json()["order"]["state"] == "fulfilled"

    again = _signed_post(alice, paid).json()

    assert again == {"event_id": "evt-paid", "state": "processed", "duplicate": True}
    view = alice.get(f"/api/v1/orders/{order_id}").json()
    assert view["order"]["state"] == "refunded"
    assert view["entitlements"][0]["state"] == "refunded"


def test_signed_events_fail_closed_on_binding_and_terms() -> None:
    alice = _as("alice")
    order_id, _ = _start(alice)
    created = _event(
        event_id="evt-created",
        event_type="order.created",
        order_id=order_id,
        paid=False,
    )
    assert _signed_post(alice, created).json()["state"] == "ignored"

    unpaid = _event(
        event_id="evt-unpaid",
        event_type="order.paid",
        order_id=order_id,
        paid=False,
    )
    assert _signed_post(alice, unpaid).json()["state"] == "retry"

    wrong_currency = _event(
        event_id="evt-currency",
        event_type="order.paid",
        order_id=order_id,
        paid=True,
    )
    cast(dict[str, object], wrong_currency["data"])["currency"] = "usd"
    assert _signed_post(alice, wrong_currency).json()["state"] == "retry"

    partial_refund = _event(
        event_id="evt-partial-refund",
        event_type="order.refunded",
        order_id=order_id,
        paid=True,
        refunded=100,
    )
    assert _signed_post(alice, partial_refund).json()["state"] == "retry"
    assert alice.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []

    mismatched = _event(
        event_id="evt-mismatched",
        event_type="order.paid",
        order_id=order_id,
        paid=True,
    )
    metadata = cast(dict[str, object], cast(dict[str, object], mismatched["data"])["metadata"])
    metadata["fluctara_attempt_id"] = "wrong-attempt"
    assert _signed_post(alice, mismatched).status_code == 409


def test_signed_paid_event_recovers_provider_success_local_commit_gap() -> None:
    alice = _as("alice")
    order_id, _ = _start(alice)
    recovered = _event(
        event_id="evt-recovered-checkout",
        event_type="order.paid",
        order_id=order_id,
        paid=True,
    )
    cast(dict[str, object], recovered["data"])["checkout_id"] = "orphan-provider-checkout"
    with _Session() as db:
        from fluctara.db.models import CommerceCheckoutRecord

        db.query(CommerceCheckoutRecord).delete()
        db.commit()
    result = _signed_post(alice, recovered)
    assert result.status_code == 200
    assert result.json()["state"] == "processed"
    view = alice.get(f"/api/v1/orders/{order_id}").json()
    assert view["order"]["state"] == "fulfilled"
    with _Session() as db:
        from fluctara.db.models import CommerceCheckoutRecord

        row = db.query(CommerceCheckoutRecord).one()
        assert row.provider_checkout_id == "orphan-provider-checkout"
        assert "recovered" in row.checkout_id


def test_duplicate_identity_mismatch_and_dead_letter_accounting() -> None:
    alice = _as("alice")
    order_id, _ = _start(alice)
    event = _event(
        event_id="evt-duplicate-bytes",
        event_type="order.paid",
        order_id=order_id,
        paid=True,
        total=9999,
    )
    assert _signed_post(alice, event).json()["state"] == "retry"
    changed = _event(
        event_id="evt-duplicate-bytes",
        event_type="order.paid",
        order_id=order_id,
        paid=True,
        total=9998,
    )
    assert _signed_post(alice, changed).status_code == 409

    with _Session() as db:
        row = db.query(CommerceProviderEventRecord).filter_by(event_id="evt-duplicate-bytes").one()
        row.retry_count = 4
        row.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    result = _as("operator").post(f"{API}/operations/recover", json={"limit": 10})
    assert result.status_code == 200
    assert result.json()["dead_lettered"] == 1

    # A dead letter is reconciled through the real provider GET boundary. The
    # test transport returns 503, so it remains a counted dead letter.
    again = _as("operator").post(f"{API}/operations/recover", json={"limit": 10})
    assert again.status_code == 200
    assert again.json()["dead_lettered"] == 1


def test_checkout_requires_exact_local_sku_provider_mapping(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    alice = _as("alice")
    order = alice.post(
        "/api/v1/orders",
        json={"idempotency_key": "checkout.mapping.order", "sku_id": SKU},
    )
    order_id = cast(str, order.json()["order"]["order_id"])
    monkeypatch.setenv(
        "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON",
        json.dumps({"another-sku": PRODUCT}),
    )
    missing = alice.post(f"{API}/{order_id}", json={"idempotency_key": "checkout.mapping.missing"})
    assert missing.status_code == 422

    monkeypatch.setenv(
        "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON",
        json.dumps({SKU: "different-provider-product"}),
    )
    mismatch = alice.post(
        f"{API}/{order_id}", json={"idempotency_key": "checkout.mapping.mismatch"}
    )
    assert mismatch.status_code == 503
    assert mismatch.json()["detail"] == CHECKOUT_UNAVAILABLE
    assert "order checkout unavailable: provider checkout selected an unexpected product" in (
        caplog.text
    )


@pytest.mark.parametrize("environment", list(CheckoutEnvironment))
def test_checkout_environment_survives_read_and_replay(
    monkeypatch: pytest.MonkeyPatch, environment: CheckoutEnvironment
) -> None:
    calls = []

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = json.loads(request.content)
        assert body["allow_discount_codes"] is False
        origin = "sandbox.polar.sh" if environment is CheckoutEnvironment.SANDBOX else "polar.sh"
        assert request.url.host == (
            "sandbox-api.polar.sh" if environment is CheckoutEnvironment.SANDBOX else "api.polar.sh"
        )
        return httpx.Response(
            201,
            json={
                "id": "polar-checkout-1",
                "amount": 4900,
                "discount_amount": 0,
                "url": f"https://{origin}/checkout/polar_c_checkout_1",
                "currency": "chf",
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                "product_id": PRODUCT,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(transport)) as http:
        provider = PolarProvider(
            access_token="test-token",
            webhook_secret=SECRET,
            success_url="https://fluctara.com/success",
            return_url="https://fluctara.com/programmes",
            client=http,
            environment=environment,
        )
        monkeypatch.setitem(_app.dependency_overrides, payment_provider, lambda: provider)
        with _as("alice") as client:
            order_id, checkout_id = _start(client, environment=environment.value)
            read = client.get(f"{API}/{checkout_id}")
            assert read.status_code == 200
            assert read.json()["environment"] == environment.value
            replay = client.post(f"{API}/{order_id}", json={"idempotency_key": "checkout.start.1"})
            assert replay.status_code == 201
            assert replay.json() == read.json()
            assert len(calls) == 1
            event = _event(
                event_id="environment-recovered",
                event_type="order.paid",
                order_id=order_id,
                paid=True,
            )
            with _Session() as db:
                db.query(CommerceCheckoutRecord).delete()
                db.commit()
            assert _signed_post(client, event).json()["state"] == "processed"
            with _Session() as db:
                recovered_id = db.query(CommerceCheckoutRecord).one().checkout_id
            assert client.get(f"{API}/{recovered_id}").json()["environment"] == environment.value


@pytest.mark.parametrize("tax_behaviour", [TaxBehaviour.INCLUSIVE, TaxBehaviour.EXCLUSIVE])
def test_taxed_payment_and_full_refund_preserve_exact_terms(tax_behaviour: TaxBehaviour) -> None:
    with _Session() as db:
        row = db.query(ProgrammeSkuRecord).one()
        sku = ProgrammeSku.model_validate_json(row.sku_json)
        row.sku_json = sku.model_copy(update={"tax_behaviour": tax_behaviour}).model_dump_json()
        db.commit()
    with _as("alice") as client:
        order_id, _ = _start(client)
        total = 5250 if tax_behaviour is TaxBehaviour.EXCLUSIVE else 4900
        subtotal = total - 350
        timestamp = datetime.now(UTC)
        paid = _event(
            event_id="taxed-paid",
            event_type="order.paid",
            order_id=order_id,
            paid=True,
            total=total,
            occurred_at=timestamp,
        )
        cast(dict[str, object], paid["data"])["subtotal_amount"] = subtotal
        if tax_behaviour is TaxBehaviour.EXCLUSIVE:
            wrong_subtotal = json.loads(json.dumps(paid))
            wrong_subtotal["id"] = "wrong-exclusive-subtotal"
            wrong_subtotal["data"]["subtotal_amount"] = subtotal - 1
            wrong_subtotal["data"]["tax_amount"] = 351
            assert _signed_post(client, wrong_subtotal).json()["state"] == "retry"
            assert client.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []
        # A signed zero-total event cannot silently waive a paid SKU's price.
        discounted = json.loads(json.dumps(paid))
        discounted["id"] = "unexpected-discount"
        discounted["data"]["total_amount"] = 0
        assert _signed_post(client, discounted).json()["state"] == "retry"
        assert client.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []
        assert _signed_post(client, paid).json()["state"] == "processed"
        assert _signed_post(client, paid).json()["duplicate"] is True
        view = client.get(f"/api/v1/orders/{order_id}").json()
        assert view["order"]["state"] == "fulfilled"
        assert len(view["entitlements"]) == 1
        refund = _event(
            event_id="taxed-refund",
            event_type="order.refunded",
            order_id=order_id,
            paid=True,
            total=total,
            refunded=subtotal,
            occurred_at=timestamp + timedelta(seconds=1),
        )
        cast(dict[str, object], refund["data"]).update(
            subtotal_amount=subtotal,
            refunded_tax_amount=350,
        )
        partial = json.loads(json.dumps(refund))
        partial["id"] = "partial-tax-refund"
        partial["data"]["refunded_tax_amount"] = 349
        # A refund one minor unit short of the total is a partial refund: recorded and
        # processed, never dead-lettered, and the order and its access stay as they are.
        assert _signed_post(client, partial).json()["state"] == "processed"
        assert _signed_post(client, partial).json()["duplicate"] is True
        after_partial = client.get(f"/api/v1/orders/{order_id}").json()
        assert after_partial["order"]["state"] == "fulfilled"
        assert after_partial["entitlements"] == view["entitlements"]
        assert after_partial["events"][-1]["action"] == "payment.partial_refund"
        too_much = json.loads(json.dumps(refund))
        too_much["id"] = "refund-above-total"
        too_much["data"]["refunded_tax_amount"] = 351
        assert _signed_post(client, too_much).json()["state"] == "retry"
        nothing = json.loads(json.dumps(refund))
        nothing["id"] = "refund-of-nothing"
        nothing["data"]["refunded_amount"] = 0
        nothing["data"]["refunded_tax_amount"] = 0
        assert _signed_post(client, nothing).json()["state"] == "retry"
        assert _signed_post(client, refund).json()["state"] == "processed"
        assert _signed_post(client, refund).json()["duplicate"] is True
        assert client.get(f"/api/v1/orders/{order_id}").json()["order"]["state"] == "refunded"


@pytest.mark.parametrize(
    "mapping",
    [
        json.dumps({SKU: PRODUCT, "other-sku": PRODUCT}),
        f'{{"{SKU}": "other-product", "{SKU}": "{PRODUCT}"}}',
        json.dumps({SKU: " " + PRODUCT}),
    ],
)
def test_invalid_product_mapping_stops_checkout_before_provider_call(
    monkeypatch: pytest.MonkeyPatch, mapping: str
) -> None:
    with _as("alice") as client:
        order = client.post(
            "/api/v1/orders", json={"idempotency_key": "invalid.map.order", "sku_id": SKU}
        )
        assert order.status_code == 201
        order_id = order.json()["order"]["order_id"]
        monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", mapping)
        response = client.post(
            f"{API}/{order_id}", json={"idempotency_key": "invalid.map.checkout"}
        )
        assert response.status_code == 503
        assert response.json()["detail"] == CHECKOUT_UNAVAILABLE
        with _Session() as db:
            assert db.query(CommerceCheckoutRecord).count() == 0
        assert client.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("amount", 4800),
        ("amount", 5000),
        ("amount", 0),
        ("amount", None),
        ("amount", "4900"),
        ("amount", 4900.0),
        ("amount", True),
        ("discount_amount", 1),
        ("discount_amount", None),
        ("discount_amount", False),
        ("expires_at", NOW.isoformat()),
        ("status", "expired"),
        ("status", "failed"),
        ("status", "succeeded"),
        ("status", "unexpected"),
    ],
)
def test_checkout_rejects_invalid_provider_session_before_redirect(
    monkeypatch: pytest.MonkeyPatch, field: str, value: object
) -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        response = _transport(request)
        body = response.json()
        if value is None:
            body.pop(field)
        else:
            body[field] = value
        return httpx.Response(201, json=body)

    with httpx.Client(transport=httpx.MockTransport(transport)) as http:
        provider = PolarProvider(
            access_token="sandbox-token",
            webhook_secret=SECRET,
            success_url="https://fluctara.com/success",
            return_url="https://fluctara.com/programmes",
            client=http,
        )
        monkeypatch.setitem(_app.dependency_overrides, payment_provider, lambda: provider)
        with _as("alice") as client:
            order = client.post(
                "/api/v1/orders", json={"idempotency_key": "price.order", "sku_id": SKU}
            )
            assert order.status_code == 201
            order_id = order.json()["order"]["order_id"]
            response = client.post(f"{API}/{order_id}", json={"idempotency_key": "price.checkout"})
            assert response.status_code == 503
            assert "redirect_url" not in response.text
            assert "polar_c_" not in response.text
            with _Session() as db:
                assert db.query(CommerceCheckoutRecord).count() == 0
            assert client.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []


def test_expired_checkout_requires_explicit_new_request(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def transport(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        body = _transport(request).json()
        body["id"] = f"checkout-expiry-{calls}"
        body["url"] = f"https://sandbox.polar.sh/checkout/polar_c_expiry_{calls}"
        return httpx.Response(201, json=body)

    with httpx.Client(transport=httpx.MockTransport(transport)) as http:
        provider = PolarProvider(
            access_token="sandbox-token",
            webhook_secret=SECRET,
            success_url="https://fluctara.com/success",
            return_url="https://fluctara.com/programmes",
            client=http,
        )
        monkeypatch.setitem(_app.dependency_overrides, payment_provider, lambda: provider)
        with _as("alice") as client:
            order_id, checkout_id = _start(client)
            with _Session() as db:
                row = db.query(CommerceCheckoutRecord).one()
                snapshot = json.loads(row.snapshot_json)
                snapshot["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
                row.snapshot_json = json.dumps(snapshot)
                db.commit()
            assert client.get(f"{API}/{checkout_id}").json()["state"] == "expired"
            replay = client.post(f"{API}/{order_id}", json={"idempotency_key": "checkout.start.1"})
            assert replay.status_code == 422
            assert "redirect_url" not in replay.text
            assert calls == 1
            fresh = client.post(f"{API}/{order_id}", json={"idempotency_key": "checkout.retry.2"})
            assert fresh.status_code == 201
            assert fresh.json()["checkout_id"] != checkout_id
            assert fresh.json()["state"] == "open"
            assert calls == 2


def test_completed_checkout_does_not_expire_or_reopen() -> None:
    with _as("alice") as client:
        order_id, checkout_id = _start(client)
        event = _event(
            event_id="paid-before-expiry", event_type="order.paid", order_id=order_id, paid=True
        )
        assert _signed_post(client, event).json()["state"] == "processed"
        with _Session() as db:
            row = db.query(CommerceCheckoutRecord).one()
            snapshot = json.loads(row.snapshot_json)
            snapshot["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
            row.snapshot_json = json.dumps(snapshot)
            db.commit()
        assert client.get(f"{API}/{checkout_id}").json()["state"] == "succeeded"
        for key in ("checkout.start.1", "checkout.after.payment"):
            response = client.post(f"{API}/{order_id}", json={"idempotency_key": key})
            assert response.status_code == 422
            assert "redirect_url" not in response.text
        assert len(client.get(f"/api/v1/orders/{order_id}").json()["entitlements"]) == 1


def test_missing_order_sku_cannot_grant_access_from_a_signed_payment() -> None:
    with _as("alice") as client:
        order_id, _ = _start(client)
        with _Session() as db:
            db.delete(db.query(ProgrammeSkuRecord).one())
            db.commit()
        result = _signed_post(
            client,
            _event(
                event_id="missing-order-sku",
                event_type="order.paid",
                order_id=order_id,
                paid=True,
            ),
        )
        assert result.status_code == 200
        assert result.json()["state"] == "retry"
        assert client.get(f"/api/v1/orders/{order_id}").json()["entitlements"] == []


def test_checkout_provider_settings_refuse_with_the_fixed_sentence(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Missing provider credentials or an unsafe return URL never reach the caller as text."""
    monkeypatch.delenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", raising=False)
    with pytest.raises(HTTPException) as missing:
        payment_provider()
    assert (missing.value.status_code, missing.value.detail) == (503, CHECKOUT_UNAVAILABLE)
    assert "order checkout unavailable: provider checkout is not configured" in caplog.text

    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", "sandbox-token")
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", "whsec_" + "a" * 32)
    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL", "http://unsafe.test")
    with pytest.raises(HTTPException) as unsafe:
        payment_provider()
    assert (unsafe.value.status_code, unsafe.value.detail) == (503, CHECKOUT_UNAVAILABLE)
    assert "order checkout unavailable: checkout return URLs must use HTTPS" in caplog.text
