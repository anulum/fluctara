# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Two server processes on one shop
"""Two real server processes change one order, and the money and the access agree afterwards."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from fluctara.commerce.store import CommerceTransitionError
from fluctara.contracts.checkout import JournalState
from fluctara.contracts.commerce import (
    DownloadGrantCreate,
    DownloadGrantRedeem,
    EntitlementState,
    OrderState,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from tests.commerce_shop_support import (
    BUYER,
    MERCHANT,
    PlacedOrder,
    deliver,
    entry,
    open_shop,
    order_view,
    place_order,
    store,
)
from tests.commerce_worker_support import STOPPED, shop_engine, worker


@pytest.fixture
def database(tmp_path: Path) -> str:
    """Address the database file that the server processes of a test share."""
    return sqlite_url_for_path(tmp_path / "shop.db")


@pytest.fixture
def shop(database: str) -> Iterator[Session]:
    """Open the shop on the shared database."""
    engine = shop_engine(database)
    with Session(engine, autoflush=False, expire_on_commit=False) as db:
        db.execute(text("PRAGMA journal_mode=WAL"))
        Base.metadata.create_all(db.connection())
        open_shop(db)
        yield db
    engine.dispose()


def deliver_message(db: Session, placed: PlacedOrder, kind: str) -> str:
    """Take one message of the provider in a server process."""
    return deliver(db, placed, kind).state.value


def redeem(db: Session, secret: str, key: str) -> str:
    """Redeem a download in a server process."""
    request = DownloadGrantRedeem(idempotency_key=f"redeem.{key}.1", secret=secret)
    try:
        store(db).redeem_download_grant(MERCHANT, BUYER, request)
    except CommerceTransitionError as refusal:
        return str(refusal)
    return "redeemed"


def test_a_refund_beside_its_payment_ends_the_access(shop: Session, database: str) -> None:
    """The refund came first and is about to be set aside while the payment is applied."""
    placed = place_order(shop)
    shop.rollback()
    refund = partial(deliver_message, placed=placed, kind="refunded")
    payment = partial(deliver_message, placed=placed, kind="paid")
    setting_aside = "UPDATE commerce_provider_events"
    with worker(database, refund, stop_before=setting_aside) as first:
        first.reaches(STOPPED)
        with worker(database, payment) as second:
            second.asks_or_ends()
            first.go_on()
            assert first.outcome() == JournalState.RETRY.value
            assert second.outcome() == JournalState.PROCESSED.value

    assert entry(shop, placed, "refunded").state == JournalState.PROCESSED.value
    view = order_view(shop, placed)
    assert view.order.state is OrderState.REFUNDED
    assert [access.state for access in view.entitlements] == [EntitlementState.REFUNDED]


def test_a_download_for_one_use_is_given_out_once(shop: Session, database: str) -> None:
    """Two processes read the unused download before either of them writes the use down."""
    placed = place_order(shop)
    deliver(shop, placed, "paid")
    secret = (
        store(shop)
        .issue_download_grant(
            MERCHANT,
            BUYER,
            DownloadGrantCreate(
                idempotency_key="grant.first.1",
                entitlement_id=order_view(shop, placed).entitlements[0].entitlement_id,
                asset_ids=("asset-focus-flac",),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
                max_uses=1,
            ),
        )
        .secret
    )
    shop.rollback()
    redeem_first = partial(redeem, secret=secret, key="first")
    redeem_second = partial(redeem, secret=secret, key="second")
    with worker(database, redeem_first, stop_before="UPDATE commerce_download_grants") as first:
        first.reaches(STOPPED)
        with worker(database, redeem_second) as second:
            second.asks_or_ends()
            first.go_on()
            assert first.outcome() == "redeemed"
            assert second.outcome() == "download grant is not active"
