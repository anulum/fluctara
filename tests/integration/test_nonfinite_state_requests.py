# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Non-Finite Spatial/Federated/Control Request Numerics Are 422
"""Non-finite client floats into spatial/federated/control request bodies are 422.

The WebXR spatial, federated-learning, multi-person, SCPN-control, live-monitor
and cosmic request models take client floats that drive spatial state,
differential-privacy aggregation, physics/control loops or astronomical maths. A
plain Pydantic float accepts JSON ``NaN``/``Infinity`` by default, so each model
now carries ``model_config = ConfigDict(allow_inf_nan=False)`` — a non-finite
value, including one nested in a ``list[float]`` / ``list[list[float]]`` or a
``dict[str, float]``, is a ``422`` before it corrupts shared state or the
computation. A ``finite_number`` validation error is present even when the
minimal payload omits other required fields.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

NAN = float("nan")
INF = float("inf")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('state_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _operator_validation_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run stateful request validation under the actual configured operator role."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "state_user")


def _post(client: TestClient, path: str, payload: dict[str, object]) -> Response:
    value: Response = client.post(
        path,
        content=json.dumps(payload, allow_nan=True).encode(),
        headers={"content-type": "application/json"},
    )
    return value


def _assert_finite_422(resp: Response) -> None:
    assert resp.status_code == 422
    assert any(err["type"] == "finite_number" for err in resp.json()["detail"])


# (path, non-finite payload) — one per changed request model.
CASES = [
    # WebXR spatial state (position / gaze / nested joints / biometric)
    (
        "/api/v3/webxr/session/s1/pose",
        {"position": [NAN, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0]},
    ),
    ("/api/v3/webxr/session/s1/hand", {"hand": "left", "joints": [[NAN, 0.0, 0.0]]}),
    (
        "/api/v3/webxr/session/s1/eye",
        {"gaze_origin": [NAN, 0.0, 0.0], "gaze_direction": [0.0, 0.0, 1.0]},
    ),
    ("/api/v3/webxr/session/s1/biometrics", {"hrv_rmssd": INF}),
    # Federated learning — differential-privacy params + model weights
    ("/api/v1/federated/aggregate", {"epsilon": NAN}),  # GlobalSyncRequest
    (
        "/api/v1/federated/aggregate",  # nested LocalUpdate
        {
            "updates": [{"protocol_id": "p", "parameters": {}, "evs_score": NAN}],
            "epsilon": 1.0,
            "delta": 1e-5,
            "clip_norm": 1.0,
        },
    ),
    ("/api/v1/federated/rounds/r1/submit", {"weights": [1.0, NAN]}),  # RoundSubmit
    ("/api/v1/federated/stats/private", {"values": [1.0, INF]}),  # PrivateStatRequest
    # Multi-person session biometrics
    ("/api/v2/multiperson/rooms/r1/biometrics", {"heart_rate": NAN}),
    # SCPN physics/control init
    ("/api/v3/scpn/init", {"dt": NAN}),
    # Live monitor telemetry
    ("/api/v2/monitor/session/s1/sample", {"hrv_rmssd": NAN}),
    ("/api/v2/monitor/baseline", {"avg_hrv_sdnn": INF}),
    # Cosmic astronomical maths
    ("/api/v1/cosmic/chart", {"hour": NAN}),
    ("/api/v1/cosmic/transits", {"orb_factor": INF}),
]


class TestNonFiniteStateRequestsAre422:
    @pytest.mark.parametrize(("path", "payload"), CASES)
    def test_non_finite_is_422(
        self, client: TestClient, path: str, payload: dict[str, object]
    ) -> None:
        _assert_finite_422(_post(client, path, payload))

    def test_finite_cosmic_chart_succeeds(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/cosmic/chart",
            json={
                "year": 2026,
                "month": 7,
                "day": 18,
                "hour": 12.0,
                "latitude": 0.0,
                "longitude": 0.0,
            },
        )
        assert resp.status_code == 200

    def test_finite_scpn_init_succeeds(self, client: TestClient) -> None:
        resp = client.post("/api/v3/scpn/init", json={"dt": 0.01})
        assert resp.status_code in (200, 201)
