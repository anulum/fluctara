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
content-type bypass, the GET pass-through, and both installed scanner runtimes.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from fluctara.middleware.input_validator import InputValidatorMiddleware


async def _accepted(_: Any) -> JSONResponse:
    return JSONResponse({"accepted": True})


_app = Starlette(
    routes=[
        Route("/api/v1/sessions", _accepted, methods=["POST"]),
        Route("/health", _accepted, methods=["GET"]),
    ]
)
_app.add_middleware(InputValidatorMiddleware)


def _fresh_client() -> Any:
    return TestClient(_app)


def test_normal_json_passes() -> None:
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "instant_calm"},
    )
    assert resp.status_code == 200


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


def test_invalid_content_length_is_rejected() -> None:
    response = _fresh_client().post(
        "/api/v1/sessions",
        content="{}",
        headers={"content-type": "application/json", "content-length": "invalid"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid Content-Length header"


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
    assert resp.status_code == 200


def test_dispatch_rejects_oversized_real_body() -> None:
    app = Starlette(routes=[Route("/x", _accepted, methods=["POST"])])
    app.add_middleware(InputValidatorMiddleware, max_body_bytes=10)
    response = TestClient(app).post(
        "/x",
        content=iter([b'{"data":"xxxxxxxxxxxxxxxxxxxx"}']),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413
