# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Passwordless Purchase API
"""Guest checkout, access recovery, vault session, and private download routes."""

from __future__ import annotations

import base64
import secrets
from typing import Annotated, Literal, NoReturn
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import RedirectResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.commerce_unavailable import (
    CHECKOUT_UNAVAILABLE,
    DELIVERY_UNAVAILABLE,
    commerce_merchant_id,
    commerce_token_key,
    unavailable,
)
from fluctara.api.v1.deps import get_current_user_id
from fluctara.commerce.fulfilment import CommerceFulfilment
from fluctara.commerce.object_storage import (
    ObjectStorageError,
    ObjectStorageSettings,
    PrivateObjectDelivery,
)
from fluctara.commerce.protected_file_delivery import ProtectedFileDelivery
from fluctara.commerce.provider import (
    CheckoutEnvironment,
    CommerceProvider,
    CommerceProviderError,
    PolarProvider,
)
from fluctara.commerce.purchase_access import (
    PurchaseAccessConflict,
    PurchaseAccessError,
    PurchaseAccessGone,
    PurchaseAccessNotFound,
    PurchaseAccessRangeError,
    PurchaseAccessService,
    PurchaseAccessUnavailable,
)
from fluctara.commerce.purchase_policy import has_current_contract
from fluctara.commerce.store import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceStore,
    CommerceTransitionError,
)
from fluctara.config import (
    commerce_asset_root,
    commerce_checkout_environment,
    commerce_checkout_return_url,
    commerce_checkout_success_url,
    commerce_delivery_assets_map,
    commerce_object_storage_config,
    commerce_polar_access_token,
    commerce_polar_product_map,
    commerce_polar_webhook_secret,
    commerce_purchase_access_url,
    commerce_purchase_download_url,
)
from fluctara.contracts.checkout import CheckoutCreate
from fluctara.contracts.commerce import OrderCreate, OrderView
from fluctara.contracts.purchase_access import (
    PublicPurchaseCheckout,
    PublicPurchaseCreate,
    PurchaseAccessExchange,
    PurchaseClaimRequest,
    PurchaseDownloadAuthorization,
    PurchaseRecoveryAccepted,
    PurchaseRecoveryRequest,
    PurchaseSession,
)
from fluctara.db.deps import Session, get_db
from fluctara.mail.provider import get_mail_service, get_mail_store

router = APIRouter(prefix="/api/v1/public-purchases", tags=["public-purchases"])
_PUBLIC_FORM_FIELDS = frozenset(
    {
        "sku_id",
        "email",
        "locale",
        "terms_version",
        "media_licence_version",
        "statutory_rights_notice_version",
        "immediate_digital_delivery_requested",
        "statutory_rights_notice_acknowledged",
    }
)
_MAX_PUBLIC_FORM_BYTES = 4_096


def _merchant_id() -> str:
    """Return the configured merchant id; a missing one is a caller-safe 503."""
    return commerce_merchant_id(surface="purchase access")


def _store(db: Session = Depends(get_db)) -> CommerceStore:
    """Open the commerce store; missing token custody is a caller-safe 503."""
    return CommerceStore(db, token_key=commerce_token_key(surface="purchase access"))


def _object_storage_settings(config: dict[str, str | int]) -> ObjectStorageSettings:
    """Build typed object-storage settings from the complete configuration mapping.

    Parameters
    ----------
    config : dict of str to str or int
        The mapping :func:`fluctara.config.commerce_object_storage_config` returns.

    Returns
    -------
    ObjectStorageSettings
        Validated settings; invalid values raise ``ValueError`` in their own checks.
    """
    return ObjectStorageSettings(
        endpoint_url=str(config["endpoint_url"]),
        region=str(config["region"]),
        bucket=str(config["bucket"]),
        prefix=str(config["prefix"]),
        access_key=str(config["access_key"]),
        secret_key=str(config["secret_key"]),
        authorization_seconds=int(config["authorization_seconds"]),
    )


def _purchase_access(
    db: Session = Depends(get_db),
    store: CommerceStore = Depends(_store),
) -> PurchaseAccessService:
    """Assemble purchase access; unusable custody or delivery settings are a caller-safe 503."""
    key = commerce_token_key(surface="purchase access")
    try:
        storage_config = commerce_object_storage_config()
        object_delivery = (
            None
            if storage_config is None
            else PrivateObjectDelivery(_object_storage_settings(storage_config))
        )
    except (RuntimeError, ValueError) as exc:
        raise unavailable(DELIVERY_UNAVAILABLE, exc, surface="purchase access") from exc
    asset_root = commerce_asset_root()
    if object_delivery is not None and asset_root is not None:
        raise unavailable(
            DELIVERY_UNAVAILABLE,
            "private purchase delivery must select one custody backend",
            surface="purchase access",
        )
    file_delivery = (
        None
        if asset_root is None
        else ProtectedFileDelivery(
            root=asset_root,
            token_key=key,
            download_base_url=commerce_purchase_download_url(),
        )
    )
    return PurchaseAccessService(
        db,
        store=store,
        token_key=key,
        mail_store=get_mail_store(),
        mail_service=get_mail_service(),
        access_base_url=commerce_purchase_access_url(),
        object_delivery=object_delivery,
        file_delivery=file_delivery,
    )


def payment_provider() -> CommerceProvider:
    """Build the checkout provider; missing or invalid settings are a caller-safe 503."""
    token = commerce_polar_access_token()
    secret = commerce_polar_webhook_secret()
    if not token or not secret:
        raise unavailable(
            CHECKOUT_UNAVAILABLE, "provider checkout is not configured", surface="purchase access"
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
        raise unavailable(CHECKOUT_UNAVAILABLE, exc, surface="purchase access") from exc


def _fulfilment(
    db: Session = Depends(get_db),
    store: CommerceStore = Depends(_store),
    provider: CommerceProvider = Depends(payment_provider),
    purchase_access: PurchaseAccessService = Depends(_purchase_access),
) -> CommerceFulfilment:
    """Assemble checkout fulfilment; an invalid product mapping is a caller-safe 503."""
    try:
        products = commerce_polar_product_map()
    except RuntimeError as exc:
        raise unavailable(CHECKOUT_UNAVAILABLE, exc, surface="purchase access") from exc
    return CommerceFulfilment(
        db,
        store=store,
        provider=provider,
        product_map=products,
        purchase_access=purchase_access,
    )


MerchantId = Annotated[str, Depends(_merchant_id)]
Store = Annotated[CommerceStore, Depends(_store)]
Access = Annotated[PurchaseAccessService, Depends(_purchase_access)]
Fulfilment = Annotated[CommerceFulfilment, Depends(_fulfilment)]
UserId = Annotated[str, Depends(get_current_user_id)]
SessionToken = Annotated[
    str,
    Header(alias="X-Fluctara-Purchase-Session", min_length=32, max_length=256),
]


def _reported_environment() -> Literal["sandbox", "production"]:
    """Return the configured checkout environment as the contract's literal.

    The configuration already refuses any value other than the two known ones.
    """
    if CheckoutEnvironment(commerce_checkout_environment()) is CheckoutEnvironment.PRODUCTION:
        return "production"
    return "sandbox"


def _raise_error(exc: Exception) -> NoReturn:
    if isinstance(exc, (PurchaseAccessNotFound, CommerceNotFoundError)):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, PurchaseAccessGone):
        raise HTTPException(status_code=410, detail=str(exc)) from None
    if isinstance(exc, PurchaseAccessRangeError):
        raise HTTPException(status_code=416, detail=str(exc)) from None
    if isinstance(exc, (PurchaseAccessConflict, CommerceConflictError)):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if isinstance(exc, CommerceTransitionError):
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if isinstance(exc, CommerceProviderError):
        raise unavailable(CHECKOUT_UNAVAILABLE, exc, surface="purchase access") from None
    if isinstance(exc, (PurchaseAccessUnavailable, ObjectStorageError)):
        raise unavailable(DELIVERY_UNAVAILABLE, exc, surface="purchase access") from None
    if isinstance(exc, PurchaseAccessError):
        raise HTTPException(status_code=400, detail=str(exc)) from None
    raise exc


def _one_form_value(values: dict[str, list[str]], name: str) -> str:
    field = values.get(name)
    if field is None or len(field) != 1:
        raise ValueError(f"{name} must occur exactly once")
    return field[0]


async def _public_purchase_form(request: Request) -> PublicPurchaseCreate:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    origin = request.headers.get("origin")
    body = await request.body()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(status_code=415, detail="Purchase form encoding is unsupported")
    if origin not in {None, "https://fluctara.com"}:
        raise HTTPException(status_code=403, detail="Purchase form origin is not allowed")
    if len(body) > _MAX_PUBLIC_FORM_BYTES:
        raise HTTPException(status_code=413, detail="Purchase form is too large")
    try:
        values = parse_qs(
            body.decode("utf-8", errors="strict"),
            keep_blank_values=True,
            strict_parsing=True,
        )
        if set(values) != _PUBLIC_FORM_FIELDS:
            raise ValueError("purchase form fields do not match the reviewed contract")
        if (
            _one_form_value(values, "immediate_digital_delivery_requested") != "true"
            or _one_form_value(values, "statutory_rights_notice_acknowledged") != "true"
        ):
            raise ValueError("purchase form acknowledgements must be true")
        return PublicPurchaseCreate(
            idempotency_key=f"web-{secrets.token_hex(24)}",
            sku_id=_one_form_value(values, "sku_id"),
            email=_one_form_value(values, "email"),
            locale=_one_form_value(values, "locale"),
            terms_version=_one_form_value(values, "terms_version"),
            media_licence_version=_one_form_value(values, "media_licence_version"),
            statutory_rights_notice_version=_one_form_value(
                values, "statutory_rights_notice_version"
            ),
            immediate_digital_delivery_requested=True,
            statutory_rights_notice_acknowledged=True,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Purchase form is invalid") from exc


@router.post("", response_model=PublicPurchaseCheckout, status_code=status.HTTP_201_CREATED)
def create_public_purchase(
    request: PublicPurchaseCreate,
    merchant_id: MerchantId,
    store: Store,
    access: Access,
    fulfilment: Fulfilment,
) -> PublicPurchaseCheckout:
    """Create a guest order and redirectable checkout without an app account."""

    if not access.delivery_configured:
        raise unavailable(
            DELIVERY_UNAVAILABLE,
            "private purchase delivery is not configured",
            surface="purchase access",
        )
    if not has_current_contract(request):
        raise HTTPException(
            status_code=409, detail="Purchase terms have changed; review them again"
        )
    try:
        created = store.create_order(
            merchant_id,
            None,
            OrderCreate(idempotency_key=request.idempotency_key, sku_id=request.sku_id),
        )
        assets = access.resolve_assets(merchant_id, created, commerce_delivery_assets_map())
        purchase_id = access.prepare(merchant_id, created, request, assets)
        checkout = fulfilment.create_guest_checkout(
            merchant_id,
            purchase_id,
            created.order,
            request.email,
            CheckoutCreate(idempotency_key=request.idempotency_key),
        )
        access.bind_checkout(merchant_id, purchase_id, checkout.checkout_id)
        return PublicPurchaseCheckout(
            purchase_id=purchase_id,
            checkout_id=checkout.checkout_id,
            redirect_url=checkout.redirect_url,
            expires_at=checkout.expires_at,
            # Reported from configuration rather than defaulted, so the field
            # describes the checkout that was actually created.
            environment=_reported_environment(),
        )
    except Exception as exc:
        _raise_error(exc)


@router.post("/checkout", response_class=RedirectResponse, status_code=status.HTTP_303_SEE_OTHER)
async def create_public_purchase_redirect(
    request: Request,
    merchant_id: MerchantId,
    store: Store,
    access: Access,
    fulfilment: Fulfilment,
) -> RedirectResponse:
    """Create a guest checkout from the no-JavaScript public purchase form."""

    form = await _public_purchase_form(request)
    checkout = await run_in_threadpool(
        create_public_purchase, form, merchant_id, store, access, fulfilment
    )
    return RedirectResponse(checkout.redirect_url, status_code=status.HTTP_303_SEE_OTHER)


@router.post(
    "/recovery",
    response_model=PurchaseRecoveryAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def recover_public_purchase(
    request: PurchaseRecoveryRequest,
    merchant_id: MerchantId,
    access: Access,
) -> PurchaseRecoveryAccepted:
    """Reissue eligible access links with a constant enumeration-safe response."""

    try:
        return access.recover(merchant_id, request.email)
    except Exception as exc:
        _raise_error(exc)


@router.post("/access", response_model=PurchaseSession)
def exchange_purchase_access(
    request: PurchaseAccessExchange,
    merchant_id: MerchantId,
    access: Access,
) -> PurchaseSession:
    """Exchange an emailed one-use token for a short vault session."""

    try:
        return access.exchange(merchant_id, request.token)
    except Exception as exc:
        _raise_error(exc)


@router.get("/access", response_model=PurchaseSession)
def read_purchase_access(
    session_token: SessionToken,
    merchant_id: MerchantId,
    access: Access,
) -> PurchaseSession:
    """Read the exact purchased asset inside an active vault session."""

    try:
        return access.session(merchant_id, session_token)
    except Exception as exc:
        _raise_error(exc)


@router.post("/access/assets/{asset_id}/download", response_model=PurchaseDownloadAuthorization)
def authorize_purchase_download(
    asset_id: str,
    session_token: SessionToken,
    merchant_id: MerchantId,
    access: Access,
) -> PurchaseDownloadAuthorization:
    """Issue a short signed GET only after exact object metadata verifies."""

    try:
        return access.authorize_download(merchant_id, session_token, asset_id)
    except Exception as exc:
        _raise_error(exc)


@router.get("/downloads/{token}")
def download_public_purchase(
    token: str,
    request: Request,
    merchant_id: MerchantId,
    access: Access,
) -> StreamingResponse:
    """Stream one signed, revocation-checked guest file with range support."""

    range_header = request.headers.get("range")
    try:
        item = access.open_file_download(merchant_id, token, range_header)
    except Exception as exc:
        _raise_error(exc)
    digest_bytes = bytes.fromhex(item.artifact_sha256)
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "Content-Disposition": f'attachment; filename="{item.filename}"',
        "Content-Length": str(item.length),
        "ETag": f'"{item.artifact_sha256}"',
        "Referrer-Policy": "no-referrer",
        "Repr-Digest": f"sha-256=:{base64.b64encode(digest_bytes).decode()}:",
        "X-Content-Type-Options": "nosniff",
    }
    if range_header is not None:
        headers["Content-Range"] = f"bytes {item.start}-{item.end}/{item.total}"
    else:
        headers["Content-Digest"] = headers["Repr-Digest"]
    return StreamingResponse(
        access.iter_file_bytes(item),
        status_code=206 if range_header is not None else 200,
        media_type=item.media_type,
        headers=headers,
    )


@router.post("/access/claim", response_model=OrderView)
def claim_purchase_to_account(
    request: PurchaseClaimRequest,
    session_token: SessionToken,
    user_id: UserId,
    merchant_id: MerchantId,
    access: Access,
) -> OrderView:
    """Optionally bind the paid guest entitlement to the authenticated account."""

    try:
        return access.claim(merchant_id, user_id, session_token, request.idempotency_key)
    except Exception as exc:
        _raise_error(exc)
