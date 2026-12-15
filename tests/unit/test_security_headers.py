# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Security Headers

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from fluctara.middleware.security_headers import SecurityHeadersMiddleware
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_token = create_token("test", _AUTH_SECRET)

# Built once at import (collection time) and shared by every test. A fresh
# create_app registers 60+ routers and, under coverage tracing, approaches the
# per-test timeout; building it here keeps that cost out of any timed test.
_app = create_app()


def _fresh_client() -> Any:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_x_content_type_options() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_x_frame_options() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.headers["X-Frame-Options"] == "DENY"


def test_referrer_policy() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_permissions_policy() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    assert "camera=()" in resp.headers["Permissions-Policy"]


def test_hsts_present() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    assert "max-age=" in resp.headers["Strict-Transport-Security"]


def test_csp_present() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    csp = resp.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


async def _ok(_: Any) -> PlainTextResponse:
    return PlainTextResponse("ok")


async def _private(_: Any) -> PlainTextResponse:
    return PlainTextResponse("ok", headers={"Referrer-Policy": "no-referrer"})


def test_hsts_can_be_disabled_and_csp_customized() -> None:
    app = Starlette(routes=[Route("/ok", _ok)])
    app.add_middleware(
        SecurityHeadersMiddleware,
        enable_hsts=False,
        csp="default-src 'none'",
    )

    response = TestClient(app).get("/ok")

    assert "Strict-Transport-Security" not in response.headers
    assert response.headers["Content-Security-Policy"] == "default-src 'none'"


def test_documentation_uses_its_cdn_aware_csp() -> None:
    response = _fresh_client().get("/docs")

    sources = response.headers["Content-Security-Policy"].replace(";", " ").split()
    assert {"https://cdn.jsdelivr.net"} <= set(sources)


def test_route_can_strengthen_referrer_policy() -> None:
    app = Starlette(routes=[Route("/private", _private)])
    app.add_middleware(SecurityHeadersMiddleware)

    response = TestClient(app).get("/private")

    assert response.headers["Referrer-Policy"] == "no-referrer"
