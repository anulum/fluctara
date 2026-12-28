# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Checkout API
"""Polar checkout, signed fulfilment, and operator recovery routes."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.commerce_unavailable import (
    CHECKOUT_UNAVAILABLE,
    commerce_merchant_id,
    commerce_token_key,
    unavailable,
)
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.commerce.fulfilment import CommerceFulfilment
from fluctara.commerce.provider import (
    CheckoutEnvironment,
    CommerceProvider,
    CommerceProviderError,
    PolarProvider,
)
from fluctara.commerce.purchase_access import PurchaseAccessService
from fluctara.commerce.store import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceStore,
    CommerceTransitionError,
)
from fluctara.config import (
    commerce_checkout_environment,
    commerce_checkout_return_url,
    commerce_checkout_success_url,
    commerce_polar_access_token,
    commerce_polar_product_map,
    commerce_polar_webhook_secret,
)
from fluctara.contracts.checkout import (
    CheckoutCreate,
    CheckoutSession,
    EventJournalEntry,
    RecoveryRequest,
    RecoveryResult,
    WebhookResult,
)
from fluctara.db.deps import Session, get_db

from .purchase_access import _purchase_access

router = APIRouter(prefix="/api/v1/order-checkout", tags=["order-checkout"])


def _merchant_id() -> str:
    """Return the configured merchant id; a missing one is a caller-safe 503."""
    return commerce_merchant_id(surface="order checkout")


def payment_provider() -> CommerceProvider:
    """Build the checkout provider; missing or invalid settings are a caller-safe 503."""
    token = commerce_polar_access_token()
    secret = commerce_polar_webhook_secret()
    if not token or not secret:
        raise unavailable(
            CHECKOUT_UNAVAILABLE, "provider checkout is not configured", surface="order checkout"
        )
    try:
        return PolarProvider(
            access_token=token,
            webhook_secret=secret,
            success_url=commerce_checkout_success_url(),
            return_url=commerce_checkout_return_url(),
            environment=CheckoutEnvironment(commerce_checkout_environment()),
        )
    except CommerceProviderError as exc:
        raise unavailable(CHECKOUT_UNAVAILABLE, exc, surface="order checkout") from exc


def _fulfilment(
    db: Session = Depends(get_db),
    provider: CommerceProvider = Depends(payment_provider),
    purchase_access: PurchaseAccessService = Depends(_purchase_access),
) -> CommerceFulfilment:
    """Assemble checkout fulfilment; missing custody or product mapping is a caller-safe 503."""
    key = commerce_token_key(surface="order checkout")
    try:
        products = commerce_polar_product_map()
    except RuntimeError as exc:
        raise unavailable(CHECKOUT_UNAVAILABLE, exc, surface="order checkout") from exc
    return CommerceFulfilment(
        db,
        store=CommerceStore(db, token_key=key),
        provider=provider,
        product_map=products,
        purchase_access=purchase_access,
    )


def open_fulfilment(db: Session) -> CommerceFulfilment:
    """Assemble the configured fulfilment outside a request, for the background recovery.

    Parameters
    ----------
    db : Session
        Main database.

    Returns
    -------
    CommerceFulfilment
        Fulfilment with the configured payment provider and purchase access.
    """
    store = CommerceStore(db, token_key=commerce_token_key(surface="order checkout"))
    return _fulfilment(db, payment_provider(), _purchase_access(db, store))


UserId = Annotated[str, Depends(get_current_user_id)]
OperatorId = Annotated[str, Depends(require_operator)]
MerchantId = Annotated[str, Depends(_merchant_id)]
Fulfilment = Annotated[CommerceFulfilment, Depends(_fulfilment)]


def _raise_domain_error(
    exc: CommerceNotFoundError | CommerceConflictError | CommerceTransitionError,
) -> NoReturn:
    if isinstance(exc, CommerceNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, CommerceConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/webhooks/polar", response_model=WebhookResult)
async def polar_webhook(
    request: Request,
    merchant_id: MerchantId,
    fulfilment: Fulfilment,
) -> WebhookResult:
    """Verify and journal one Polar delivery before any entitlement mutation."""
    payload = await request.body()
    try:
        return await run_in_threadpool(
            fulfilment.receive_webhook, merchant_id, payload, request.headers
        )
    except CommerceProviderError as exc:
        raise HTTPException(status_code=400, detail="Invalid provider webhook") from exc
    except (CommerceNotFoundError, CommerceConflictError, CommerceTransitionError) as exc:
        _raise_domain_error(exc)


@router.get("/operations/events", response_model=list[EventJournalEntry])
def list_provider_events(
    operator_id: OperatorId,
    merchant_id: MerchantId,
    fulfilment: Fulfilment,
    limit: int = Query(default=50, ge=1, le=200),
) -> tuple[EventJournalEntry, ...]:
    """List PII-minimised provider-event recovery state for operators."""
    del operator_id
    return fulfilment.journal(merchant_id, limit)


@router.post("/operations/recover", response_model=RecoveryResult)
def recover_provider_events(
    request: RecoveryRequest,
    operator_id: OperatorId,
    merchant_id: MerchantId,
    fulfilment: Fulfilment,
) -> RecoveryResult:
    """Retry pending deliveries and reconcile dead letters from Polar."""
    del operator_id
    return fulfilment.recover(merchant_id, request.limit)


@router.post("/{order_id}", response_model=CheckoutSession, status_code=201)
def create_checkout(
    order_id: str,
    request: CheckoutCreate,
    user_id: UserId,
    merchant_id: MerchantId,
    fulfilment: Fulfilment,
) -> CheckoutSession:
    """Create a Polar checkout for an existing caller-owned order."""
    try:
        return fulfilment.create_checkout(merchant_id, user_id, order_id, request)
    except CommerceProviderError as exc:
        raise unavailable(CHECKOUT_UNAVAILABLE, exc, surface="order checkout") from exc
    except (CommerceNotFoundError, CommerceConflictError, CommerceTransitionError) as exc:
        _raise_domain_error(exc)


@router.get("/{checkout_id}", response_model=CheckoutSession)
def get_checkout(
    checkout_id: str,
    user_id: UserId,
    merchant_id: MerchantId,
    fulfilment: Fulfilment,
) -> CheckoutSession:
    """Read checkout status; this informational route never grants access."""
    try:
        return fulfilment.get_checkout(merchant_id, user_id, checkout_id)
    except CommerceNotFoundError as exc:
        _raise_domain_error(exc)
