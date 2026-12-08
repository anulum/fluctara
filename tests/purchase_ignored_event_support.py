# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unrelated purchase-event observation
"""Observe real purchase custody, entitlements and mail around an unrelated account event."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from sqlalchemy import select

from fluctara.contracts.checkout import ProviderEvent
from fluctara.contracts.commerce import OrderCreate
from fluctara.db.models import (
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    CommercePurchaseAssetRecord,
    ProgrammeSkuRecord,
)

if TYPE_CHECKING:
    from tests.unit.test_purchase_access import PurchaseHarness


def assert_nonpurchase_event_ignored(
    harness: PurchaseHarness,
    operation: Callable[[str, ProviderEvent], None],
    event: ProviderEvent,
) -> None:
    """Keep an activated guest purchase intact when handling an actual separate account order."""
    existing = harness.db.query(CommercePurchaseAccessRecord).one()
    sku = harness.db.query(ProgrammeSkuRecord).one()
    account_order = harness.store.create_order(
        existing.merchant_id,
        "unrelated-account",
        OrderCreate(idempotency_key="account-order", sku_id=sku.sku_id),
    )
    tables = [
        CommercePurchaseAccessRecord.__table__,
        CommercePurchaseAssetRecord.__table__,
        CommerceEntitlementRecord.__table__,
    ]
    before = [harness.db.execute(select(table)).all() for table in tables]
    mail_before = harness.mail.list_outbox()
    operation(
        existing.merchant_id,
        event.model_copy(update={"order_id": account_order.order.order_id}),
    )
    harness.db.expire_all()
    after = [harness.db.execute(select(table)).all() for table in tables]
    assert after == before, "Unrelated account event changed guest purchase custody or entitlement"
    assert harness.mail.list_outbox() == mail_before, "Unrelated account event changed access mail"
