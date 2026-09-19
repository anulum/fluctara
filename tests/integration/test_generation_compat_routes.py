# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Generation Compatibility Routes
"""Legacy CCW generation routes: blueprints and queued multi-carrier and multichannel renders.

Render routes pass real admission, the render queue and sealed custody (``render_client``).
The shortest admitted renders (one minute) are small enough to render inside the route's
wait for completion with or without the compiled engine.
"""

from __future__ import annotations

import io
import json
import struct
import wave
import zipfile
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

_CARRIERS = [
    {"carrier_hz": 400.0, "beat_hz": 10.0, "amplitude": 0.8},
    {"carrier_hz": 432.0, "beat_hz": 7.83, "audio_type": "isochronic", "duty_cycle": 0.4},
    {"carrier_hz": 528.0, "beat_hz": 40.0, "audio_type": "hybrid", "enabled": True},
    {"carrier_hz": 639.0, "beat_hz": 6.0, "enabled": False},
]


def _zip(response: Any) -> dict[str, bytes]:
    """Check a queued ZIP response and return its members after the CRC checks."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["x-fluctara-operation-id"]
    assert len(response.content) == int(response.headers["content-length"])
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        return {name: archive.read(name) for name in archive.namelist()}


def test_quick_generate_returns_blueprint(client: TestClient) -> None:
    """A quick generation returns a blueprint for the requested goal."""
    response = client.post(
        "/quick-generate",
        json={
            "goal": "focus",
            "user_id": "compat_quick",
            "duration_minutes": 10,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "generated"
    assert "blueprint" in body
    assert body["blueprint"]["goal"] == "focus"


def test_generate_preset_returns_blueprint(client: TestClient) -> None:
    """A preset generation returns a blueprint named after the preset."""
    response = client.post(
        "/generate-preset",
        json={
            "preset_name": "legacy_focus",
            "goal": "focus",
            "duration_minutes": 20,
            "carrier_frequency": 432.0,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "generated"
    assert body["blueprint"]["goal"] == "focus"
    assert body["blueprint"]["user_id"] == "legacy_focus"


def test_multicarrier_renders_a_stereo_session_through_the_queue(
    render_client: TestClient,
) -> None:
    """Enabled carriers render one 16-bit stereo WAV whose loudest sample is the master level."""
    response = render_client.post(
        "/generate-multicarrier",
        json={
            "carriers": _CARRIERS,
            "duration_minutes": 1,
            "sample_rate": 22050,
            "bit_depth": 16,
            "mixing_strategy": "fibonacci",
            "master_amplitude": 0.5,
        },
        headers={"Idempotency-Key": "legacy-multicarrier"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert "filename=multicarrier_3_carriers_1.0min.wav" in response.headers["content-disposition"]
    body = response.content
    frames = 22050 * 60
    assert len(body) == 44 + frames * 4 == int(response.headers["content-length"])
    assert struct.unpack("<HHI", body[20:28]) == (1, 2, 22050)
    samples = np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2)
    assert int(np.abs(samples).max()) == int(0.5 * 32767)
    assert samples[0].tolist() == [0, 0]
    assert render_client.get("/api/v1/audio/usage").json()["completed"] == 1


def test_multichannel_renders_ears_body_and_array_stems(render_client: TestClient) -> None:
    """Body layer and element targeting reach the manifest; every stem is a valid WAV."""
    response = render_client.post(
        "/generate-multichannel",
        json={
            "ear_carrier_hz": 300,
            "ear_beat_hz": 6,
            "body_channels": [
                {"metatron_node": "head_crown", "carrier_hz": 936, "element": "Fire"},
                {"metatron_node": "core_torso", "enabled": False},
                {"metatron_node": "pelvis_root", "waveform": "fm", "scpn_layer": "L4"},
            ],
            "ultrasonic_channels": [{"metatron_node": "lower_limb_distal", "ultrasonic_hz": 25000}],
            "duration_minutes": 1,
            "sample_rate": 22050,
            "bit_depth": 16,
            "scpn_layer_targeting": "L2",
        },
        headers={"Idempotency-Key": "legacy-multichannel"},
    )
    members = _zip(response)
    assert list(members) == [
        "ears_stereo.wav",
        "bc_head_crown_0.wav",
        "bc_pelvis_root_2.wav",
        "us_lower_limb_distal_0.wav",
        "manifest.json",
    ]
    manifest = json.loads(members["manifest.json"])
    assert [channel["modulation_hz"] for channel in manifest["body_channels"]] == [20.0, 4.0]
    with wave.open(io.BytesIO(members["us_lower_limb_distal_0.wav"])) as array:
        assert (array.getnchannels(), array.getframerate(), array.getnframes()) == (
            1,
            192_000,
            192_000 * 60,
        )
    with wave.open(io.BytesIO(members["ears_stereo.wav"])) as ears:
        assert (ears.getnchannels(), ears.getframerate(), ears.getsampwidth()) == (2, 22050, 2)


def test_full_body_renders_the_original_layout_from_query_parameters(
    render_client: TestClient,
) -> None:
    """Ears and the seven body regions with their default carriers and element harmonics."""
    response = render_client.post(
        "/generate-multichannel/full-body?duration_minutes=1&scpn_layer=L3",
        headers={"Idempotency-Key": "legacy-full-body"},
    )
    members = _zip(response)
    assert "filename=full_body_1.0min.zip" in response.headers["content-disposition"]
    manifest = json.loads(members["manifest.json"])
    assert manifest["files"] == [
        "ears_stereo.wav",
        "bc_core_torso_0.wav",
        "bc_head_crown_0.wav",
        "bc_upper_limb_proximal_0.wav",
        "bc_upper_limb_distal_0.wav",
        "bc_pelvis_root_0.wav",
        "bc_lower_limb_proximal_0.wav",
        "bc_lower_limb_distal_0.wav",
    ]
    torso = manifest["body_channels"][0]
    assert (torso["carrier_hz"], torso["modulation_hz"]) == (256.0, pytest.approx(7.83 * 1.5))
    assert manifest["bit_depth"] == 32 and manifest["ear_channels"]["sample_rate"] == 44100


def test_render_routes_require_a_key_and_renderable_parameters(render_client: TestClient) -> None:
    """A missing key is 428; unknown values, silent sessions and WAVs beyond 4 GiB are 422."""
    assert (
        render_client.post("/generate-multicarrier", json={"carriers": _CARRIERS}).status_code
        == 428
    )
    headers = {"Idempotency-Key": "legacy-invalid"}
    single = [{"carrier_hz": 400.0, "beat_hz": 10.0}]
    for path, body in (
        ("/generate-multicarrier", {"carriers": [{**single[0], "audio_type": "chaos"}]}),
        ("/generate-multicarrier", {"carriers": [{**single[0], "enabled": False}]}),
        ("/generate-multicarrier", {"carriers": single, "mixing_strategy": "random"}),
        ("/generate-multicarrier", {"carriers": single, "bit_depth": 8}),
        (
            "/generate-multicarrier",
            {"carriers": single, "duration_minutes": 360, "sample_rate": 96000},
        ),
        ("/generate-multichannel", {"body_channels": [{"metatron_node": "tail"}]}),
        (
            "/generate-multichannel",
            {"body_channels": [{"metatron_node": "head_crown", "waveform": "noise"}]},
        ),
        ("/generate-multichannel", {"scpn_layer_targeting": "L17"}),
        ("/generate-multichannel", {"ear_enabled": False}),
        (
            "/generate-multichannel",
            {
                "ear_enabled": False,
                "ultrasonic_channels": [{"metatron_node": "head_crown", "ultrasonic_hz": 20000}],
                "duration_minutes": 94,
            },
        ),
    ):
        response = render_client.post(path, json=body, headers=headers)
        assert response.status_code == 422, (path, body, response.text)
    for query in (
        "duration_minutes=94&include_ultrasonic=true",
        "duration_minutes=360",
        "scpn_layer=L0",
    ):
        response = render_client.post(f"/generate-multichannel/full-body?{query}", headers=headers)
        assert response.status_code == 422, (query, response.text)
    assert render_client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_render_routes_refuse_anonymous_callers() -> None:
    """Rendering needs an authenticated caller."""
    from fluctara.server import create_app

    anonymous = TestClient(create_app())
    response = anonymous.post(
        "/generate-multichannel/full-body", headers={"Idempotency-Key": "legacy-anonymous"}
    )
    assert response.status_code == 401
