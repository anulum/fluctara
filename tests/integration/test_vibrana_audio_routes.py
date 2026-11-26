# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA audio route tests
"""HTTP contract of the queued ``POST /api/v1/vibrana/audio`` route.

Renders pass real admission, the render queue and sealed custody (``render_client``).
"""

from __future__ import annotations

import struct

import numpy as np
from fastapi.testclient import TestClient

_PATH = "/api/v1/vibrana/audio"


def test_audio_is_rendered_from_the_request_through_the_queue(render_client: TestClient) -> None:
    """A 24-bit healing render returns a stereo WAV of the declared length and format."""
    response = render_client.post(
        _PATH,
        json={"duration_s": 1.0, "sample_rate": 8000, "bit_depth": 24, "mode": "healing"},
        headers={"Idempotency-Key": "vibrana-healing"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["x-fluctara-operation-id"]
    assert "filename=vibrana_healing_1.0s.wav" in response.headers["content-disposition"]
    body = response.content
    assert len(body) == 44 + 8000 * 6 == int(response.headers["content-length"])
    assert struct.unpack("<HHIIHH", body[20:36]) == (1, 2, 8000, 48000, 6, 24)


def test_audio_does_not_depend_on_shared_engine_configuration(render_client: TestClient) -> None:
    """Configuring the shared engine to another mode does not change a render's sound."""
    body = {"duration_s": 0.5, "sample_rate": 8000, "mode": "meditation"}
    first = render_client.post(_PATH, json=body, headers={"Idempotency-Key": "vibrana-before"})
    assert (
        render_client.post("/api/v1/vibrana/configure", json={"mode": "cosmic"}).status_code == 200
    )
    second = render_client.post(_PATH, json=body, headers={"Idempotency-Key": "vibrana-after"})
    assert first.status_code == second.status_code == 200
    assert first.content == second.content


def test_focus_mode_is_an_audible_binaural_beat(render_client: TestClient) -> None:
    """Focus is a 14 Hz beat on its 112 Hz octave carrier, not inaudible 14 Hz and 18 Hz tones."""
    response = render_client.post(
        _PATH,
        json={"duration_s": 1.0, "sample_rate": 8000, "mode": "focus"},
        headers={"Idempotency-Key": "vibrana-focus"},
    )
    assert response.status_code == 200, response.text
    samples = np.frombuffer(response.content[44:], dtype="<i2").reshape(-1, 2).astype(float)
    frequencies = np.fft.rfftfreq(samples.shape[0], d=1 / 8000)
    peaks = [
        float(frequencies[int(np.argmax(np.abs(np.fft.rfft(samples[:, ear]))))]) for ear in (0, 1)
    ]
    assert peaks == [112.0, 126.0]  # the carrier in one ear, carrier + 14 Hz beat in the other
    assert int(np.max(np.abs(samples))) == int(np.float32(0.8) * 32767)


def test_audio_requires_an_idempotency_key_and_valid_parameters(
    render_client: TestClient,
) -> None:
    """A missing key is 428; an unknown mode or out-of-range strength is 422."""
    assert render_client.post(_PATH, json={"duration_s": 0.5}).status_code == 428
    headers = {"Idempotency-Key": "vibrana-invalid"}
    assert render_client.post(_PATH, json={"mode": "stellar"}, headers=headers).status_code == 422
    assert (
        render_client.post(_PATH, json={"field_strength": 1.5}, headers=headers).status_code == 422
    )
