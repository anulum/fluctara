# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless Purchase Route Tests
"""Real FastAPI, SQLAlchemy, signed webhook, mail, and S3-origin purchase journey."""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session, sessionmaker
from standardwebhooks import Webhook

from fluctara.api.v1 import order_checkout as checkout_api
from fluctara.api.v1 import purchase_access as purchase_api
from fluctara.api.v1.deps import get_current_user_id
from fluctara.commerce.fulfilment import CommerceFulfilment
from fluctara.commerce.object_storage import ObjectStorageIntegrityError, PrivateObjectDelivery
from fluctara.commerce.provider import CommerceProviderError, PolarSandboxProvider
from fluctara.commerce.purchase_access import (
    PurchaseAccessConflict,
    PurchaseAccessError,
    PurchaseAccessGone,
    PurchaseAccessNotFound,
    PurchaseAccessService,
    PurchaseAccessUnavailable,
)
from fluctara.commerce.store import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceStore,
    CommerceTransitionError,
)
from fluctara.contracts.checkout import CheckoutCreate
from fluctara.contracts.commerce import (
    OrderCreate,
    OrderState,
    OrderView,
    PaymentAttemptCreate,
    PaymentEventApply,
)
from fluctara.contracts.purchase_access import PublicPurchaseCreate
from fluctara.db.models import (
    Base,
    CommerceCheckoutRecord,
    CommerceOrderRecord,
    CommerceProviderEventRecord,
    CommercePurchaseAccessRecord,
)
from fluctara.mail.provider import reset_mail_provider
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from tests.unit.test_object_storage import object_origin, settings
from tests.unit.test_purchase_access import (
    ASSET_ID,
    MERCHANT,
    SKU_ID,
    TOKEN_KEY,
    _seed_catalogue,
)

NOW = datetime(2026, 8, 26, 16, tzinfo=UTC)
SECRET = "whsec_" + base64.b64encode(b"purchase-route-webhook-secret!!").decode()


@dataclass
class RouteHarness:
    client: TestClient
    db: Session
    mail: SQLiteMailStore
    store: CommerceStore
    access: PurchaseAccessService
    fulfilment: CommerceFulfilment
    provider: PolarSandboxProvider


@pytest.fixture()
def routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[RouteHarness]:
    monkeypatch.setenv(
        "FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON",
        json.dumps({SKU_ID: ASSET_ID}),
    )
    engine = create_engine(f"sqlite:///{tmp_path / 'routes.db'}")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    _seed_catalogue(db)
    store = CommerceStore(db, token_key=TOKEN_KEY, now=lambda: NOW)
    mail = SQLiteMailStore(str(tmp_path / "mail.db"))
    with object_origin() as endpoint:
        access = PurchaseAccessService(
            db,
            store=store,
            token_key=TOKEN_KEY,
            mail_store=mail,
            mail_service=MailService(mail),
            access_base_url="https://fluctara.test/purchase/access/",
            object_delivery=PrivateObjectDelivery(settings(endpoint)),
            now=lambda: NOW,
        )

        def checkout_handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(503, json={"detail": "reconciliation unavailable"})
            body = json.loads(request.content)
            if "customer_email" in body:
                assert body["customer_email"] == "buyer@example.com"
                assert body["external_customer_id"].startswith("purchase-")
            return httpx.Response(
                201,
                json={
                    "id": "polar-checkout-one",
                    "url": "https://sandbox.polar.sh/checkout/one",
                    "status": "open",
                    "expires_at": (NOW + timedelta(hours=1)).isoformat(),
                    "product_id": "polar-product-one",
                },
            )

        provider = PolarSandboxProvider(
            access_token="sandbox-token",
            webhook_secret=SECRET,
            success_url="https://fluctara.test/purchase/confirmation",
            return_url="https://fluctara.test/programmes/focus/",
            client=httpx.Client(transport=httpx.MockTransport(checkout_handler)),
        )
        fulfilment = CommerceFulfilment(
            db,
            store=store,
            provider=provider,
            product_map={SKU_ID: "polar-product-one"},
            purchase_access=access,
            now=lambda: NOW,
        )
        app = FastAPI()
        app.include_router(purchase_api.router)
        app.include_router(checkout_api.router)
        app.dependency_overrides[purchase_api._merchant_id] = lambda: MERCHANT
        app.dependency_overrides[purchase_api._store] = lambda: store
        app.dependency_overrides[purchase_api._purchase_access] = lambda: access
        app.dependency_overrides[purchase_api._fulfilment] = lambda: fulfilment
        app.dependency_overrides[checkout_api._merchant_id] = lambda: MERCHANT
        app.dependency_overrides[checkout_api._fulfilment] = lambda: fulfilment
        app.dependency_overrides[get_current_user_id] = lambda: "account-alice"
        with TestClient(app) as client:
            yield RouteHarness(client, db, mail, store, access, fulfilment, provider)
        assert provider._client is not None  # noqa: SLF001 - test owns the injected client
        provider._client.close()  # noqa: SLF001 - owns the real test HTTP client
    mail.close()
    db.close()
    engine.dispose()


def _create(routes: RouteHarness) -> dict[str, object]:
    response = routes.client.post(
        "/api/v1/public-purchases",
        json={
            "idempotency_key": "browser-purchase-one",
            "sku_id": SKU_ID,
            "email": "buyer@example.com",
            "locale": "en",
            "terms_version": "terms-v1",
            "media_licence_version": "media-v1",
            "statutory_rights_notice_version": "rights-v1",
            "immediate_digital_delivery_requested": True,
            "statutory_rights_notice_acknowledged": True,
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, object], response.json())


def _form_data() -> dict[str, str]:
    return {
        "sku_id": SKU_ID,
        "email": "buyer@example.com",
        "locale": "en-GB",
        "terms_version": "terms-v1",
        "media_licence_version": "media-v1",
        "statutory_rights_notice_version": "rights-v1",
        "immediate_digital_delivery_requested": "true",
        "statutory_rights_notice_acknowledged": "true",
    }


def _signed_event(
    checkout: Mapping[str, object],
    *,
    event_type: str = "order.paid",
    event_id: str | None = None,
    provider_checkout_id: str = "polar-checkout-one",
    provider_product_id: str = "polar-product-one",
    total_amount_minor: int = 4900,
) -> tuple[bytes, dict[str, str]]:
    refunded = 4900 if event_type == "order.refunded" else 0
    event = {
        "id": event_id or f"event-{event_type}",
        "type": event_type,
        "timestamp": (NOW + timedelta(minutes=1)).isoformat(),
        "data": {
            "id": "polar-order-one",
            "paid": event_type == "order.paid",
            "currency": "chf",
            "subtotal_amount": 4900,
            "tax_amount": 0,
            "total_amount": total_amount_minor,
            "refunded_amount": refunded,
            "invoice_number": "INV-1",
            "is_invoice_generated": True,
            "checkout_id": provider_checkout_id,
            "product_id": provider_product_id,
            "metadata": {
                "fluctara_order_id": checkout["order_id"],
                "fluctara_attempt_id": checkout["attempt_id"],
            },
            "customer": {
                "email": "buyer@example.com",
                "email_verified": True,
            },
        },
    }
    body = json.dumps(event, separators=(",", ":")).encode()
    signed_at = datetime.now(UTC)
    message_id = f"message-{event['id']}"
    signature = Webhook(SECRET).sign(message_id, signed_at, body.decode())
    return body, {
        "webhook-id": message_id,
        "webhook-timestamp": str(int(signed_at.timestamp())),
        "webhook-signature": signature,
        "content-type": "application/json",
    }


def _mail_token(routes: RouteHarness) -> str:
    message = routes.mail.list_outbox(status="queued")[-1]
    return str(message["text_body"]).split("/purchase/access/", 1)[1].split(".", 1)[0]


def test_guest_purchase_to_private_download_and_optional_account_claim(
    routes: RouteHarness,
) -> None:
    checkout = _create(routes)
    assert checkout["redirect_url"] == "https://sandbox.polar.sh/checkout/one"
    duplicate = _create(routes)
    assert duplicate == checkout

    checkout_row = routes.db.execute(
        select(CommerceCheckoutRecord).where(
            CommerceCheckoutRecord.checkout_id == checkout["checkout_id"]
        )
    ).scalar_one()
    event_context = {
        "order_id": checkout_row.order_id,
        "attempt_id": checkout_row.attempt_id,
    }
    body, headers = _signed_event(event_context)
    paid = routes.client.post(
        "/api/v1/order-checkout/webhooks/polar",
        content=body,
        headers=headers,
    )
    assert paid.status_code == 200
    first_journal = routes.db.query(CommerceProviderEventRecord).one()
    assert paid.json()["state"] == "processed", first_journal.last_error
    duplicate_paid = routes.client.post(
        "/api/v1/order-checkout/webhooks/polar",
        content=body,
        headers=headers,
    )
    assert duplicate_paid.json()["duplicate"] is True

    journal = routes.db.query(CommerceProviderEventRecord).one()
    assert "buyer@example.com" not in journal.event_json
    token = _mail_token(routes)
    exchanged = routes.client.post(
        "/api/v1/public-purchases/access",
        json={"token": token},
    )
    assert exchanged.status_code == 200
    session = exchanged.json()
    session_headers = {"X-Fluctara-Purchase-Session": session["session_token"]}
    read = routes.client.get("/api/v1/public-purchases/access", headers=session_headers)
    assert read.json() == session

    download = routes.client.post(
        f"/api/v1/public-purchases/access/assets/{ASSET_ID}/download",
        headers=session_headers,
    )
    assert download.status_code == 200
    assert "X-Amz-Signature=" in download.json()["download_url"]

    claimed = routes.client.post(
        "/api/v1/public-purchases/access/claim",
        headers=session_headers,
        json={"idempotency_key": "claim-browser-purchase"},
    )
    assert claimed.status_code == 200
    assert claimed.json()["entitlements"][0]["subject_user_id"] == "account-alice"

    recovery = routes.client.post(
        "/api/v1/public-purchases/recovery",
        json={"email": "buyer@example.com"},
    )
    unknown = routes.client.post(
        "/api/v1/public-purchases/recovery",
        json={"email": "unknown@example.com"},
    )
    assert recovery.status_code == unknown.status_code == 202
    assert recovery.json() == unknown.json() == {"status": "accepted"}


@pytest.mark.parametrize("origin", [None, "https://fluctara.com"])
def test_no_javascript_public_form_redirects_to_exact_polar_checkout(
    routes: RouteHarness,
    origin: str | None,
) -> None:
    headers = {} if origin is None else {"Origin": origin}
    response = routes.client.post(
        "/api/v1/public-purchases/checkout",
        data=_form_data(),
        headers=headers,
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "https://sandbox.polar.sh/checkout/one"


def test_no_javascript_public_form_rejects_unreviewed_shapes(
    routes: RouteHarness,
) -> None:
    unsupported = routes.client.post(
        "/api/v1/public-purchases/checkout",
        json=_form_data(),
        follow_redirects=False,
    )
    assert unsupported.status_code == 415

    bad_origin = routes.client.post(
        "/api/v1/public-purchases/checkout",
        data=_form_data(),
        headers={"Origin": "https://attacker.example"},
        follow_redirects=False,
    )
    assert bad_origin.status_code == 403

    oversized = routes.client.post(
        "/api/v1/public-purchases/checkout",
        content=b"x=" + b"a" * 4_096,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert oversized.status_code == 413

    invalid_utf8 = routes.client.post(
        "/api/v1/public-purchases/checkout",
        content=b"\xff",
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
        follow_redirects=False,
    )
    assert invalid_utf8.status_code == 422

    missing = _form_data()
    del missing["terms_version"]
    assert (
        routes.client.post(
            "/api/v1/public-purchases/checkout", data=missing, follow_redirects=False
        ).status_code
        == 422
    )

    duplicate_body = "&".join(
        ["sku_id=first", "sku_id=second"]
        + [f"{key}={value}" for key, value in _form_data().items() if key != "sku_id"]
    )
    assert (
        routes.client.post(
            "/api/v1/public-purchases/checkout",
            content=duplicate_body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        ).status_code
        == 422
    )

    for acknowledgement in (
        "immediate_digital_delivery_requested",
        "statutory_rights_notice_acknowledged",
    ):
        unacknowledged = _form_data()
        unacknowledged[acknowledgement] = "false"
        assert (
            routes.client.post(
                "/api/v1/public-purchases/checkout",
                data=unacknowledged,
                follow_redirects=False,
            ).status_code
            == 422
        )


def test_public_route_error_mapping_is_fail_closed() -> None:
    cases = (
        (PurchaseAccessNotFound("missing"), 404),
        (CommerceNotFoundError("missing"), 404),
        (PurchaseAccessGone("gone"), 410),
        (PurchaseAccessConflict("conflict"), 409),
        (CommerceConflictError("conflict"), 409),
        (CommerceTransitionError("invalid"), 422),
        (PurchaseAccessUnavailable("unavailable"), 503),
        (ObjectStorageIntegrityError("object mismatch"), 503),
        (CommerceProviderError("provider"), 503),
        (PurchaseAccessError("bad request"), 400),
    )
    for error, expected in cases:
        with pytest.raises(HTTPException) as raised:
            purchase_api._raise_error(error)
        assert raised.value.status_code == expected

    unknown = RuntimeError("unknown")
    with pytest.raises(RuntimeError) as raised_unknown:
        purchase_api._raise_error(unknown)
    assert raised_unknown.value is unknown


def test_public_route_dependencies_build_only_from_complete_configuration(
    routes: RouteHarness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", MERCHANT)
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", TOKEN_KEY.decode())
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", "sandbox-token")
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv(
        "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", json.dumps({SKU_ID: "polar-product-one"})
    )
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "dependency-mail.db"))
    reset_mail_provider(close_store=True)
    try:
        assert purchase_api._merchant_id() == MERCHANT
        store = purchase_api._store(routes.db)
        access_without_storage = purchase_api._purchase_access(routes.db, store)
        assert access_without_storage.object_delivery_configured is False

        with object_origin() as endpoint:
            configured = settings(endpoint)
            for name, value in {
                "FLUCTARA_COMMERCE_OBJECT_ENDPOINT": configured.endpoint_url,
                "FLUCTARA_COMMERCE_OBJECT_REGION": configured.region,
                "FLUCTARA_COMMERCE_OBJECT_BUCKET": configured.bucket,
                "FLUCTARA_COMMERCE_OBJECT_PREFIX": configured.prefix,
                "FLUCTARA_COMMERCE_OBJECT_ACCESS_KEY": configured.access_key,
                "FLUCTARA_COMMERCE_OBJECT_SECRET_KEY": configured.secret_key,
                "FLUCTARA_COMMERCE_OBJECT_URL_TTL_SECONDS": configured.authorization_seconds,
            }.items():
                monkeypatch.setenv(name, str(value))
            access = purchase_api._purchase_access(routes.db, store)
            assert access.object_delivery_configured is True

        provider = purchase_api._provider()
        fulfilment = purchase_api._fulfilment(routes.db, store, provider, access)
        assert isinstance(fulfilment, CommerceFulfilment)
        request = PublicPurchaseCreate(
            idempotency_key="dependency-unconfigured-delivery",
            sku_id=SKU_ID,
            email="buyer@example.com",
            terms_version="terms-v1",
            media_licence_version="media-v1",
            statutory_rights_notice_version="rights-v1",
            immediate_digital_delivery_requested=True,
            statutory_rights_notice_acknowledged=True,
        )
        with pytest.raises(HTTPException) as unconfigured_delivery:
            purchase_api.create_public_purchase(
                request,
                MERCHANT,
                store,
                access_without_storage,
                fulfilment,
            )
        assert unconfigured_delivery.value.status_code == 503
    finally:
        reset_mail_provider(close_store=True)


def test_public_route_dependencies_fail_closed_when_incomplete(
    routes: RouteHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLUCTARA_COMMERCE_OWNER_ID", raising=False)
    with pytest.raises(HTTPException) as owner:
        purchase_api._merchant_id()
    assert owner.value.status_code == 503

    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "short")
    with pytest.raises(HTTPException) as store:
        purchase_api._store(routes.db)
    assert store.value.status_code == 503
    with pytest.raises(HTTPException) as access:
        purchase_api._purchase_access(routes.db, CommerceStore(routes.db, token_key=TOKEN_KEY))
    assert access.value.status_code == 503

    monkeypatch.delenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", raising=False)
    with pytest.raises(HTTPException) as missing_provider:
        purchase_api._provider()
    assert missing_provider.value.status_code == 503

    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", "sandbox-token")
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL", "http://unsafe.test")
    with pytest.raises(HTTPException) as unsafe_provider:
        purchase_api._provider()
    assert unsafe_provider.value.status_code == 503


def test_public_routes_map_real_service_failures(routes: RouteHarness) -> None:
    unknown_sku = routes.client.post(
        "/api/v1/public-purchases",
        json={
            "idempotency_key": "browser-unknown-sku",
            "sku_id": "sku-missing",
            "email": "buyer@example.com",
            "locale": "en",
            "terms_version": "terms-v1",
            "media_licence_version": "media-v1",
            "statutory_rights_notice_version": "rights-v1",
            "immediate_digital_delivery_requested": True,
            "statutory_rights_notice_acknowledged": True,
        },
    )
    assert unknown_sku.status_code == 404

    invalid_token = "x" * 32
    assert (
        routes.client.post(
            "/api/v1/public-purchases/access", json={"token": invalid_token}
        ).status_code
        == 404
    )
    headers = {"X-Fluctara-Purchase-Session": invalid_token}
    assert routes.client.get("/api/v1/public-purchases/access", headers=headers).status_code == 404
    assert (
        routes.client.post(
            f"/api/v1/public-purchases/access/assets/{ASSET_ID}/download", headers=headers
        ).status_code
        == 404
    )
    assert (
        routes.client.post(
            "/api/v1/public-purchases/access/claim",
            headers=headers,
            json={"idempotency_key": "claim-invalid-session"},
        ).status_code
        == 404
    )


def test_recovery_route_hides_corrupt_active_custody_behind_unavailable(
    routes: RouteHarness,
) -> None:
    checkout = _create(routes)
    checkout_row = routes.db.execute(
        select(CommerceCheckoutRecord).where(
            CommerceCheckoutRecord.checkout_id == checkout["checkout_id"]
        )
    ).scalar_one()
    body, headers = _signed_event(
        {"order_id": checkout_row.order_id, "attempt_id": checkout_row.attempt_id}
    )
    assert (
        routes.client.post(
            "/api/v1/order-checkout/webhooks/polar", content=body, headers=headers
        ).status_code
        == 200
    )
    custody = routes.db.query(CommercePurchaseAccessRecord).one()
    custody.email_ciphertext = "unsupported"
    routes.db.commit()
    recovery = routes.client.post(
        "/api/v1/public-purchases/recovery", json={"email": "buyer@example.com"}
    )
    assert recovery.status_code == 503


def test_guest_checkout_refuses_account_order_and_conflicting_replay(
    routes: RouteHarness,
) -> None:
    account_order = routes.store.create_order(
        MERCHANT,
        "account-alice",
        OrderCreate(idempotency_key="account-order-not-guest", sku_id=SKU_ID),
    ).order
    with pytest.raises(CommerceTransitionError, match="unbound"):
        routes.fulfilment.create_guest_checkout(
            MERCHANT,
            "purchase-account-order",
            account_order,
            "buyer@example.com",
            CheckoutCreate(idempotency_key="account-order-not-guest-checkout"),
        )

    checkout = _create(routes)
    row = routes.db.execute(
        select(CommerceCheckoutRecord).where(
            CommerceCheckoutRecord.checkout_id == checkout["checkout_id"]
        )
    ).scalar_one()
    row.customer_id = "different-purchase"
    routes.db.commit()
    replay = routes.client.post(
        "/api/v1/public-purchases",
        json={
            "idempotency_key": "browser-purchase-one",
            "sku_id": SKU_ID,
            "email": "buyer@example.com",
            "locale": "en",
            "terms_version": "terms-v1",
            "media_licence_version": "media-v1",
            "statutory_rights_notice_version": "rights-v1",
            "immediate_digital_delivery_requested": True,
            "statutory_rights_notice_acknowledged": True,
        },
    )
    assert replay.status_code == 409


def test_checkout_commit_maps_real_unique_provider_identity_conflict(
    routes: RouteHarness,
) -> None:
    _create(routes)
    collision = routes.client.post(
        "/api/v1/public-purchases",
        json={
            "idempotency_key": "browser-purchase-two",
            "sku_id": SKU_ID,
            "email": "buyer@example.com",
            "locale": "en",
            "terms_version": "terms-v1",
            "media_licence_version": "media-v1",
            "statutory_rights_notice_version": "rights-v1",
            "immediate_digital_delivery_requested": True,
            "statutory_rights_notice_acknowledged": True,
        },
    )
    assert collision.status_code == 409
    assert "checkout identity" in collision.json()["detail"]


def test_account_checkout_processes_without_passwordless_purchase_hooks(
    routes: RouteHarness,
) -> None:
    fulfilment = CommerceFulfilment(
        routes.db,
        store=routes.store,
        provider=routes.provider,
        product_map={SKU_ID: "polar-product-one"},
        now=lambda: NOW,
    )
    created = routes.store.create_order(
        MERCHANT,
        "account-alice",
        OrderCreate(idempotency_key="account-without-hooks", sku_id=SKU_ID),
    )
    checkout = fulfilment.create_checkout(
        MERCHANT,
        "account-alice",
        created.order.order_id,
        CheckoutCreate(idempotency_key="account-without-hooks-checkout"),
    )
    body, headers = _signed_event(
        {"order_id": created.order.order_id, "attempt_id": checkout.attempt_id},
        event_id="event-account-without-hooks",
    )
    result = fulfilment.receive_webhook(MERCHANT, body, headers)
    assert result.state.value == "processed"


def test_orphan_provider_bindings_fail_closed_at_each_custody_boundary(
    routes: RouteHarness,
) -> None:
    missing_body, missing_headers = _signed_event(
        {"order_id": "order-missing", "attempt_id": "attempt-missing"},
        event_id="event-missing-order-attempt",
        provider_checkout_id="polar-orphan-missing",
    )
    assert (
        routes.client.post(
            "/api/v1/order-checkout/webhooks/polar",
            content=missing_body,
            headers=missing_headers,
        ).status_code
        == 404
    )

    unbound = routes.store.create_order(
        MERCHANT,
        None,
        OrderCreate(idempotency_key="legacy-unbound-order", sku_id=SKU_ID),
    )
    unbound_view = routes.store.create_payment_attempt(
        MERCHANT,
        "legacy-guest",
        unbound.order.order_id,
        PaymentAttemptCreate(
            idempotency_key="legacy-unbound-attempt",
            attempt_id="attempt-legacy-unbound",
        ),
    )
    unbound_body, unbound_headers = _signed_event(
        {
            "order_id": unbound.order.order_id,
            "attempt_id": unbound_view.payment_attempts[0].attempt_id,
        },
        event_id="event-legacy-unbound",
        provider_checkout_id="polar-orphan-unbound",
    )
    assert (
        routes.client.post(
            "/api/v1/order-checkout/webhooks/polar",
            content=unbound_body,
            headers=unbound_headers,
        ).status_code
        == 404
    )

    account = routes.store.create_order(
        MERCHANT,
        "account-alice",
        OrderCreate(idempotency_key="orphan-product-order", sku_id=SKU_ID),
    )
    account_view = routes.store.create_payment_attempt(
        MERCHANT,
        "account-alice",
        account.order.order_id,
        PaymentAttemptCreate(
            idempotency_key="orphan-product-attempt",
            attempt_id="attempt-orphan-product",
        ),
    )
    product_body, product_headers = _signed_event(
        {
            "order_id": account.order.order_id,
            "attempt_id": account_view.payment_attempts[0].attempt_id,
        },
        event_id="event-orphan-product",
        provider_checkout_id="polar-orphan-product",
        provider_product_id="polar-product-wrong",
    )
    assert (
        routes.client.post(
            "/api/v1/order-checkout/webhooks/polar",
            content=product_body,
            headers=product_headers,
        ).status_code
        == 409
    )

    checkout = routes.fulfilment.create_checkout(
        MERCHANT,
        "account-alice",
        account.order.order_id,
        CheckoutCreate(idempotency_key="orphan-existing-attempt-checkout"),
    )
    rebound_body, rebound_headers = _signed_event(
        {"order_id": account.order.order_id, "attempt_id": checkout.attempt_id},
        event_id="event-orphan-existing-attempt",
        provider_checkout_id="polar-orphan-existing-attempt",
    )
    assert (
        routes.client.post(
            "/api/v1/order-checkout/webhooks/polar",
            content=rebound_body,
            headers=rebound_headers,
        ).status_code
        == 409
    )


def test_recovered_checkout_maps_real_database_insert_failure(
    routes: RouteHarness,
) -> None:
    checkout = _create(routes)
    row = routes.db.execute(
        select(CommerceCheckoutRecord).where(
            CommerceCheckoutRecord.checkout_id == checkout["checkout_id"]
        )
    ).scalar_one()
    event_context = {"order_id": row.order_id, "attempt_id": row.attempt_id}
    routes.db.delete(row)
    routes.db.commit()
    routes.db.execute(
        sql_text(
            "CREATE TRIGGER reject_recovered_checkout "
            "BEFORE INSERT ON commerce_checkouts "
            "BEGIN SELECT RAISE(ABORT, 'simulated concurrent custody conflict'); END"
        )
    )
    routes.db.commit()
    body, headers = _signed_event(
        event_context,
        event_id="event-recovered-insert-conflict",
        provider_checkout_id="polar-recovered-insert-conflict",
    )
    response = routes.client.post(
        "/api/v1/order-checkout/webhooks/polar", content=body, headers=headers
    )
    assert response.status_code == 409
    assert "recovered checkout identity" in response.json()["detail"]


def test_event_with_missing_bound_order_is_retained_for_recovery(
    routes: RouteHarness,
) -> None:
    checkout = _create(routes)
    row = routes.db.execute(
        select(CommerceCheckoutRecord).where(
            CommerceCheckoutRecord.checkout_id == checkout["checkout_id"]
        )
    ).scalar_one()
    context = {"order_id": row.order_id, "attempt_id": row.attempt_id}
    routes.db.query(CommerceOrderRecord).delete()
    routes.db.commit()
    body, headers = _signed_event(context, event_id="event-bound-order-missing")
    response = routes.client.post(
        "/api/v1/order-checkout/webhooks/polar", content=body, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["state"] == "retry"


def test_recovery_counts_multiple_dead_letters_in_one_batch(routes: RouteHarness) -> None:
    checkout = _create(routes)
    row = routes.db.execute(
        select(CommerceCheckoutRecord).where(
            CommerceCheckoutRecord.checkout_id == checkout["checkout_id"]
        )
    ).scalar_one()
    context = {"order_id": row.order_id, "attempt_id": row.attempt_id}
    for suffix in ("one", "two"):
        body, headers = _signed_event(
            context,
            event_id=f"event-dead-letter-{suffix}",
            total_amount_minor=9999,
        )
        response = routes.client.post(
            "/api/v1/order-checkout/webhooks/polar", content=body, headers=headers
        )
        assert response.json()["state"] == "retry"
    for event in routes.db.query(CommerceProviderEventRecord).all():
        event.retry_count = 4
        event.next_retry_at = NOW - timedelta(seconds=1)
    routes.db.commit()
    result = routes.fulfilment.recover(MERCHANT, 10)
    assert result.dead_lettered == 2


class _StateDriftCommerceStore(CommerceStore):
    """Return an impossible projection after preserving the real store mutation."""

    def apply_payment_event(
        self,
        merchant_id: str,
        actor_id: str,
        order_id: str,
        attempt_id: str,
        request: PaymentEventApply,
    ) -> OrderView:
        view = super().apply_payment_event(
            merchant_id,
            actor_id,
            order_id,
            attempt_id,
            request,
        )
        return view.model_copy(
            update={"order": view.order.model_copy(update={"state": OrderState.CANCELLED})}
        )


def test_fulfilment_retries_if_store_projection_violates_state_contract(
    routes: RouteHarness,
) -> None:
    store = _StateDriftCommerceStore(routes.db, token_key=TOKEN_KEY, now=lambda: NOW)
    fulfilment = CommerceFulfilment(
        routes.db,
        store=store,
        provider=routes.provider,
        product_map={SKU_ID: "polar-product-one"},
        now=lambda: NOW,
    )
    created = store.create_order(
        MERCHANT,
        "account-alice",
        OrderCreate(idempotency_key="state-drift-order", sku_id=SKU_ID),
    )
    checkout = fulfilment.create_checkout(
        MERCHANT,
        "account-alice",
        created.order.order_id,
        CheckoutCreate(idempotency_key="state-drift-checkout"),
    )
    body, headers = _signed_event(
        {"order_id": created.order.order_id, "attempt_id": checkout.attempt_id},
        event_id="event-state-drift",
    )
    result = fulfilment.receive_webhook(MERCHANT, body, headers)
    assert result.state.value == "retry"
