# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Glucose readings are refused before a session tick
"""REST and the orchestrator socket refuse glucose that cannot be summarised."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.orchestrator import CGM_READING_REFUSED

_USER = "cgm-tick-boundary"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _client() -> TestClient:
    get_rights_store().record_grant(
        _USER,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(_USER, _AUTH_SECRET)}"
    return client


def _payloads() -> tuple[str, ...]:
    """Raw JSON for the readings that overflowed or are not finite.

    The test client refuses NaN and Infinity in ``json=``. The server parser
    accepts those tokens, so the documents are sent as text.
    """
    huge = "9" * 400
    return (
        '{"data":{"cgm_readings":[{"value_mg_dl":1e200},{"value_mg_dl":0}]}}',
        '{"data":{"cgm_readings":[{"value_mg_dl":' + huge + "}]}}",
        '{"data":{"cgm_readings":[{"value_mg_dl":NaN}]}}',
        '{"data":{"cgm_readings":[{"value_mg_dl":Infinity}]}}',
    )


def _socket_payloads() -> tuple[str, ...]:
    """The same readings as tick actions on the orchestrator socket."""
    return tuple(body.replace('{"data":', '{"action":"tick","data":', 1) for body in _payloads())


def test_rest_and_socket_refuse_unusable_glucose_and_leave_the_session_idle() -> None:
    """Each bad reading is a 422 or an error frame, and the socket stays open."""
    client = _client()
    for body in _payloads():
        response = client.post(
            "/api/v1/orchestrator/tick",
            content=body,
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        assert response.json()["detail"] == CGM_READING_REFUSED
    accepted = client.post(
        "/api/v1/orchestrator/tick",
        json={"data": {"cgm_readings": [{"value_mg_dl": 40}, {"value_mg_dl": 100}]}},
    )
    assert accepted.status_code == 200
    assert accepted.json()["state"] == "idle"

    url = f"/ws/orchestrator?token={create_token(_USER, _AUTH_SECRET)}"
    with client.websocket_connect(url) as ws:
        for body in _socket_payloads():
            ws.send_text(body)
            assert ws.receive_json() == {"type": "error", "msg": CGM_READING_REFUSED}
        ws.send_json({"action": "status"})
        status = ws.receive_json()
        assert status["type"] == "status"
        assert status["state"] == "idle"
