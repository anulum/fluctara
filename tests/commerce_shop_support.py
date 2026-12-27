# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A shop with real orders for fulfilment tests
"""Sell one programme from a real database and deliver the provider's signed messages about it.

The fulfilment under test reads the messages with its real signature check and asks for the
present state of an order over HTTP. A local server gives that answer.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from standardwebhooks import Webhook

from fluctara.commerce.fulfilment import CommerceFulfilment
from fluctara.commerce.provider import PolarProvider
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.checkout import WebhookResult
from fluctara.contracts.commerce import (
    OrderCreate,
    OrderView,
    PaymentAttemptCreate,
    PaymentEventApply,
    PaymentState,
)
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.db import engine as db_engine
from fluctara.db.models import (
    CommerceProviderEventRecord,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)

MERCHANT = "merchant-main"
BUYER = "alice"
PRICE = 4900
#: When the payment of every order happened; its refund follows a second later.
PAID_AT = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)

_SKU = "sku-focus-chf"
_PRODUCT = "polar-product-focus"
_SECRET = "whsec_" + base64.b64encode(b"commerce-shop-secret-material!!!").decode()
_TOKEN_KEY = b"commerce-shop-token-key-32-bytes"


@dataclass(frozen=True)
class PlacedOrder:
    """One order with an open payment attempt.

    Attributes
    ----------
    order_id : str
        Order of the shop.
    attempt_id : str
        Attempt that the provider's messages name.
    """

    order_id: str
    attempt_id: str


def open_shop(db: Session) -> None:
    """Offer the one programme that the orders of a test buy."""
    created = PAID_AT - timedelta(days=1)
    sku = ProgrammeSku(
        sku_id=_SKU,
        programme_id="programme-focus",
        version="1.0.0",
        currency="CHF",
        unit_amount_minor=PRICE,
        tax_behaviour=TaxBehaviour.INCLUSIVE,
        created_at=created,
    )
    asset = ProgrammeAsset(
        asset_id="asset-focus-flac",
        programme_id=sku.programme_id,
        version=sku.version,
        role=AssetRole.SOURCE_MASTER,
        artifact_sha256=hashlib.sha256(b"commerce-shop-asset").hexdigest(),
        media_type="audio/flac",
        byte_length=1024,
        created_at=created,
    )
    db.add_all(
        [
            ProgrammeSkuRecord(
                owner_id=MERCHANT,
                sku_id=sku.sku_id,
                programme_id=sku.programme_id,
                version=sku.version,
                sku_json=sku.model_dump_json(),
                created_at=created,
            ),
            ProgrammeVersionStateRecord(
                owner_id=MERCHANT,
                programme_id=sku.programme_id,
                version=sku.version,
                state_revision=1,
                lifecycle="active",
                reason="on sale",
                changed_at=created,
            ),
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id=asset.asset_id,
                programme_id=asset.programme_id,
                version=asset.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=asset.artifact_sha256,
                created_at=created,
            ),
        ]
    )
    db.commit()


def store(db: Session) -> CommerceStore:
    """Return the real order store of the shop."""
    return CommerceStore(db, token_key=_TOKEN_KEY)


def place_order(db: Session, name: str = "first") -> PlacedOrder:
    """Order the programme and open its checkout, which the buyer has not paid yet.

    Parameters
    ----------
    db : Session
        Database of the shop.
    name : str
        Distinguishes the orders of one test.
    """
    orders = store(db)
    order = orders.create_order(
        MERCHANT, BUYER, OrderCreate(idempotency_key=f"order.{name}.1", sku_id=_SKU)
    ).order
    placed = PlacedOrder(order.order_id, f"attempt-{name}")
    orders.create_payment_attempt(
        MERCHANT,
        BUYER,
        placed.order_id,
        PaymentAttemptCreate(idempotency_key=f"attempt.{name}.1", attempt_id=placed.attempt_id),
    )
    orders.apply_payment_event(
        MERCHANT,
        "provider:polar:sandbox",
        placed.order_id,
        placed.attempt_id,
        PaymentEventApply(
            event_id=f"checkout-{placed.order_id}",
            provider_sequence=1,
            target=PaymentState.PENDING,
            occurred_at=PAID_AT - timedelta(minutes=1),
            reason_code="provider.checkout_created",
        ),
    )
    return placed


def provider_order(placed: PlacedOrder, *, refunded: int = 0) -> dict[str, object]:
    """Return an order as the provider shows it, with the amount that went back."""
    return {
        "id": f"polar-{placed.order_id}",
        "status": {0: "paid", PRICE: "refunded"}.get(refunded, "partially_refunded"),
        "paid": True,
        "currency": "chf",
        "subtotal_amount": PRICE - 350,
        "tax_amount": 350,
        "total_amount": PRICE,
        "refunded_amount": refunded,
        "invoice_number": "INV-1",
        "is_invoice_generated": True,
        "checkout_id": f"polar-checkout-{placed.order_id}",
        "product_id": _PRODUCT,
        "modified_at": (PAID_AT + timedelta(minutes=1)).isoformat(),
        "metadata": {
            "fluctara_order_id": placed.order_id,
            "fluctara_attempt_id": placed.attempt_id,
        },
    }


def deliver(db: Session, placed: PlacedOrder, kind: str, *, refunded: int = PRICE) -> WebhookResult:
    """Deliver one signed message of the provider, as its webhook does.

    Parameters
    ----------
    db : Session
        Database of the server that gets the message.
    placed : PlacedOrder
        Order that the message is about.
    kind : str
        ``paid`` or ``refunded``.
    refunded : int
        Amount that went back, for a refund.
    """
    is_refund = kind == "refunded"
    message = {
        "id": f"evt-{kind}-{placed.order_id}",
        "type": f"order.{kind}",
        "timestamp": (PAID_AT + timedelta(seconds=int(is_refund))).isoformat(),
        "data": provider_order(placed, refunded=refunded if is_refund else 0),
    }
    body = json.dumps(message, sort_keys=True)
    sent = datetime.now(UTC)
    headers = {
        "webhook-id": f"msg-{message['id']}",
        "webhook-timestamp": str(int(sent.timestamp())),
        "webhook-signature": Webhook(_SECRET).sign(f"msg-{message['id']}", sent, body),
    }
    return fulfilment(db).receive_webhook(MERCHANT, body.encode(), headers)


def fulfilment(
    db: Session,
    provider_address: str = "http://127.0.0.1:9",
    now: Callable[[], datetime] | None = None,
) -> CommerceFulfilment:
    """Return the real fulfilment, whose questions go to the provider at an address.

    Nothing answers at the usual address. ``now`` is the clock of the fulfilment.
    """
    return CommerceFulfilment(
        db,
        store=store(db),
        provider=PolarProvider(
            access_token="shop-token",
            webhook_secret=_SECRET,
            success_url="https://fluctara.com/purchase/confirmation",
            return_url="https://fluctara.com/programmes",
            client=httpx.Client(transport=_LocalProvider(provider_address)),
        ),
        product_map={_SKU: _PRODUCT},
        now=now,
    )


def refuse(engine: Engine, operation: str) -> None:
    """Let the database refuse one kind of write, as a damaged or full one does."""
    with engine.begin() as connection:
        connection.exec_driver_sql(
            f"CREATE TRIGGER refusal BEFORE {operation} BEGIN SELECT RAISE(ABORT, 'refused'); END"
        )


def accept(engine: Engine) -> None:
    """Let the database take every write again."""
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER refusal")


@contextmanager
def configured_shop(database: str, **settings: str) -> Iterator[None]:
    """Give this process the settings of the shop and a main database of its own.

    Parameters
    ----------
    database : str
        Address of the main database.
    settings : str
        Settings that differ from those of a complete shop.
    """
    chosen = {
        "FLUCTARA_DB_URL": database,
        "FLUCTARA_COMMERCE_OWNER_ID": MERCHANT,
        "FLUCTARA_COMMERCE_TOKEN_SECRET": _TOKEN_KEY.decode(),
        "FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN": "shop-token",
        "FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET": _SECRET,
        "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON": json.dumps({_SKU: _PRODUCT}),
        # A question to the real provider would end here.
        "HTTPS_PROXY": "http://127.0.0.1:9",
        **settings,
    }
    before = {name: os.environ.get(name) for name in chosen}
    kept = db_engine._engine, db_engine._SessionLocal
    os.environ.update(chosen)
    db_engine._engine = db_engine._SessionLocal = None
    try:
        yield
    finally:
        if db_engine._engine is not None:
            db_engine._engine.dispose()
        db_engine._engine, db_engine._SessionLocal = kept
        for name, value in before.items():
            os.environ.pop(name)
            if value is not None:
                os.environ[name] = value


def entry(db: Session, placed: PlacedOrder, kind: str) -> CommerceProviderEventRecord:
    """Read the present journal entry of a message."""
    db.expire_all()
    return (
        db.query(CommerceProviderEventRecord)
        .filter_by(event_id=f"evt-{kind}-{placed.order_id}")
        .one()
    )


def order_view(db: Session, placed: PlacedOrder) -> OrderView:
    """Read an order as its buyer sees it."""
    db.expire_all()
    return store(db).get_order(MERCHANT, BUYER, placed.order_id)


class _LocalProvider(httpx.BaseTransport):
    """Send the requests for the provider's fixed HTTPS address to a local server."""

    def __init__(self, address: str) -> None:
        self._address = httpx.URL(address)
        self._http = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request.url = request.url.copy_with(
            scheme=self._address.scheme, host=self._address.host, port=self._address.port
        )
        return self._http.handle_request(request)


@contextmanager
def provider_orders(answer: Callable[[], Mapping[str, object] | None]) -> Iterator[str]:
    """Serve the present state of an order and yield the address of the provider.

    Parameters
    ----------
    answer : Callable[[], Mapping[str, object] | None]
        Called for every question. ``None`` is an outage of the provider.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            order = answer()
            payload = json.dumps(order or {"error": "ServerError"}).encode()
            self.send_response(503 if order is None else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
