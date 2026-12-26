# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The signal reading routes need the biometric choice now that demos run on the server
"""The routes that receive heart or brain signals refuse them without ``PUR-BIOMETRIC``.

The app's labs moved to server-made demonstrations, so the routes for real readings can ask for
the choice: the biometrics signal routes, the EVS sample routes, theta–gamma PAC and the closed
loop's own ``ingest``. With the choice given they work as before; the demonstrations need none.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.closedloop.provider import reset_coordinators
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, biometric_choice_required_frame

pytestmark = pytest.mark.usefixtures("pro_members")

_EEG = [float((i % 16) - 8) for i in range(256)]
READING_ROUTES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("/api/v1/biometrics/hrv/add", {"rr_ms": 812.0}),
    ("/api/v1/biometrics/eeg/band_powers", {"signal": _EEG}),
    ("/api/v1/biometrics/eeg/peak_frequency", {"signal": _EEG}),
    ("/api/v1/biometrics/eeg/artifact_check", {"signal": _EEG}),
    (
        "/api/v1/biometrics/coherence",
        {"hrv_signal": [800.0, 810.0, 790.0, 805.0], "eeg_signal": _EEG[:4]},
    ),
    ("/api/v1/evs/sample", {"voltage": 1.5}),
    ("/api/v1/evs/samples", {"voltages": _EEG}),
    ("/api/v1/evs/baseline/sample", {"voltages": _EEG}),
    (
        "/api/v1/protocols/theta-gamma/pac",
        {"signal": _EEG * 4, "sample_rate": 256.0, "theta_hz": 6.0, "gamma_hz": 40.0},
    ),
)


@pytest.fixture(autouse=True)
def _private_rights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private rights store and no closed-loop state for each case."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    reset_coordinators()
    yield
    reset_coordinators()
    reset_rights_store()


def _as(user_id: str, *, granted: bool) -> TestClient:
    """A signed-in client that has, or has not, given the biometric choice."""
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    if granted:
        given = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        )
        assert given.status_code == 200, given.text
    return client


@pytest.mark.parametrize(("path", "body"), READING_ROUTES, ids=[p for p, _ in READING_ROUTES])
def test_a_reading_needs_the_choice(path: str, body: dict[str, Any]) -> None:
    """Without the choice each route answers the shared 403; with it, the route answers 200."""
    refused = _as("signal-routes-no-choice", granted=False).post(path, json=body)
    assert refused.status_code == 403, refused.text
    detail = refused.json()["detail"]
    assert (detail["code"], detail["purpose"]) == ("privacy_choice_required", "PUR-BIOMETRIC")
    allowed = _as("signal-routes-choice", granted=True).post(path, json=body)
    assert allowed.status_code == 200, allowed.text


def test_pac_needs_a_signed_in_caller_and_bounds_its_signal() -> None:
    """The reading PAC route refuses anonymous callers and signals over its bound."""
    path, body = READING_ROUTES[-1]
    assert TestClient(create_app()).post(path, json=body).status_code == 401
    oversized = {**body, "signal": [0.0] * 65537}
    assert (
        _as("signal-routes-oversized", granted=True).post(path, json=oversized).status_code == 422
    )


def _socket(user_id: str, client: TestClient) -> Any:
    return client.websocket_connect(f"/ws/closedloop?token={create_token(user_id, _AUTH_SECRET)}")


def test_the_own_loop_refuses_readings_without_the_choice_and_takes_them_with_it() -> None:
    """Data and frames need the choice; empty data and the demonstration loop do not."""
    user = "closedloop-no-choice"
    client = _as(user, granted=False)
    with _socket(user, client) as ws:
        ws.send_json({"action": "start"})
        assert ws.receive_json() == {"type": "started"}
        ws.send_json({"action": "ingest", "data": {"hr_rr_ms": 812.0}})
        assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED
        ws.send_json({"action": "ingest", "frame": {"stream_id": "ble.hr"}})
        assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED
        ws.send_json({"action": "ingest", "data": {}})
        assert ws.receive_json()["type"] in ("ingested", "adaptation")
        ws.send_json({"action": "start", "demo": True})
        assert ws.receive_json() == {"type": "started"}
        ws.send_json({"action": "demo_ingest", "coherence": 0.6, "step": 1})
        assert ws.receive_json()["source"] == "synthetic"
    granted_user = "closedloop-choice"
    granted = _as(granted_user, granted=True)
    with _socket(granted_user, granted) as ws:
        ws.send_json({"action": "start"})
        assert ws.receive_json() == {"type": "started"}
        ws.send_json({"action": "ingest", "data": {"hr_rr_ms": 812.0}})
        assert ws.receive_json()["type"] in ("ingested", "adaptation")

        withdrawn = granted.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawn.status_code == 200
        assert withdrawn.json() == {"withdrawn": True}

        ws.send_json({"action": "ingest", "data": {"hr_rr_ms": 812.0}})
        refused_data = ws.receive_json()
        assert refused_data == biometric_choice_required_frame("withdrawn")
        assert refused_data["reason"] == "withdrawn"
        ws.send_json({"action": "ingest", "frame": {"stream_id": "ble.hr"}})
        refused_frame = ws.receive_json()
        assert refused_frame == biometric_choice_required_frame("withdrawn")
        assert refused_frame["reason"] == "withdrawn"
        # Empty data carries no reading and continues to be accepted after withdrawal.
        ws.send_json({"action": "ingest", "data": {}})
        assert ws.receive_json()["type"] in ("ingested", "adaptation")

        rest_refused = granted.post(READING_ROUTES[0][0], json=READING_ROUTES[0][1])
        assert rest_refused.status_code == 403
        assert rest_refused.json()["detail"]["reason"] == "withdrawn"
