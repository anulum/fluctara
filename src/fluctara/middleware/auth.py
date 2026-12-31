# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""Bearer token auth middleware."""

from __future__ import annotations

import hmac
import os

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, verify_token
from fluctara.platform.roles import is_operator

# State-changing methods need CSRF protection when authenticated via cookie.
_MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
#: The one request an erased account's last token may still make (see ``_refusal``).
_ERASURE_REQUEST = ("DELETE", "/api/v1/privacy/data")
_PUBLIC_GET_PREFIXES = ("/api/v1/catalogue", "/api/v1/cymatics/cards/keys")
_PUBLIC_PURCHASE_REQUESTS = frozenset(
    {
        ("POST", "/api/v1/public-purchases"),
        ("POST", "/api/v1/public-purchases/checkout"),
        ("POST", "/api/v1/public-purchases/recovery"),
        ("GET", "/api/v1/public-purchases/recover"),
        ("POST", "/api/v1/public-purchases/recover"),
        ("GET", "/api/v1/public-purchases/withdraw"),
        ("POST", "/api/v1/public-purchases/withdraw"),
        ("POST", "/api/v1/public-purchases/access"),
        ("GET", "/api/v1/public-purchases/access"),
        ("GET", "/api/v1/public-purchases/access-link"),
    }
)
_SIGNED_PROVIDER_WEBHOOK_REQUESTS = frozenset(
    {
        ("POST", "/api/v1/order-checkout/webhooks/polar"),
        ("GET", "/api/v1/health-data/oura/webhook"),
        ("POST", "/api/v1/health-data/oura/webhook"),
        ("POST", "/api/v1/health-data/polar/webhook"),
        ("POST", "/api/v1/health-data/whoop/webhook"),
        ("POST", "/api/v1/health-data/withings/webhook"),
        ("HEAD", "/api/v1/health-data/withings/webhook"),
        ("POST", "/api/v1/health-data/google-health/webhook"),
        # Terra authenticates this exact POST with its HMAC. The route then
        # refuses a missing signing secret. Any other method or path stays on
        # the bearer check, so a delivery is not accepted as an account session.
        ("POST", "/api/v2/terra/webhook"),
    }
)
_SERVICE_KEY_REQUESTS = frozenset({("POST", "/api/v1/integration-contracts/resolve")})
_PUBLIC_PURCHASE_AUTHORIZATION_PREFIX = "/api/v1/public-purchases/access/assets/"
_PUBLIC_PURCHASE_FILE_PREFIX = "/api/v1/public-purchases/downloads/"
_PUBLIC_PURCHASE_ACCESS_LINK_PREFIX = "/api/v1/public-purchases/access-link/"
_PUBLIC_PURCHASE_VAULT_PREFIX = "/api/v1/public-purchases/vault"

# User IDs with enterprise tier (no quota restrictions).
# Comma-separated in FLUCTARA_ENTERPRISE_USERS env var.
_ENTERPRISE_IDS: frozenset[str] = frozenset(
    uid.strip() for uid in os.environ.get("FLUCTARA_ENTERPRISE_USERS", "").split(",") if uid.strip()
)


def enterprise_allowlisted(user_id: str) -> bool:
    """Whether the operator's allowlist gives an account the Enterprise tier.

    Parameters
    ----------
    user_id : str
        Authenticated account.

    Returns
    -------
    bool
        True for a listed account whose product grants are not suspended.
    """
    if user_id not in _ENTERPRISE_IDS:
        return False
    from fluctara.platform.user_store_provider import get_user_store

    return not get_user_store().has_grant_suspension(user_id)


EXEMPT_PREFIXES = (
    "/health",
    "/api/v1/auth/",
    # Audio stream is authorised by its own short-lived signed query-param token
    # (HTML5 <audio> cannot send a Bearer header); validated inside the endpoint.
    "/api/v1/stream/audio",
    # Stripe posts webhooks with no bearer token; the request is authenticated by
    # its Stripe-Signature header, verified inside the endpoint.
    "/api/v1/billing/webhook",
    "/api/v1/entrainment/protocols",
    "/api/v1/entrainment/bands",
    "/api/v1/entrainment/classify",
    "/api/v1/membership/tiers",
    # Aggregate, anonymous figures for the website; no account data is returned.
    "/api/v1/public/statistics",
    "/api/v1/onboarding/goals",
    "/api/v1/onboarding/contraindications",
    "/api/v1/onboarding/experience-levels",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/static/",
)
# Exact paths that bypass auth (not prefixes).
EXEMPT_EXACT = (
    "/",
    "/favicon.ico",
    "/api/v1/mail/unsubscribe/confirm",
    "/metrics",
    "/live",
    "/ready",
)
# WebSocket auth is handled per-endpoint via ws.auth.authenticate_ws (query param token)


class AuthMiddleware:
    """Authenticate protected HTTP requests and attach the verified account context."""

    def __init__(self, app: ASGIApp, secret: str) -> None:
        """Bind the downstream application and the access token signing secret."""
        self.app = app
        self._secret = secret

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Forward an authorised or public request and answer every other one."""
        refusal = self._refusal(Request(scope)) if scope["type"] == "http" else None
        await (refusal or self.app)(scope, receive, send)

    def _refusal(self, request: Request) -> JSONResponse | None:
        """Resolve the request's authentication; ``None`` lets the request pass.

        For protected requests, a Bearer header takes precedence over
        the access cookie. Cookie-authenticated mutations also require
        the matching CSRF token. Successful verification supplies the
        account, authentication method, starting tier and operator status.
        """
        # The router matches this value. ``request.url`` drops tabs and line breaks from it.
        path: str = request.scope["path"]
        public_get = request.method == "GET" and any(
            path == prefix or path.startswith(f"{prefix}/") for prefix in _PUBLIC_GET_PREFIXES
        )
        public_purchase = (
            (request.method, path) in _PUBLIC_PURCHASE_REQUESTS
            or (request.method == "POST" and path.startswith(_PUBLIC_PURCHASE_AUTHORIZATION_PREFIX))
            or (request.method == "GET" and path.startswith(_PUBLIC_PURCHASE_FILE_PREFIX))
            or (request.method == "GET" and path.startswith(_PUBLIC_PURCHASE_ACCESS_LINK_PREFIX))
            or (
                request.method in {"GET", "POST"}
                and (
                    path == _PUBLIC_PURCHASE_VAULT_PREFIX
                    or path.startswith(f"{_PUBLIC_PURCHASE_VAULT_PREFIX}/")
                )
            )
            or (request.method == "GET" and path == "/api/v1/public-purchases/confirmation")
        )
        signed_provider_webhook = (request.method, path) in _SIGNED_PROVIDER_WEBHOOK_REQUESTS
        service_key_request = (request.method, path) in _SERVICE_KEY_REQUESTS
        if (
            public_get
            or public_purchase
            or signed_provider_webhook
            or service_key_request
            or any(path.startswith(p) for p in EXEMPT_PREFIXES)
            or path in EXEMPT_EXACT
        ):
            return None

        # Prefer the Bearer header (API clients); fall back to the httpOnly access
        # cookie (browsers). The cookie path additionally requires a CSRF token.
        auth = request.headers.get("Authorization", "")
        cookie_tok = request.cookies.get(ACCESS_COOKIE)
        if auth.startswith("Bearer "):
            token, via = auth[7:], "header"
        elif cookie_tok:
            token, via = cookie_tok, "cookie"
        else:
            return JSONResponse({"detail": "Not authenticated"}, status_code=401)

        # Only a full ``access`` session authenticates here — an ``mfa`` password-
        # step challenge (or any other typed token) must not confer a session.
        result = verify_token(token, self._secret, expected_type="access")
        if result is None:
            return JSONResponse({"detail": "Invalid or expired token"}, status_code=401)
        from fluctara.platform.user_store_provider import get_user_store

        store = get_user_store()
        if result["epoch"] != store.session_epoch(result["user_id"]) and not (
            # A token current at erasure may only resume or replay that erasure: the
            # auth store is erased before later components, and a partial job is
            # finished by retrying this request with its idempotency key.
            (request.method, path) == _ERASURE_REQUEST
            and store.erasure_epoch(result["user_id"]) == result["epoch"]
        ):
            return JSONResponse({"detail": "Invalid or expired token"}, status_code=401)

        # CSRF (double-submit): a cookie-authenticated mutating request must echo the
        # readable CSRF cookie in the X-CSRF-Token header. SameSite=Strict already
        # blocks cross-site cookie sending; this is defence in depth. Bearer/header
        # auth is not cookie-driven, so it is not CSRF-vulnerable.
        if via == "cookie" and request.method in _MUTATING:
            header_csrf = request.headers.get("X-CSRF-Token", "")
            cookie_csrf = request.cookies.get(CSRF_COOKIE, "")
            if not cookie_csrf or not hmac.compare_digest(header_csrf, cookie_csrf):
                return JSONResponse({"detail": "CSRF check failed"}, status_code=403)

        uid = result["user_id"]
        request.state.user_id = uid
        request.state.auth_via = via
        request.state.tier = "enterprise" if enterprise_allowlisted(uid) else "free"
        # Operator role for function-level authorisation on operator-shaped
        # routes (monitoring telemetry, tenant-global operator config). Read
        # by the require_operator dependency.
        request.state.is_operator = is_operator(uid)
        return None
