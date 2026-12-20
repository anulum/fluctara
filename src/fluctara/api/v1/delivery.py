# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivery Receipt API
"""Authenticated owner-scoped delivery and synchronisation evidence routes."""

from __future__ import annotations

import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.config import delivery_db_path
from fluctara.contracts.delivery import MAX_CHANNELS, DeliveryEvent, Identifier
from fluctara.evidence.delivery import (
    DeliveryReceiptStore,
    IdempotencyConflict,
    UnknownDeliveryChannel,
)

router = APIRouter(prefix="/api/v1/delivery", tags=["delivery"])

_store_lock = threading.Lock()
_delivery_store: DeliveryReceiptStore | None = None
_delivery_store_path: str | None = None


class ReceiptCreateRequest(BaseModel):
    """Immutable receipt header supplied by the intervention authority."""

    idempotency_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[^\x00-\x1f\x7f-\x9f]+$",
    )
    ir_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[^\x00-\x1f\x7f-\x9f]+$",
    )
    ir_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    expected_channel_ids: list[Identifier] = Field(min_length=1, max_length=MAX_CHANNELS)

    @model_validator(mode="after")
    def validate_unique_channels(self) -> ReceiptCreateRequest:
        """Reject duplicate expected channel IDs at the HTTP boundary."""
        if len(set(self.expected_channel_ids)) != len(self.expected_channel_ids):
            raise ValueError("expected channel IDs must be unique")
        return self


def get_delivery_store() -> DeliveryReceiptStore:
    """Return the lazy process authority, rotating when its path changes."""
    global _delivery_store, _delivery_store_path
    path = delivery_db_path()
    with _store_lock:
        if _delivery_store is None or _delivery_store_path != path:
            if _delivery_store is not None:
                _delivery_store.close()
            _delivery_store = DeliveryReceiptStore(path)
            _delivery_store_path = path
        return _delivery_store


def reset_delivery_store() -> None:
    """Close the lazy store for isolated application and test lifecycles."""
    global _delivery_store, _delivery_store_path
    with _store_lock:
        if _delivery_store is not None:
            _delivery_store.close()
        _delivery_store = None
        _delivery_store_path = None


def existing_delivery_store() -> DeliveryReceiptStore | None:
    """Return the delivery store when receipts can exist: the live one, or one over its file.

    ``None`` when no store is live for the configured path and ``delivery.db`` does not
    exist there, so a rights job does not create an empty database (since 2026-11-24).
    """
    path = delivery_db_path()
    with _store_lock:
        live = _delivery_store is not None and _delivery_store_path == path
    if not live and not Path(path).is_file():
        return None
    return get_delivery_store()


@router.post("/receipts", status_code=status.HTTP_201_CREATED)
async def create_delivery_receipt(
    request: ReceiptCreateRequest,
    user_id: str = Depends(get_current_user_id),
    store: DeliveryReceiptStore = Depends(get_delivery_store),
) -> Any:
    """Create or idempotently replay one owner-scoped receipt."""
    try:
        return store.create_receipt(
            user_id,
            request.idempotency_key,
            request.ir_id,
            request.ir_digest,
            request.expected_channel_ids,
        )
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/receipts/{receipt_id}/events")
async def append_delivery_event(
    receipt_id: str,
    event: DeliveryEvent,
    user_id: str = Depends(get_current_user_id),
    store: DeliveryReceiptStore = Depends(get_delivery_store),
) -> Any:
    """Append or idempotently replay one validated delivery event."""
    try:
        receipt = store.append_event(user_id, receipt_id, event)
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except UnknownDeliveryChannel as exc:
        raise HTTPException(422, str(exc)) from exc
    if receipt is None:
        raise HTTPException(404, "Delivery receipt not found")
    return receipt


@router.get("/receipts")
async def list_delivery_receipts(
    before_created_at: str | None = Query(None, max_length=64),
    limit: int = Query(100, ge=1, le=200),
    user_id: str = Depends(get_current_user_id),
    store: DeliveryReceiptStore = Depends(get_delivery_store),
) -> Any:
    """List newest receipts for the authenticated owner."""
    return store.list_receipts(
        user_id,
        before_created_at=before_created_at,
        limit=limit,
    )


@router.get("/receipts/{receipt_id}")
async def get_delivery_receipt(
    receipt_id: str,
    user_id: str = Depends(get_current_user_id),
    store: DeliveryReceiptStore = Depends(get_delivery_store),
) -> Any:
    """Return one owned receipt with events and reconciliation."""
    receipt = store.get_receipt(user_id, receipt_id)
    if receipt is None:
        raise HTTPException(404, "Delivery receipt not found")
    return receipt


@router.get("/receipts/{receipt_id}/integrity")
async def verify_delivery_receipt(
    receipt_id: str,
    user_id: str = Depends(get_current_user_id),
    store: DeliveryReceiptStore = Depends(get_delivery_store),
) -> Any:
    """Verify one owned receipt's immutable header and complete event chain."""
    integrity = store.verify_integrity(user_id, receipt_id)
    if integrity is None:
        raise HTTPException(404, "Delivery receipt not found")
    return asdict(integrity)


__all__ = ["existing_delivery_store", "get_delivery_store", "reset_delivery_store", "router"]
