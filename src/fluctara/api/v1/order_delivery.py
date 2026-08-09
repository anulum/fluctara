# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secure Commerce Delivery API
"""Authenticated paid-asset tickets, range delivery, and purchase export."""

from __future__ import annotations

import base64
import os
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from fluctara.api.v1.deps import get_current_user_id
from fluctara.commerce.delivery import (
    CommerceDelivery,
    DeliveryConflictError,
    DeliveryGoneError,
    DeliveryNotFoundError,
    DeliveryRangeError,
    DeliveryUnavailableError,
)
from fluctara.commerce.store import CommerceStore
from fluctara.config import commerce_asset_root, commerce_token_secret
from fluctara.contracts.commerce_delivery import (
    AssetPassport,
    DeliveryTicketCreate,
    DeliveryTicketIssued,
    PurchaseExportEnvelope,
)
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/order-delivery", tags=["order-delivery"])


def _merchant_id() -> str:
    value = os.environ.get("FLUCTARA_COMMERCE_OWNER_ID", "").strip()
    if not value:
        raise HTTPException(status_code=503, detail="One-time commerce is not configured")
    return value


def _delivery(db: Session = Depends(get_db)) -> CommerceDelivery:
    secret = commerce_token_secret()
    if secret is None or len(secret.encode()) < 32:
        raise HTTPException(
            status_code=503, detail="One-time commerce token custody is not configured"
        )
    return CommerceDelivery(
        db,
        store=CommerceStore(db, token_key=secret.encode()),
        token_key=secret.encode(),
        asset_root=commerce_asset_root(),
    )


UserId = Annotated[str, Depends(get_current_user_id)]
MerchantId = Annotated[str, Depends(_merchant_id)]
Delivery = Annotated[CommerceDelivery, Depends(_delivery)]


def _raise_delivery_error(
    exc: DeliveryNotFoundError
    | DeliveryConflictError
    | DeliveryGoneError
    | DeliveryRangeError
    | DeliveryUnavailableError,
) -> NoReturn:
    if isinstance(exc, DeliveryNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, DeliveryConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if isinstance(exc, DeliveryGoneError):
        raise HTTPException(status_code=410, detail=str(exc)) from None
    if isinstance(exc, DeliveryRangeError):
        raise HTTPException(status_code=416, detail=str(exc)) from None
    raise HTTPException(status_code=503, detail=str(exc)) from None


@router.get("/entitlements/{entitlement_id}/assets", response_model=list[AssetPassport])
def list_entitled_assets(
    entitlement_id: str,
    user_id: UserId,
    merchant_id: MerchantId,
    delivery: Delivery,
) -> tuple[AssetPassport, ...]:
    """List digest passports for one active caller-owned entitlement."""

    try:
        return delivery.list_assets(merchant_id, user_id, entitlement_id)
    except (DeliveryNotFoundError, DeliveryGoneError) as exc:
        _raise_delivery_error(exc)


@router.post("/tickets", response_model=DeliveryTicketIssued, status_code=201)
def issue_delivery_ticket(
    request: DeliveryTicketCreate,
    user_id: UserId,
    merchant_id: MerchantId,
    delivery: Delivery,
) -> DeliveryTicketIssued:
    """Issue an account-bound short-lived ticket for one immutable asset."""

    try:
        return delivery.issue_ticket(merchant_id, user_id, request)
    except (
        DeliveryNotFoundError,
        DeliveryConflictError,
        DeliveryGoneError,
        DeliveryUnavailableError,
    ) as exc:
        _raise_delivery_error(exc)


@router.get("/export", response_model=PurchaseExportEnvelope)
def export_purchases(
    user_id: UserId,
    merchant_id: MerchantId,
    delivery: Delivery,
) -> PurchaseExportEnvelope:
    """Export provider-independent purchase and asset-passport custody."""

    return delivery.purchase_export(merchant_id, user_id)


@router.get("/{delivery_id}")
def download_asset(
    delivery_id: str,
    request: Request,
    delivery_token: Annotated[str, Header(alias="X-Fluctara-Delivery-Token")],
    user_id: UserId,
    merchant_id: MerchantId,
    delivery: Delivery,
) -> StreamingResponse:
    """Stream one verified whole or partial asset and record completed ranges."""

    range_header = request.headers.get("range")
    try:
        item = delivery.open_download(
            merchant_id,
            user_id,
            delivery_id,
            delivery_token,
            range_header,
        )
    except (
        DeliveryNotFoundError,
        DeliveryConflictError,
        DeliveryGoneError,
        DeliveryRangeError,
        DeliveryUnavailableError,
    ) as exc:
        _raise_delivery_error(exc)
    digest_bytes = bytes.fromhex(item.artifact_sha256)
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "Content-Disposition": f'attachment; filename="{item.filename}"',
        "Content-Digest": f"sha-256=:{base64.b64encode(digest_bytes).decode()}:",
        "Content-Length": str(item.length),
        "ETag": f'"{item.artifact_sha256}"',
        "X-Content-Type-Options": "nosniff",
    }
    if range_header is not None:
        headers["Content-Range"] = f"bytes {item.start}-{item.end}/{item.total}"
    return StreamingResponse(
        delivery.iter_bytes(item),
        status_code=206 if range_header is not None else 200,
        media_type=item.media_type,
        headers=headers,
    )
