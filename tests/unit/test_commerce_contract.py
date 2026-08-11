# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Contract Tests
"""Wire strictness, semantic validation, canonical hashing, and schema tests."""

from __future__ import annotations

import importlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.commerce import (
    CommerceEvent,
    DownloadGrant,
    DownloadGrantCreate,
    Entitlement,
    EntitlementState,
    GiftState,
    GrantState,
    Order,
    OrderState,
    OrderView,
    PaymentEventApply,
    canonical_commerce_json,
    commerce_digest,
)

SCHEMA = Path("schemas/fluctara.commerce-order.v1.schema.json")
NOW = datetime(2026, 8, 8, 20, 0, tzinfo=UTC)


def _view() -> OrderView:
    order = Order(
        order_id="order-one",
        merchant_id="merchant-main",
        purchaser_user_id="alice",
        sku_id="sku-focus-chf",
        programme_id="programme-focus",
        programme_version="1.0.0",
        currency="CHF",
        unit_amount_minor=4900,
        state=OrderState.FULFILLED,
        gift_state=GiftState.NOT_GIFT,
        revision=3,
        created_at=NOW,
        updated_at=NOW,
    )
    entitlement = Entitlement(
        entitlement_id="entitlement-one",
        order_id=order.order_id,
        subject_user_id="alice",
        programme_id=order.programme_id,
        programme_version=order.programme_version,
        state=EntitlementState.ACTIVE,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
    )
    grant = DownloadGrant(
        grant_id="grant-one",
        entitlement_id=entitlement.entitlement_id,
        subject_user_id="alice",
        asset_ids=("asset-focus-flac",),
        secret_sha256="a" * 64,
        state=GrantState.ACTIVE,
        max_uses=1,
        used_count=0,
        expires_at=NOW + timedelta(hours=1),
        created_at=NOW,
        updated_at=NOW,
    )
    event = CommerceEvent(
        sequence=1,
        event_id="event-one",
        merchant_id="merchant-main",
        actor_id="alice",
        action="order.create",
        order_id=order.order_id,
        reason_code="order.created",
        occurred_at=NOW,
        previous_event_sha256=None,
        event_sha256="b" * 64,
    )
    return OrderView(
        order=order,
        payment_attempts=(),
        entitlements=(entitlement,),
        grants=(grant,),
        events=(event,),
    )


def test_order_view_validates_against_draft_2020_12_schema() -> None:
    schema = cast(dict[str, Any], json.loads(SCHEMA.read_text(encoding="utf-8")))
    validator_type = cast(Any, importlib.import_module("jsonschema")).Draft202012Validator
    validator_type.check_schema(schema)
    validator_type(schema, format_checker=validator_type.FORMAT_CHECKER).validate(
        _view().model_dump(mode="json", by_alias=True)
    )


def test_canonical_hash_is_order_independent_and_rejects_unknown_objects() -> None:
    left = {"order": "Šum", "revision": 2}
    right = {"revision": 2, "order": "Šum"}
    assert canonical_commerce_json(left) == canonical_commerce_json(right)
    assert commerce_digest(left) == commerce_digest(right)
    assert "order-one" in canonical_commerce_json({"view": _view()})
    assert canonical_commerce_json({"when": NOW}) == '{"when":"2026-08-08T20:00:00+00:00"}'
    with pytest.raises(TypeError, match="unsupported canonical"):
        canonical_commerce_json({"bad": object()})


def test_payment_events_require_absolute_time_and_cannot_recreate_attempt() -> None:
    payload = {
        "event_id": "provider-event-one",
        "provider_sequence": 1,
        "target": "created",
        "occurred_at": NOW,
        "reason_code": "provider.created",
    }
    with pytest.raises(ValidationError, match="cannot target created"):
        PaymentEventApply.model_validate(payload)
    payload["target"] = "pending"
    payload["occurred_at"] = datetime(2026, 8, 8, 20, 0)
    with pytest.raises(ValidationError, match="UTC offset"):
        PaymentEventApply.model_validate(payload)


def test_grant_contract_enforces_sorted_exact_assets_and_absolute_expiry() -> None:
    payload = {
        "idempotency_key": "grant.contract.1",
        "entitlement_id": "entitlement-one",
        "asset_ids": ["asset-b", "asset-a"],
        "expires_at": NOW + timedelta(hours=1),
        "max_uses": 1,
    }
    with pytest.raises(ValidationError, match="unique and ascending"):
        DownloadGrantCreate.model_validate(payload)
    payload["asset_ids"] = ["asset-a"]
    payload["expires_at"] = datetime(2026, 8, 8, 20, 0)
    with pytest.raises(ValidationError, match="UTC offset"):
        DownloadGrantCreate.model_validate(payload)


def test_contracts_reject_unknown_fields_and_naive_snapshot_times() -> None:
    payload = _view().order.model_dump(mode="json", by_alias=True)
    payload["provider_product_id"] = "prod_forbidden"
    with pytest.raises(ValidationError, match="Extra inputs"):
        Order.model_validate(payload)
    payload.pop("provider_product_id")
    payload["created_at"] = datetime(2026, 8, 8, 20, 0)
    with pytest.raises(ValidationError, match="UTC offset"):
        Order.model_validate(payload)
