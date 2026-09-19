# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive Compat Routes Tests
"""HTTP contract of the /api/v3/immersive/* compatibility routes.

Audio routes pass real admission, the render queue and sealed custody (``render_client``)
with the service rendering at 16.1 kHz, so the shortest admitted renders stay small. The
journey route renders the tonal space scene: scenes with brown noise take longer without
the compiled engine and could outlast the route's wait for completion.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.immersive.compat import get_immersive_compat_service

_BASE = "/api/v3/immersive"
_RATE = 16_100


@pytest.fixture
def slow_rate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Render immersive audio at 16.1 kHz for the duration of a test."""
    monkeypatch.setattr(get_immersive_compat_service(), "_sample_rate", _RATE)
    yield


def _wav(response: Any, filename: str, minutes: float) -> np.ndarray[Any, np.dtype[np.int16]]:
    """Check a queued WAV response's headers and format and return its stereo samples."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-fluctara-operation-id"]
    assert f"filename={filename}" in response.headers["content-disposition"]
    frames = int(_RATE * minutes * 60.0)
    body = response.content
    assert len(body) == 44 + frames * 4 == int(response.headers["content-length"])
    assert struct.unpack("<HHI", body[20:28]) == (1, 2, _RATE)
    return np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2)


def test_status_lists_every_supported_choice(client: TestClient) -> None:
    """Status reports phase 38, the render sample rate and every choice."""
    response = client.get(f"{_BASE}/status")
    assert response.status_code == 200
    body = response.json()
    assert body["phase"] == 38 and body["available"] is True
    assert body["sample_rate"] == get_immersive_compat_service().sample_rate
    assert body["supported"]["asmr_triggers"] == [
        "tapping",
        "scratching",
        "water",
        "rain",
        "whisper",
        "nature",
        "fire",
    ]


_RENDERS: list[tuple[str, dict[str, Any], str, float, bool]] = [
    (
        "/spatial-audio",
        {"duration_minutes": 1, "journey_type": "random_walk", "base_frequency": 220},
        "spatial_random_walk_1.0min.wav",
        1.0,
        False,
    ),
    (
        "/colored-noise",
        {"duration_minutes": 1, "noise_color": "grey", "volume": 0.4},
        "grey_noise_1.0min.wav",
        1.0,
        True,
    ),
    (
        "/asmr",
        {"duration_minutes": 5, "trigger_type": "whisper", "intensity": 0.5},
        "asmr_whisper_5.0min.wav",
        5.0,
        True,
    ),
    (
        "/journey",
        {"duration_minutes": 10, "theme": "space", "intensity": 0.6},
        "journey_space_10.0min.wav",
        10.0,
        False,
    ),
]


@pytest.mark.usefixtures("slow_rate")
@pytest.mark.parametrize(("path", "body", "filename", "minutes", "mono"), _RENDERS)
def test_audio_routes_render_through_the_queue(
    render_client: TestClient,
    path: str,
    body: dict[str, Any],
    filename: str,
    minutes: float,
    mono: bool,
) -> None:
    """Each audio route is queued, rendered and returned with its exact declared size."""
    response = render_client.post(
        f"{_BASE}{path}", json=body, headers={"Idempotency-Key": f"immersive-{path.strip('/')}"}
    )
    samples = _wav(response, filename, minutes)
    assert np.array_equal(samples[:, 0], samples[:, 1]) is mono


def test_audio_routes_require_a_key_and_bounded_parameters(render_client: TestClient) -> None:
    """A missing key is 428; out-of-range and unknown values are 422 before admission."""
    assert render_client.post(f"{_BASE}/asmr", json={}).status_code == 428
    headers = {"Idempotency-Key": "immersive-invalid"}
    for path, body in (
        ("/spatial-audio", {"journey_type": "INVALID"}),
        ("/spatial-audio", {"base_frequency": 49}),
        ("/colored-noise", {"duration_minutes": 121}),
        ("/colored-noise", {"noise_color": "green"}),
        ("/asmr", {"trigger_type": "silence"}),
        ("/asmr", {"duration_minutes": 4}),
        ("/journey", {"theme": "desert"}),
        ("/journey", {"intensity": 0.2}),
    ):
        response = render_client.post(f"{_BASE}{path}", json=body, headers=headers)
        assert response.status_code == 422, (path, body, response.text)


def test_audio_routes_refuse_anonymous_callers() -> None:
    """Rendering needs an authenticated caller."""
    from fluctara.server import create_app

    anonymous = TestClient(create_app())
    response = anonymous.post(
        f"{_BASE}/colored-noise", json={}, headers={"Idempotency-Key": "immersive-anonymous"}
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("frequency", "low_shelf", "amplitude"), [(100, 3.0, 0.7), (175, 1.5, 0.7), (400, 1.5, 0.6)]
)
def test_bone_conduction_advice_follows_the_base_frequency(
    client: TestClient, frequency: int, low_shelf: float, amplitude: float
) -> None:
    """Low frequencies get a stronger low shelf; high ones a lower amplitude."""
    response = client.get(f"{_BASE}/bone-conduction/optimize?base_frequency={frequency}")
    assert response.status_code == 200
    body = response.json()
    assert body["recommended_eq"]["low_shelf_db"] == low_shelf
    assert body["recommended_amplitude"] == amplitude


def test_bone_conduction_refuses_frequencies_outside_its_window(client: TestClient) -> None:
    """The query is bounded to 50–500 Hz."""
    assert client.get(f"{_BASE}/bone-conduction/optimize?base_frequency=10").status_code == 422
