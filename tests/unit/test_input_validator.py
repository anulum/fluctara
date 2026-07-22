# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Input Validator
"""Tests for the input validation middleware.

Covers the pass-through for clean JSON, rejection of script tags, event
handlers and SQL patterns, the oversized-body guard via both the
content-length header and the post-read length check, the non-JSON/form
content-type bypass, the GET pass-through, and the Rust delegation contract
for the suspicious-pattern scanner exercised with an injected stand-in kernel.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import JSONResponse

import fluctara.middleware.input_validator as input_validator
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client() -> Any:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_normal_json_passes() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "instant_calm"},
    )
    # Should not be rejected by input validator (may 200 or 422 depending on route)
    assert resp.status_code != 400 or "script" not in resp.json().get("detail", "").lower()


def test_script_tag_rejected() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "<script>alert(1)</script>"},
    )
    assert resp.status_code == 400
    assert "script" in resp.json()["detail"].lower()


def test_event_handler_rejected() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "test onload=alert(1)"},
    )
    assert resp.status_code == 400
    assert "event handler" in resp.json()["detail"].lower()


def test_sql_injection_rejected() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "x UNION SELECT * FROM users"},
    )
    assert resp.status_code == 400
    assert "SQL" in resp.json()["detail"]


def test_oversized_body_rejected() -> None:
    client = _fresh_client()
    big_payload = "x" * (1_048_577)
    resp = client.post(
        "/api/v1/sessions",
        content=big_payload,
        headers={"content-type": "application/json", "content-length": str(len(big_payload))},
    )
    assert resp.status_code == 413


def test_get_requests_not_validated() -> None:
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.status_code == 200


def test_non_json_content_type_not_inspected() -> None:
    # A text/plain body carrying a script tag bypasses inspection (the
    # validator only scans json/form payloads) and is not rejected as 400.
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        content="<script>alert(1)</script>",
        headers={"content-type": "text/plain"},
    )
    assert resp.status_code != 400


def test_contains_suspicious_delegates_to_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    # _HAS_RUST is False in this build (py_contains_suspicious is absent);
    # inject a stand-in kernel to pin the delegation contract.
    monkeypatch.setattr(
        input_validator, "_rust_suspicious", lambda text: "rust verdict", raising=False
    )
    monkeypatch.setattr(input_validator, "_HAS_RUST", True)
    assert input_validator._contains_suspicious("harmless") == "rust verdict"


def test_dispatch_rejects_oversized_real_body() -> None:
    # No content-length header, so the early guard is skipped; the post-read
    # length check rejects the body that exceeds the configured limit.
    async def run() -> Any:
        middleware = InputValidatorMiddleware(app=None, max_body_bytes=10)

        async def call_next(_request: Request) -> JSONResponse:
            return JSONResponse({"ok": True})

        body = b'{"data":"xxxxxxxxxxxxxxxxxxxx"}'

        async def receive() -> dict[str, object]:
            return {"type": "http.request", "body": body, "more_body": False}

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/x",
            "headers": [(b"content-type", b"application/json")],
            "query_string": b"",
        }
        return await middleware.dispatch(Request(scope, receive), call_next)

    response = asyncio.run(run())
    assert response.status_code == 413
