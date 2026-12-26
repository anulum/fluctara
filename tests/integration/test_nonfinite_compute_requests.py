# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Non-Finite Compute-Request Numerics Are 422
"""Non-finite client floats into signal/compute request bodies are a 422.

The fNIRS, cross-modal, cymatics, voice-AI and intelligence request models take
client floats that flow into real DSP / PLL control / spectral maths. A plain
Pydantic float accepts JSON ``NaN``/``Infinity`` by default and a single-sided
``gt=0`` bound still admits ``+Infinity``; each model now carries
``model_config = ConfigDict(allow_inf_nan=False)`` so a non-finite value — a
scalar or a ``list[float]`` element — is a ``422`` before it reaches the
computation. Finite requests are unchanged.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

NAN = float("nan")
INF = float("inf")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('compute_user', _AUTH_SECRET)}"
    return c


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
NON_FINITE_CASES = [
    # fNIRS DSP
    (
        "/api/v1/fnirs/analyze/hemodynamics",
        {"raw_intensities": [1.0, NAN], "baseline_intensities": [1.0]},
    ),
    ("/api/v1/fnirs/analyze/signal-quality", {"raw_data": [1.0, 2.0], "sampling_rate": INF}),
    ("/api/v1/fnirs/analyze/activation", {"baseline": NAN, "current": 1.0}),
    ("/api/v1/fnirs/analyze/laterality", {"left": 1.0, "right": INF}),
    # cross-modal PLL control
    ("/api/v1/crossmodal/register", {"modality": "audio", "frequency": NAN}),
    ("/api/v1/crossmodal/master", {"frequency": INF}),
    ("/api/v1/crossmodal/update", {"modality": "audio", "phase": NAN}),
    # cymatics spectral maths
    ("/api/v1/cymatics/chladni", {"frequency": NAN}),
    ("/api/v1/cymatics/lissajous", {"freq_x": INF}),
    ("/api/v1/cymatics/oscilloscope", {"frequencies": [1.0, NAN]}),
    ("/api/v1/cymatics/spectrum", {"frequencies": [1.0, INF]}),
    # voice-AI audio
    ("/api/v1/voiceai/voice/analyze", {"audio_samples": [0.1, NAN]}),
    ("/api/v1/voiceai/soundscape/generate", {"binaural_hz": INF}),
    # intelligence effectiveness / monitor
    ("/api/v1/intelligence/optimize/outcome", {"params": {}, "reward": NAN}),
    ("/api/v1/intelligence/optimize/adapt", {"biometric_state": [0.5, INF]}),
    ("/api/v1/intelligence/monitor/sample", {"session_id": "s1", "heart_rate": NAN}),
]


class TestNonFiniteComputeRequestsAre422:
    @pytest.mark.parametrize(("path", "payload"), NON_FINITE_CASES)
    def test_non_finite_is_422(
        self, client: TestClient, path: str, payload: dict[str, object]
    ) -> None:
        _assert_finite_422(_post(client, path, payload))

    def test_finite_crossmodal_register_succeeds(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/crossmodal/register", json={"modality": "audio", "frequency": 40.0}
        )
        assert resp.status_code == 200

    def test_finite_cymatics_chladni_succeeds(self, client: TestClient) -> None:
        resp = client.post("/api/v1/cymatics/chladni", json={"frequency": 440.0})
        assert resp.status_code == 200
