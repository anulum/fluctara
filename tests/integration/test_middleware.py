# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.middleware.core import REQUEST_ID_HEADER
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


def test_request_id_generated():
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    rid = resp.headers.get(REQUEST_ID_HEADER)
    assert rid is not None
    assert len(rid) == 16


def test_request_id_echo():
    client = _fresh_client()
    resp = client.get("/health", headers={REQUEST_ID_HEADER: "test-rid-12345"})
    assert resp.headers[REQUEST_ID_HEADER] == "test-rid-12345"


def test_cors_allowed_origin():
    client = _fresh_client()
    resp = client.options(
        "/health",
        headers={
            "Origin": "https://fluctara.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") == "https://fluctara.com"


def test_cors_disallowed_origin():
    client = _fresh_client()
    resp = client.options(
        "/health",
        headers={
            "Origin": "https://evil.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") != "https://evil.com"


def test_cors_custom_origins():
    custom_client = TestClient(create_app(cors_origins=["https://custom.dev"]))
    resp = custom_client.options(
        "/health",
        headers={
            "Origin": "https://custom.dev",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") == "https://custom.dev"


def test_access_log_emitted(caplog):
    import logging

    client = _fresh_client()
    with caplog.at_level(logging.INFO, logger="fluctara.access"):
        client.get("/health")
    assert any("GET /health 200" in msg for msg in caplog.messages)
