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
from urllib.parse import parse_qs

from fastapi import APIRouter, Cookie, Path, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import Response

from fluctara.api.v1.purchase_access import Access, MerchantId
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
RECOVERY_PATH = "/api/v1/public-purchases/recover"
COOKIE_SECONDS = 30 * 60
TokenPath = Annotated[str, Path(min_length=32, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")]
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


async def purchase_http_error(request: Request, exc: HTTPException) -> Response:
    """Render checkout form failures, including dependencies; retain default API errors."""
    if request.method != "POST" or request.scope["path"] != "/api/v1/public-purchases/checkout":
        return await http_exception_handler(request, exc)
    response = _page(
        "Checkout unavailable",
        '<h1>We could not open checkout</h1><p role="alert">'
        "Return to the programme catalogue to check your selection and try again. "
        "If the problem continues, contact support.</p>"
        '<p><a href="https://fluctara.com/programmes/">Return to programmes</a></p>'
        "<p>If you have already paid, use My purchases below to recover your access.</p>",
        status_code=exc.status_code,
    )
    if exc.headers:
        for name, value in exc.headers.items():
            if name.lower() == "retry-after":
                response.headers["Retry-After"] = value
    return response


async def purchase_validation_error(request: Request, exc: Exception) -> Response:
    """Offer recovery for malformed email links; preserve finite-safe API validation."""
    if request.method == "GET" and request.scope.get("endpoint") is consume_access_link:
        return _unavailable_access_link(status_code=422)
    return await validation_error_response(request, exc)


def _unavailable_access_link(*, status_code: int = 404) -> HTMLResponse:
    return _page(
        "Access link unavailable",
        "<h1>This access link is not available.</h1>"
        "<p>Check that you opened the complete link from your email, or "
        f'<a href="{RECOVERY_PATH}">request a new access link</a> '
        "using your purchase email.</p>",
        status_code=status_code,
    )


def _page(title: str, content: str, *, status_code: int = 200) -> HTMLResponse:
    body = f"""<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow,noarchive">
<title>{escape(title)} — Fluctara</title>
<style>
:root{{color-scheme:dark;background:#071014;color:#eaf7f6;font:16px/1.55 system-ui,sans-serif}}
body{{margin:0}}main{{max-width:48rem;margin:0 auto;padding:clamp(2rem,7vw,6rem) 1.25rem}}
a{{color:#63d9d1}}
.card{{background:#0d1a1f;border:1px solid #284149;border-radius:1rem;padding:1.25rem}}
.asset{{display:flex;align-items:center;justify-content:space-between;gap:1rem;
border-top:1px solid #284149;padding:1rem 0}}
button{{background:#63d9d1;color:#041012;border:0;border-radius:2rem;
padding:.7rem 1rem;font-weight:700;cursor:pointer}}
input{{box-sizing:border-box;display:block;width:100%;max-width:30rem;min-height:44px;
padding:.65rem;margin:.5rem 0 1rem;background:#071014;color:inherit;border:1px solid #a8c3c2;
border-radius:.4rem;font:inherit}}:focus-visible{{outline:3px solid #63d9d1;outline-offset:4px}}
small{{color:#a8c3c2}}h1{{font-size:clamp(2rem,7vw,4rem);line-height:1.05}}
</style></head><body><main><p><a href="https://fluctara.com/">FLUCTARA</a></p>{content}
<p><a href="{RECOVERY_PATH}">My purchases — recover access</a></p>
<p><small>Need help? <a href="mailto:support@fluctara.com">support@fluctara.com</a></small></p>
</main></body></html>"""
    return HTMLResponse(
        body,
        status_code=status_code,
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow, noarchive",
        },
    )


def _failure(exc: PurchaseAccessError) -> HTMLResponse:
    if isinstance(exc, PurchaseAccessWindowExpired):
        return _page(
            "Purchase access ended",
            "<h1>The ninety-day download window has ended.</h1>"
            "<p>Purchase the programme again if you need the files again, or contact "
            "support if you believe this is an error.</p>",
            status_code=410,
        )
    if isinstance(exc, PurchaseAccessGone):
        return _page(
            "Access link expired",
            "<h1>This access link has expired.</h1>"
            f'<p><a href="{RECOVERY_PATH}">Request a new access link</a> '
            "using your purchase email.</p>",
            status_code=410,
        )
    if isinstance(exc, PurchaseAccessNotFound):
        return _unavailable_access_link()
    status_code = 503 if isinstance(exc, PurchaseAccessUnavailable) else 400
    return _page(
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
    return _page(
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
    return _page(
        "Payment confirmation",
        '<h1>Thank you.</h1><div class="card"><p>Polar is confirming the payment. '
        "Fluctara will send the private access link to the purchase email after the "
        "signed payment event is verified.</p><p>The browser redirect alone never grants "
        "access. If the message does not arrive, check spam or use the recovery link "
        "below.</p></div>",
    )


def _recovery_form(error: str = "", *, status_code: int = 200) -> HTMLResponse:
    message = f'<p role="alert">{escape(error)}</p>' if error else ""
    return _page(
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
        return _page(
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

    Raises
    ------
    ValueError
        The recovery form does not contain exactly one email field.
    """
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != (
        "application/x-www-form-urlencoded"
    ):
        return _recovery_form("Please submit the email form below.", status_code=415)
    origin = request.headers.get("origin")
    # Our no-referrer policy can produce an opaque Origin on browser form POSTs.
    same_origin_opaque = origin == "null" and request.headers.get("sec-fetch-site") == "same-origin"
    if origin not in {None, str(request.base_url).rstrip("/")} and not same_origin_opaque:
        return _recovery_form("Please submit the form from this page.", status_code=403)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 4096:
            return _recovery_form("The submitted form is too large.", status_code=413)
    try:
        fields = parse_qs(
            body.decode("utf-8"), strict_parsing=True, keep_blank_values=True, max_num_fields=2
        )
        if set(fields) != {"email"} or len(fields["email"]) != 1:
            raise ValueError("Expected one email field")
        payload = PurchaseRecoveryRequest(email=fields["email"][0])
    except UnicodeError, ValueError, ValidationError:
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
