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


def test_normal_json_passes():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "instant_calm"},
    )
    # Should not be rejected by input validator (may 200 or 422 depending on route)
    assert resp.status_code != 400 or "script" not in resp.json().get("detail", "").lower()


def test_script_tag_rejected():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "<script>alert(1)</script>"},
    )
    assert resp.status_code == 400
    assert "script" in resp.json()["detail"].lower()


def test_event_handler_rejected():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "test onload=alert(1)"},
    )
    assert resp.status_code == 400
    assert "event handler" in resp.json()["detail"].lower()


def test_sql_injection_rejected():
    client = _fresh_client()
    resp = client.post(
        "/api/v1/sessions",
        json={"protocol_id": "x UNION SELECT * FROM users"},
    )
    assert resp.status_code == 400
    assert "SQL" in resp.json()["detail"]


def test_oversized_body_rejected():
    client = _fresh_client()
    big_payload = "x" * (1_048_577)
    resp = client.post(
        "/api/v1/sessions",
        content=big_payload,
        headers={"content-type": "application/json", "content-length": str(len(big_payload))},
    )
    assert resp.status_code == 413


def test_get_requests_not_validated():
    client = _fresh_client()
    resp = client.get("/health")
    assert resp.status_code == 200
