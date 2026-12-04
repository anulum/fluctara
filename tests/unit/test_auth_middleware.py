# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Auth Middleware
"""Tests for the bearer-token authentication middleware.

Covers the exempt-prefix and exact-path bypass, the missing-bearer and
non-bearer 401s, the invalid-token 401, a valid token that passes and
populates request state, and the enterprise-tier classification from the
configured user set. The middleware is exercised through a real Starlette
application with a synchronous TestClient.
"""

from __future__ import annotations

import base64
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from fluctara.middleware import auth as auth_module
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, create_token

_SECRET = "test-secret-123"


def _client() -> TestClient:
    async def protected(request: Any) -> Any:
        return JSONResponse(
            {
                "user_id": getattr(request.state, "user_id", None),
                "tier": getattr(request.state, "tier", None),
            }
        )

    async def public(request: Any) -> Any:
        return JSONResponse({"ok": True})

    app = Starlette(
        routes=[
            Route("/api/v1/data", protected, methods=["GET", "POST"]),
            Route("/api/v1/billing/webhook", public, methods=["POST"]),
            Route(
                "/api/v1/public-purchases",
                public,
                methods=["GET", "POST", "DELETE"],
            ),
            Route(
                "/api/v1/public-purchases/checkout",
                public,
                methods=["POST"],
            ),
            Route(
                "/api/v1/public-purchases/recovery",
                public,
                methods=["POST"],
            ),
            Route(
                "/api/v1/public-purchases/access",
                public,
                methods=["GET", "POST"],
            ),
            Route(
                "/api/v1/public-purchases/access/assets/asset-one/download",
                public,
                methods=["POST"],
            ),
            Route(
                "/api/v1/public-purchases/downloads/signed-file-ticket",
                public,
                methods=["GET", "POST"],
            ),
            Route(
                "/api/v1/public-purchases/access/claim",
                protected,
                methods=["POST"],
            ),
            Route("/api/v1/public-purchases/access-link", public, methods=["GET", "POST"]),
            Route(
                "/api/v1/public-purchases/access-link/token-value",
                public,
                methods=["GET", "POST"],
            ),
            Route(
                "/api/v1/public-purchases/vault",
                public,
                methods=["GET", "POST"],
            ),
            Route(
                "/api/v1/public-purchases/confirmation",
                public,
                methods=["GET", "POST"],
            ),
            Route(
                "/api/v1/order-checkout/webhooks/polar",
                public,
                methods=["GET", "POST"],
            ),
            Route(
                "/api/v2/terra/webhook",
                public,
                methods=["GET", "POST"],
            ),
            Route(
                "/api/v1/public-purchases/vault-other",
                public,
                methods=["GET"],
            ),
            Route("/health", public),
            Route("/", public),
        ]
    )
    return TestClient(AuthMiddleware(app, secret=_SECRET))


class TestAuthMiddleware:
    def test_missing_bearer_returns_401(self) -> None:
        resp = _client().get("/api/v1/data")
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Not authenticated"

    def test_non_bearer_scheme_returns_401(self) -> None:
        resp = _client().get("/api/v1/data", headers={"Authorization": "Basic abc"})
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Not authenticated"

    def test_invalid_token_returns_401(self) -> None:
        resp = _client().get("/api/v1/data", headers={"Authorization": "Bearer not.a.real.token"})
        assert resp.status_code == 401
        assert "Invalid" in resp.json()["detail"]

    def test_valid_token_passes_and_sets_state(self) -> None:
        token = create_token("user42", _SECRET)
        resp = _client().get("/api/v1/data", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["user_id"] == "user42"
        assert body["tier"] == "free"

    def test_cookie_auth_requires_matching_csrf_only_for_mutations(self) -> None:
        token = create_token("cookie-user", _SECRET)
        client = _client()
        client.cookies.set(ACCESS_COOKIE, token)

        assert client.get("/api/v1/data").status_code == 200
        assert client.post("/api/v1/data").status_code == 403

        client.cookies.set(CSRF_COOKIE, "cookie-csrf")
        assert (
            client.post("/api/v1/data", headers={"X-CSRF-Token": "wrong-csrf"}).status_code == 403
        )
        passed = client.post(
            "/api/v1/data",
            headers={"X-CSRF-Token": "cookie-csrf"},
        )
        assert passed.status_code == 200
        assert passed.json()["user_id"] == "cookie-user"

    def test_ed25519_token_passes_with_public_verification(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        private = Ed25519PrivateKey.generate()
        encoded = base64.urlsafe_b64encode(private.private_bytes_raw()).decode().rstrip("=")
        monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", encoded)
        monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "middleware")
        token = create_token("ed-user", "not-used-for-ed25519")

        resp = _client().get("/api/v1/data", headers={"Authorization": f"Bearer {token}"})

        assert resp.status_code == 200
        assert resp.json()["user_id"] == "ed-user"

    def test_mfa_challenge_token_is_rejected_as_a_session(self) -> None:
        # An ``mfa`` password-step challenge (issued before the second factor)
        # must not authenticate a protected route — token-type confusion would
        # otherwise turn a half-authenticated credential into a full session.
        mfa = create_token("user42", _SECRET, ttl_s=300, token_type="mfa")
        resp = _client().get("/api/v1/data", headers={"Authorization": f"Bearer {mfa}"})
        assert resp.status_code == 401
        assert "Invalid" in resp.json()["detail"]

    def test_exempt_prefix_bypasses_auth(self) -> None:
        assert _client().get("/health").status_code == 200

    def test_exempt_exact_root_bypasses_auth(self) -> None:
        assert _client().get("/").status_code == 200

    def test_billing_webhook_bypasses_auth(self) -> None:
        # Stripe posts webhooks with no bearer token; the route is exempt and the
        # Stripe-Signature is verified inside the endpoint instead. Without the
        # exemption Stripe would be rejected with 401 before the handler runs.
        resp = _client().post("/api/v1/billing/webhook")
        assert resp.status_code == 200

    def test_signed_polar_webhook_bypasses_bearer_auth(self) -> None:
        # Polar authenticates this exact POST with its webhook signature. The
        # route must reach the signature verifier without an account bearer.
        resp = _client().post("/api/v1/order-checkout/webhooks/polar")
        assert resp.status_code == 200

    def test_signed_terra_webhook_bypasses_bearer_auth(self) -> None:
        # Terra authenticates this exact POST with its HMAC. Without the
        # allow-list the middleware returns 401 before the secret check.
        resp = _client().post("/api/v2/terra/webhook")
        assert resp.status_code == 200

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("POST", "/api/v1/public-purchases"),
            ("POST", "/api/v1/public-purchases/checkout"),
            ("POST", "/api/v1/public-purchases/recovery"),
            ("POST", "/api/v1/public-purchases/access"),
            ("GET", "/api/v1/public-purchases/access"),
            ("POST", "/api/v1/public-purchases/access/assets/asset-one/download"),
            ("GET", "/api/v1/public-purchases/downloads/signed-file-ticket"),
            ("GET", "/api/v1/public-purchases/access-link"),
            ("GET", "/api/v1/public-purchases/access-link/token-value"),
            ("GET", "/api/v1/public-purchases/vault"),
            ("POST", "/api/v1/public-purchases/vault"),
            ("GET", "/api/v1/public-purchases/confirmation"),
        ],
    )
    def test_guest_purchase_journey_bypasses_account_auth(self, method: str, path: str) -> None:
        assert _client().request(method, path).status_code == 200

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/public-purchases"),
            ("DELETE", "/api/v1/public-purchases"),
            ("POST", "/api/v1/public-purchases/access/claim"),
            ("POST", "/api/v1/public-purchases/downloads/signed-file-ticket"),
            ("POST", "/api/v1/public-purchases/access-link"),
            ("POST", "/api/v1/public-purchases/access-link/token-value"),
            ("POST", "/api/v1/public-purchases/confirmation"),
            ("GET", "/api/v1/public-purchases/vault-other"),
            ("GET", "/api/v1/order-checkout/webhooks/polar"),
            ("POST", "/api/v1/order-checkout/webhooks/polar/retry"),
            ("GET", "/api/v2/terra/webhook"),
            ("POST", "/api/v2/terra/webhook/retry"),
        ],
    )
    def test_purchase_account_and_wrong_method_surfaces_remain_protected(
        self, method: str, path: str
    ) -> None:
        assert _client().request(method, path).status_code == 401

    def test_enterprise_tier_from_configured_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(auth_module, "_ENTERPRISE_IDS", frozenset({"vip"}))
        token = create_token("vip", _SECRET)
        resp = _client().get("/api/v1/data", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.json()["tier"] == "enterprise"


def test_auth_secret_is_a_single_source(monkeypatch: pytest.MonkeyPatch) -> None:
    # Login/register mint tokens via api.v1.auth._secret(); the middleware
    # verifies them via platform.auth.get_auth_secret(). With the env var unset
    # both must derive the SAME key, or every authed request would be rejected.
    import fluctara.platform.auth as platform_auth
    from fluctara.api.v1.auth import _secret

    monkeypatch.delenv("FLUCTARA_AUTH_SECRET", raising=False)
    monkeypatch.setattr(platform_auth, "_EPHEMERAL_SECRET", None)
    assert _secret() == platform_auth.get_auth_secret()
    assert platform_auth.get_auth_secret() == platform_auth.get_auth_secret()

    # When set, the env value is used verbatim by both.
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "env-secret-123")
    assert platform_auth.get_auth_secret() == "env-secret-123"
    assert _secret() == "env-secret-123"
