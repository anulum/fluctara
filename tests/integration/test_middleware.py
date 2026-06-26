# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Middleware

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


def test_cors_allows_csrf_header_for_cookie_auth_posts():
    client = _fresh_client()
    resp = client.options(
        "/api/v1/audio/mix",
        headers={
            "Origin": "https://app.fluctara.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "https://app.fluctara.com"
    assert "x-csrf-token" in resp.headers["access-control-allow-headers"].lower()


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


def test_access_log_emitted(caplog, capsys):
    import logging

    with caplog.at_level(logging.INFO, logger="fluctara.access"):
        client = _fresh_client()
        client.get("/health")
    # structlog routes through stdlib logging. Depending on handler setup
    # timing, output may appear in caplog or in captured stdout/stderr.
    log_text = caplog.text
    captured = capsys.readouterr()
    combined = log_text + captured.out + captured.err
    assert "request" in combined or "/health" in combined
