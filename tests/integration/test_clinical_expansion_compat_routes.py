# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compatibility Tests
"""HTTP contract of the standalone-compatible clinical expansion routes.

Audio routes pass real admission, the render queue and sealed custody (``render_client``)
with the service rendering at 2 kHz, so the shortest admitted renders stay small.
"""

from __future__ import annotations

import hashlib
import struct
import time
from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1.clinicalexpansioncompat import ClinicalSessionRequest
from fluctara.expansion.clinical_expansion_compat import (
    CLINICAL_TYPES,
    ClinicalExpansionCompatService,
    get_clinical_expansion_compat_service,
)

_BASE = "/api/v3/clinical-expansion"
_RATE = 2_000


@pytest.fixture
def slow_rate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Render clinical expansion audio at 2 kHz for the duration of a test."""
    monkeypatch.setattr(get_clinical_expansion_compat_service(), "_sample_rate", _RATE)
    yield


def _completed(client: TestClient, response: Response) -> Response:
    """Follow a pending render without resubmitting or losing operation ownership."""
    if response.status_code != 202:
        return response

    operation = response.headers["x-fluctara-operation-id"]
    location = response.headers["location"]
    receipt = response.json()
    assert operation and receipt["operation_id"] == operation
    assert location == f"/api/v1/audio/operations/{operation}"
    assert receipt["state"] == response.headers["x-fluctara-operation-state"]
    pending = {"queued", "waiting", "running"}
    assert receipt["state"] in pending
    deadline = time.monotonic() + 120
    while receipt["state"] in pending:
        remaining = deadline - time.monotonic()
        assert remaining > 0, "Timed out waiting for the clinical render"
        status = client.get(location, params={"wait": min(25, max(1, int(remaining)))})
        assert status.status_code == 200, status.text
        receipt = status.json()
        assert receipt["operation_id"] == operation

    assert receipt["state"] == "completed", receipt["state"]
    result = client.get(f"{location}/result")
    assert result.status_code == 200, result.text
    assert result.headers["x-fluctara-operation-id"] == operation
    assert hashlib.sha256(result.content).hexdigest() == receipt["artifact_sha256"]
    return result


def _wav(
    client: TestClient, response: Response, filename: str, frames: int
) -> np.ndarray[Any, np.dtype[np.int16]]:
    """Check a queued WAV response's headers and format and return its stereo samples."""
    response = _completed(client, response)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-fluctara-operation-id"]
    assert f"filename={filename}" in response.headers["content-disposition"]
    body = response.content
    assert len(body) == 44 + frames * 4 == int(response.headers["content-length"])
    assert struct.unpack("<HHI", body[20:28]) == (1, 2, _RATE)
    return np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2)


def test_status_lists_the_clinical_catalogue(client: TestClient) -> None:
    """Status reports phase 40 with its clinical types, substances and addictions."""
    status = client.get(f"{_BASE}/status")
    assert status.status_code == 200
    data = status.json()
    assert data["available"] is True
    assert data["status"]["phase"] == 40
    assert data["status"]["clinical_types"] == list(CLINICAL_TYPES)
    assert "psilocybin" in data["status"]["psychedelic_substances"]
    assert "nicotine" in data["status"]["addiction_types"]


_MINUTE_ROUTES: list[tuple[str, dict[str, Any] | None, str, str, int]] = [
    (
        "/pain-management",
        {"duration_minutes": 10, "pain_type": "neuropathic", "intensity": 5},
        "",
        "pain_neuropathic_10.0min.wav",
        10,
    ),
    ("/endorphin-release", None, "?duration_minutes=10", "endorphin_release_10.0min.wav", 10),
    (
        "/psychedelic-integration",
        None,
        "?duration_minutes=15&delivery=binaural",
        "integration_15.0min.wav",
        15,
    ),
    (
        "/addiction-support",
        {"duration_minutes": 5, "addiction_type": "nicotine", "protocol": "neuroplasticity"},
        "",
        "addiction_neuroplasticity_5.0min.wav",
        5,
    ),
    (
        "/ptsd-support",
        {"duration_minutes": 10, "protocol": "bilateral", "delivery": "binaural"},
        "",
        "ptsd_bilateral_10.0min.wav",
        10,
    ),
    (
        "/autism-sensory",
        None,
        "?state=understimulated&duration_minutes=5",
        "sensory_understimulated_5.0min.wav",
        5,
    ),
    (
        "/parkinson-gait",
        {"duration_minutes": 5, "target_cadence": 100, "adaptive": True, "starting_cadence": 80},
        "",
        "gait_100bpm_5.0min.wav",
        5,
    ),
]


@pytest.mark.usefixtures("slow_rate")
@pytest.mark.parametrize(("path", "body", "query", "filename", "minutes"), _MINUTE_ROUTES)
def test_audio_routes_render_through_the_queue(
    render_client: TestClient,
    path: str,
    body: dict[str, Any] | None,
    query: str,
    filename: str,
    minutes: int,
) -> None:
    """Each audio route is queued, rendered and returned with its exact declared size."""
    response = render_client.post(
        f"{_BASE}{path}{query}",
        json=body,
        headers={"Idempotency-Key": f"expansion-{path.strip('/')}"},
    )
    _wav(render_client, response, filename, minutes * 60 * _RATE)


@pytest.mark.usefixtures("slow_rate")
def test_psychedelic_session_renders_through_the_queue(render_client: TestClient) -> None:
    """The shortest session is a queued stereo render of one hour."""
    response = render_client.post(
        f"{_BASE}/psychedelic-session",
        json={"substance": "dmt", "duration_hours": 1, "delivery": "binaural"},
        headers={"Idempotency-Key": "expansion-psychedelic"},
    )
    samples = _wav(render_client, response, "psychedelic_dmt_1.0h.wav", 3_600 * _RATE)
    assert not np.array_equal(samples[:, 0], samples[:, 1])


_SESSIONS: list[tuple[str, dict[str, Any], int]] = [
    ("pain_management", {"pain_type": "fibromyalgia"}, 30 * 60),
    ("endorphin_release", {}, 20 * 60),
    ("psychedelic_session", {"substance": "ketamine", "duration_hours": 1}, 3_600),
    ("psychedelic_integration", {}, 30 * 60),
    ("craving_reduction", {"addiction_type": "cannabis"}, 15 * 60),
    ("neuroplasticity", {}, 20 * 60),
    ("vagal_toning", {"intensity": "moderate"}, 30 * 60),
    ("grounding", {"delivery": "binaural"}, 10 * 60),
    ("sensory_regulation", {"state": "overstimulated"}, 15 * 60),
    ("social_anxiety_support", {}, 10 * 60),
    ("gait_entrainment", {"cadence": 90, "cue_type": "drum"}, 20 * 60),
    ("adaptive_gait", {"starting_cadence": 60, "target_cadence": 120}, 15 * 60),
]


@pytest.mark.usefixtures("slow_rate")
@pytest.mark.parametrize(("clinical_type", "params", "seconds"), _SESSIONS)
def test_clinical_session_renders_every_type_through_the_queue(
    render_client: TestClient, clinical_type: str, params: dict[str, Any], seconds: int
) -> None:
    """Every clinical type renders from its validated params with their defaults."""
    response = render_client.post(
        f"{_BASE}/session",
        json={"clinical_type": clinical_type, "params": params},
        headers={"Idempotency-Key": f"expansion-session-{clinical_type}"},
    )
    _wav(render_client, response, f"{clinical_type}.wav", seconds * _RATE)


def test_audio_routes_require_a_key_and_bounded_parameters(render_client: TestClient) -> None:
    """A missing key is 428; every out-of-range or unknown parameter is 422 before admission."""
    assert render_client.post(f"{_BASE}/pain-management", json={}).status_code == 428
    headers = {"Idempotency-Key": "expansion-invalid"}
    invalid: list[tuple[str, dict[str, Any] | None]] = [
        ("/pain-management", {"duration_minutes": 9}),
        ("/pain-management", {"pain_type": "dental"}),
        ("/endorphin-release?duration_minutes=46", None),
        ("/psychedelic-session", {"duration_hours": 6.76}),
        ("/psychedelic-session", {"delivery": "mono"}),
        ("/psychedelic-integration?duration_minutes=14", None),
        ("/addiction-support", {"addiction_type": "sugar"}),
        ("/ptsd-support", {"protocol": "exposure"}),
        ("/autism-sensory?state=bad%0D%0Aheader", None),
        ("/parkinson-gait", {"target_cadence": 151}),
        ("/session", {"clinical_type": "unknown", "params": {}}),
        ("/session", {"clinical_type": "pain_management", "params": {"duration_minutes": None}}),
        ("/session", {"clinical_type": "grounding", "params": {"duration_minutes": 61}}),
        ("/session", {"clinical_type": "gait_entrainment", "params": {"cadence": 39}}),
        ("/session", {"clinical_type": "psychedelic_session", "params": {"duration_hours": 7}}),
    ]
    for path, body in invalid:
        response = render_client.post(f"{_BASE}{path}", json=body, headers=headers)
        assert response.status_code == 422, (path, body, response.text)


def test_session_params_are_completed_and_stripped_of_unused_keys() -> None:
    """Session params keep the fields their type reads, with defaults filled in."""
    gait = ClinicalSessionRequest(
        clinical_type="gait_entrainment", params={"cadence": "90", "x": 1}
    )
    assert gait.params == {
        "duration_minutes": 20.0,
        "cadence": 90,
        "target_cadence": 100,
        "cue_type": "metronome",
    }
    grounding = ClinicalSessionRequest(clinical_type="grounding", params={})
    assert grounding.params == {"duration_minutes": 10.0, "delivery": "amplitude_modulation"}


def test_service_refuses_a_sample_rate_that_cannot_carry_clinical_audio() -> None:
    """Clinical expansion audio needs a sample rate above 1.8 kHz."""
    with pytest.raises(ValueError, match="1800"):
        ClinicalExpansionCompatService(sample_rate=1_800)
    assert ClinicalExpansionCompatService().sample_rate == 44_100
