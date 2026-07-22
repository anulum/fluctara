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


def test_csp_custom() -> None:
    # Verify the security-headers middleware is applied on a create_app-built
    # app. Reuses the shared client rather than building a second full app: a
    # fresh create_app registers 60+ routers, which under coverage tracing
    # exceeds the per-test timeout for no added coverage over the cached app.
    resp = _fresh_client().get("/health")
    assert "Content-Security-Policy" in resp.headers
