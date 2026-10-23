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

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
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


async def _count_stream(request: Request) -> JSONResponse:
    """Observe exact raw transport bytes after the middleware's declared-size decision."""
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
    return JSONResponse({"received": size})


@pytest.mark.parametrize("content_type", ["application/zip", "application/zip;name=form.json"])
def test_explicit_streamed_zip_preserves_actual_bytes_and_its_declared_bound(
    content_type: str,
) -> None:
    """Leave binary scanning to the bounded destination while admitting its larger profile."""
    app = Starlette(routes=[Route("/import", _count_stream, methods=["POST"])])
    app.add_middleware(
        InputValidatorMiddleware, max_body_bytes=10, streamed_zip_paths={"/import": 20}
    )
    client = TestClient(app)
    raw = b"<script />x"
    assert len(raw) > 10
    response = client.post("/import", content=raw, headers={"content-type": content_type})
    assert response.status_code == 200 and response.json() == {"received": len(raw)}
    response = client.post("/import", content=raw * 2, headers={"content-type": content_type})
    assert response.status_code == 413


@pytest.mark.parametrize(
    "path,method,content_type",
    [
        ("/other", "POST", "application/zip"),
        ("/import", "PUT", "application/zip"),
        ("/import", "PATCH", "application/zip"),
        ("/import", "POST", "application/json"),
        ("/import/", "POST", "application/zip"),
    ],
)
def test_binary_profile_does_not_raise_other_path_method_or_json_limits(
    path: str, method: str, content_type: str
) -> None:
    """The explicit streaming allowance never widens the existing text or unrelated route policy."""
    app = Starlette(routes=[Route("/import", _count_stream, methods=["POST", "PUT", "PATCH"])])
    app.add_middleware(
        InputValidatorMiddleware, max_body_bytes=10, streamed_zip_paths={"/import": 20}
    )
    response = TestClient(app).request(
        method, path, content=b"x" * 11, headers={"content-type": content_type}
    )
    assert response.status_code == 413
