# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client():
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_x_content_type_options():
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_x_frame_options():
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.headers["X-Frame-Options"] == "DENY"


def test_referrer_policy():
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_permissions_policy():
    client = _fresh_client()
    resp = client.get("/health")
    assert "camera=()" in resp.headers["Permissions-Policy"]


def test_hsts_present():
    client = _fresh_client()
    resp = client.get("/health")
    assert "max-age=" in resp.headers["Strict-Transport-Security"]


def test_csp_present():
    client = _fresh_client()
    resp = client.get("/health")
    csp = resp.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_csp_custom():
    custom_app = create_app()
    # Verify security headers middleware was applied
    custom_client = TestClient(custom_app)
    resp = custom_client.get("/health")
    assert "Content-Security-Policy" in resp.headers
