# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless purchase vault pages
"""Minimal no-account HTML journey for purchased programme downloads."""

from __future__ import annotations

from html import escape
from typing import Annotated

from fastapi import APIRouter, Cookie, Path, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import Response

from fluctara.api.v1.purchase_access import Access, MerchantId
from fluctara.api.v1.purchase_page_shell import RECOVERY_PATH as RECOVERY_PATH
from fluctara.api.v1.purchase_page_shell import WITHDRAWAL_PATH, FormRefused, page, read_form
from fluctara.commerce.purchase_access import (
    PurchaseAccessError,
    PurchaseAccessGone,
    PurchaseAccessNotFound,
    PurchaseAccessUnavailable,
    PurchaseAccessWindowExpired,
)
from fluctara.contracts.purchase_access import PurchaseRecoveryRequest
from fluctara.middleware.validation_errors import validation_error_response

router = APIRouter(prefix="/api/v1/public-purchases", tags=["public-purchase-pages"])

SESSION_COOKIE = "__Secure-fluctara-purchase-session"
VAULT_PATH = "/api/v1/public-purchases/vault"
COOKIE_SECONDS = 30 * 60
TokenPath = Annotated[str, Path(min_length=32, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")]
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


async def purchase_http_error(request: Request, exc: HTTPException) -> Response:
    """Render a failed checkout or withdrawal as a page; retain the default API errors."""
    path = request.scope["path"]
    if path == WITHDRAWAL_PATH:
        # Imported here because the withdrawal pages build on this module's shell.
        from fluctara.api.v1.withdrawal_pages import withdrawal_unavailable

        response = withdrawal_unavailable(status_code=exc.status_code)
    elif request.method == "POST" and path == "/api/v1/public-purchases/checkout":
        response = _checkout_unavailable(status_code=exc.status_code)
    else:
        return await http_exception_handler(request, exc)
    if exc.headers:
        for name, value in exc.headers.items():
            if name.lower() == "retry-after":
                response.headers["Retry-After"] = value
    return response


def _checkout_unavailable(*, status_code: int) -> HTMLResponse:
    return page(
        "Checkout unavailable",
        '<h1>We could not open checkout</h1><p role="alert">'
        "Return to the programme catalogue to check your selection and try again. "
        "If the problem continues, contact support.</p>"
        '<p><a href="https://fluctara.com/programmes/">Return to programmes</a></p>'
        "<p>If you have already paid, use My purchases below to recover your access.</p>",
        status_code=status_code,
    )


async def purchase_validation_error(request: Request, exc: Exception) -> Response:
    """Offer recovery for malformed email links; preserve finite-safe API validation."""
    if request.method == "GET" and request.scope.get("endpoint") is consume_access_link:
        return _unavailable_access_link(status_code=422)
    return await validation_error_response(request, exc)


def _unavailable_access_link(*, status_code: int = 404) -> HTMLResponse:
    return page(
        "Access link unavailable",
        "<h1>This access link is not available.</h1>"
        "<p>Check that you opened the complete link from your email, or "
        f'<a href="{RECOVERY_PATH}">request a new access link</a> '
        "using your purchase email.</p>",
        status_code=status_code,
    )


def _failure(exc: PurchaseAccessError) -> HTMLResponse:
    if isinstance(exc, PurchaseAccessWindowExpired):
        return page(
            "Purchase access ended",
            "<h1>The ninety-day download window has ended.</h1>"
            "<p>Purchase the programme again if you need the files again, or contact "
            "support if you believe this is an error.</p>",
            status_code=410,
        )
    if isinstance(exc, PurchaseAccessGone):
        return page(
            "Access link expired",
            "<h1>This access link has expired.</h1>"
            f'<p><a href="{RECOVERY_PATH}">Request a new access link</a> '
            "using your purchase email.</p>",
            status_code=410,
        )
    if isinstance(exc, PurchaseAccessNotFound):
        return _unavailable_access_link()
    status_code = 503 if isinstance(exc, PurchaseAccessUnavailable) else 400
    return page(
        "Purchase vault unavailable",
        "<h1>The purchase vault is temporarily unavailable.</h1><p>Please try again later.</p>",
        status_code=status_code,
    )


def _require_session(value: str | None) -> str:
    if value is None or len(value) < 32:
        raise PurchaseAccessNotFound("purchase session not found")
    return value


@router.get("/access-link", response_model=None, include_in_schema=False)
@router.get("/access-link/", response_model=None, include_in_schema=False)
def missing_access_link() -> HTMLResponse:
    """Keep a truncated email URL recoverable without reading or creating custody."""
    return _unavailable_access_link()


@router.get("/access-link/{token}", response_model=None, include_in_schema=False)
def consume_access_link(token: TokenPath, merchant_id: MerchantId, access: Access) -> Response:
    """Consume the emailed bearer and move it into a bounded HttpOnly session."""
    try:
        session = access.exchange(merchant_id, token)
    except PurchaseAccessError as exc:
        return _failure(exc)
    response = RedirectResponse(VAULT_PATH, status_code=303)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    # Lax, not Strict: the buyer arrives from a webmail or mail client, so this
    # exchange and its 303 belong to a navigation that started on another site.
    # Browsers withhold a Strict cookie on every request of such a redirect
    # chain, so the vault would see no session and the one-use link would be
    # spent for nothing. Lax is still withheld from cross-site POSTs, which is
    # what protects the download authorization form below.
    response.set_cookie(
        SESSION_COOKIE,
        session.session_token,
        max_age=COOKIE_SECONDS,
        secure=True,
        httponly=True,
        samesite="lax",
        path=VAULT_PATH,
    )
    return response


@router.get("/vault", response_model=None, include_in_schema=False)
def purchase_vault(
    merchant_id: MerchantId,
    access: Access,
    session_cookie: SessionCookie = None,
) -> Response:
    """Render only the exact assets authorized by the short vault session."""
    try:
        session = access.session(merchant_id, _require_session(session_cookie))
    except PurchaseAccessError as exc:
        return _failure(exc)
    assets = []
    for asset in session.assets:
        label = escape(asset.asset_id.replace("_", " ").replace("-", " ").title())
        size = f"{asset.byte_length / (1024 * 1024):.1f} MB"
        asset_id = escape(asset.asset_id, quote=True)
        first = asset.first_download_at
        fetched = (
            "Not downloaded yet" if first is None else f"First download {first:%Y-%m-%d %H:%M} UTC"
        )
        assets.append(
            f'<div class="asset"><div><strong>{label}</strong><br><small>{size} · '
            f'{escape(asset.media_type)}<br>{fetched}</small></div><form method="post" '
            f'action="{VAULT_PATH}/assets/'
            f'{asset_id}"><button type="submit">Download</button></form></div>'
        )
    return page(
        "Your programme",
        "<h1>Your programme is ready.</h1><p>Each button creates a short, single-file "
        "download authorization. This vault session remains open for 30 minutes.</p>"
        f'<section class="card">{"".join(assets)}</section>',
    )


@router.post("/vault/assets/{asset_id}", response_model=None, include_in_schema=False)
def authorize_vault_download(
    asset_id: str,
    merchant_id: MerchantId,
    access: Access,
    session_cookie: SessionCookie = None,
) -> Response:
    """Create a fresh signed file URL only when the buyer presses download."""
    try:
        authorization = access.authorize_download(
            merchant_id,
            _require_session(session_cookie),
            asset_id,
        )
    except PurchaseAccessError as exc:
        return _failure(exc)
    response = RedirectResponse(authorization.download_url, status_code=303)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/confirmation", response_model=None, include_in_schema=False)
def purchase_confirmation() -> HTMLResponse:
    """Explain the asynchronous, webhook-authoritative fulfilment boundary."""
    return page(
        "Payment confirmation",
        '<h1>Thank you.</h1><div class="card"><p>Polar is confirming the payment. '
        "Fluctara will send the private access link to the purchase email after the "
        "signed payment event is verified.</p><p>The browser redirect alone never grants "
        "access. If the message does not arrive, check spam or use the recovery link "
        "below.</p></div>",
    )


def _recovery_form(error: str = "", *, status_code: int = 200) -> HTMLResponse:
    message = f'<p role="alert">{escape(error)}</p>' if error else ""
    return page(
        "My purchases",
        "<h1>Recover your purchases</h1><p>Enter the email used at checkout. "
        "If it has an eligible purchase, we will email a new private access link. "
        "No account or subscription is required.</p>"
        f'{message}<form method="post" action="{RECOVERY_PATH}" class="card">'
        '<label for="purchase-email">Purchase email</label>'
        '<input id="purchase-email" name="email" type="email" autocomplete="email" '
        'inputmode="email" maxlength="320" required aria-describedby="recovery-help">'
        '<p id="recovery-help"><small>Recovery does not extend the ninety-day '
        "download window. Check spam if a message does not arrive.</small></p>"
        '<button type="submit">Send access link</button></form>',
        status_code=status_code,
    )


@router.get("/recover", response_model=None, include_in_schema=False)
def recovery_page(sent: bool = False) -> HTMLResponse:
    """Render the public form or generic confirmation; neither reveals purchase existence."""
    if sent:
        return page(
            "Check your email",
            '<h1>Check your email</h1><p role="status">If that address has an eligible purchase, '
            "a new access link will be sent. Check spam and allow a few minutes. "
            "If you recently requested a link, use the latest message.</p>",
        )
    return _recovery_form()


@router.post("/recover", response_model=None, include_in_schema=False)
async def submit_recovery(request: Request, merchant_id: MerchantId, access: Access) -> Response:
    """Validate a bounded HTML form and reuse the existing recovery budget and mail queue.

    Parameters
    ----------
    request : Request
        URL-encoded form; the email is never reflected in URLs or HTML.
    merchant_id : MerchantId
        Server-owned merchant scope.
    access : Access
        Existing purchase custody and recovery service.

    Returns
    -------
    Response
        Constant accepted page for eligible and unknown addresses, or a safe retry form.
    """
    try:
        fields = await read_form(request, frozenset({"email"}))
        payload = PurchaseRecoveryRequest(email=fields["email"])
    except FormRefused as exc:
        return _recovery_form(exc.message, status_code=exc.status_code)
    except ValidationError:
        return _recovery_form("Enter a valid purchase email address.", status_code=400)
    try:
        await run_in_threadpool(access.recover, merchant_id, payload.email)
    except PurchaseAccessError:
        return _recovery_form(
            "Recovery is temporarily unavailable. Please try again later.", status_code=503
        )
    response = RedirectResponse(f"{RECOVERY_PATH}?sent=true", status_code=303)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
