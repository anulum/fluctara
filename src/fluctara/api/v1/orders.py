# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce API
"""Authenticated order access and operator-only provider-independent mutation."""

from __future__ import annotations

import os
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.commerce.store import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceStore,
    CommerceTransitionError,
)
from fluctara.config import commerce_token_secret
from fluctara.contracts.commerce import (
    ClaimOrder,
    DownloadGrantCreate,
    DownloadGrantIssued,
    DownloadGrantRedeem,
    DownloadGrantRedemption,
    EntitlementRevoke,
    OrderCreate,
    OrderCreated,
    OrderView,
    PaymentAttemptCreate,
    PaymentEventApply,
)
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


def _merchant_id() -> str:
    merchant_id = os.environ.get("FLUCTARA_COMMERCE_OWNER_ID", "").strip()
    if not merchant_id:
        raise HTTPException(status_code=503, detail="One-time commerce is not configured")
    return merchant_id


def _store(db: Session = Depends(get_db)) -> CommerceStore:
    secret = commerce_token_secret()
    if secret is None or len(secret.encode()) < 32:
        raise HTTPException(
            status_code=503, detail="One-time commerce token custody is not configured"
        )
    return CommerceStore(db, token_key=secret.encode())


UserId = Annotated[str, Depends(get_current_user_id)]
OperatorId = Annotated[str, Depends(require_operator)]
MerchantId = Annotated[str, Depends(_merchant_id)]
Store = Annotated[CommerceStore, Depends(_store)]


def _raise_store_error(
    exc: CommerceNotFoundError | CommerceConflictError | CommerceTransitionError,
) -> NoReturn:
    if isinstance(exc, CommerceNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, CommerceConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("", response_model=OrderCreated, status_code=201)
def create_order(
    request: OrderCreate,
    user_id: UserId,
    merchant_id: MerchantId,
    store: Store,
) -> OrderCreated:
    """Create an account-bound one-time order without provider mutation."""

    try:
        return store.create_order(merchant_id, user_id, request)
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.post("/guest", response_model=OrderCreated, status_code=201)
def create_guest_order(
    request: OrderCreate,
    operator_id: OperatorId,
    merchant_id: MerchantId,
    store: Store,
) -> OrderCreated:
    """Create an unbound guest order for the later verified checkout boundary."""

    del operator_id
    try:
        return store.create_order(merchant_id, None, request)
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.post("/claim", response_model=OrderView)
def claim_order(
    request: ClaimOrder,
    user_id: UserId,
    merchant_id: MerchantId,
    store: Store,
) -> OrderView:
    """Bind a guest or gift claim secret to the authenticated account once."""

    try:
        return store.claim_order(merchant_id, user_id, request)
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.get("", response_model=list[OrderView])
def list_orders(user_id: UserId, merchant_id: MerchantId, store: Store) -> list[OrderView]:
    """List orders purchased or claimed by the authenticated account."""

    return list(store.list_orders(merchant_id, user_id))


@router.post("/grants", response_model=DownloadGrantIssued, status_code=201)
def issue_download_grant(
    request: DownloadGrantCreate,
    user_id: UserId,
    merchant_id: MerchantId,
    store: Store,
) -> DownloadGrantIssued:
    """Issue a short bounded asset allowlist for active one-time access."""

    try:
        return store.issue_download_grant(merchant_id, user_id, request)
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.post("/grants/redeem", response_model=DownloadGrantRedemption)
def redeem_download_grant(
    request: DownloadGrantRedeem,
    user_id: UserId,
    merchant_id: MerchantId,
    store: Store,
) -> DownloadGrantRedemption:
    """Authorise asset identities without returning bytes or a delivery URL."""

    try:
        return store.redeem_download_grant(merchant_id, user_id, request)
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.post("/entitlements/{entitlement_id}/revoke", response_model=OrderView)
def revoke_entitlement(
    entitlement_id: str,
    request: EntitlementRevoke,
    operator_id: OperatorId,
    merchant_id: MerchantId,
    store: Store,
) -> OrderView:
    """Revoke one-time access without changing a subscription entitlement."""

    try:
        return store.revoke_entitlement(merchant_id, operator_id, entitlement_id, request)
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.post("/{order_id}/payment-attempts", response_model=OrderView, status_code=201)
def create_payment_attempt(
    order_id: str,
    request: PaymentAttemptCreate,
    operator_id: OperatorId,
    merchant_id: MerchantId,
    store: Store,
) -> OrderView:
    """Open a provider-independent attempt under operator control."""

    try:
        return store.create_payment_attempt(merchant_id, operator_id, order_id, request)
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.post(
    "/{order_id}/payment-attempts/{attempt_id}/events",
    response_model=OrderView,
)
def apply_payment_event(
    order_id: str,
    attempt_id: str,
    request: PaymentEventApply,
    operator_id: OperatorId,
    merchant_id: MerchantId,
    store: Store,
) -> OrderView:
    """Apply an event only after the future provider boundary verifies it."""

    try:
        return store.apply_payment_event(
            merchant_id,
            operator_id,
            order_id,
            attempt_id,
            request,
        )
    except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
        _raise_store_error(exc)


@router.get("/{order_id}", response_model=OrderView)
def get_order(
    order_id: str,
    user_id: UserId,
    merchant_id: MerchantId,
    store: Store,
) -> OrderView:
    """Read one order through an indistinguishable owner-scope boundary."""

    try:
        return store.get_order(merchant_id, user_id, order_id)
    except CommerceNotFoundError as exc:
        _raise_store_error(exc)
