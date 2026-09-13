# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol generator audio route tests
"""HTTP contract of the queued ``/api/v1/protocols/{gamma,vagus,hrv,tinnitus}/generate`` routes.

Requests pass real admission, the durable render queue and sealed result custody through
the ``render_client`` fixture; the WAV returned is decoded and checked.
"""

from __future__ import annotations

import struct
from typing import Any

from fastapi.testclient import TestClient

_BASE = "/api/v1/protocols"
_RATE = 44_100


def _assert_wav(response: Any, filename: str, seconds: float, channels: int = 2) -> bytes:
    """Check a queued WAV response's headers and RIFF format, returning its bytes."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-fluctara-operation-id"]
    assert f"filename={filename}" in response.headers["content-disposition"]
    frames = int(_RATE * seconds)
    body: bytes = response.content
    assert len(body) == 44 + frames * 4 == int(response.headers["content-length"])
    assert body[:4] == b"RIFF" and body[8:16] == b"WAVEfmt "
    assert struct.unpack("<HI", body[22:28]) == (channels, _RATE)
    return body


def test_gamma_generate_returns_a_binaural_wav(render_client: TestClient) -> None:
    """The default gamma request is rendered through the queue as a 30 s stereo WAV."""
    response = render_client.post(
        f"{_BASE}/gamma/generate", json={}, headers={"Idempotency-Key": "generate-gamma"}
    )
    body = _assert_wav(response, "protocol_gamma_30.0s.wav", 30.0)
    samples = memoryview(body)[44:].cast("h")
    assert max(abs(value) for value in samples[: 44_100 * 2]) > 0


def test_vagus_generate_returns_the_requested_mode(render_client: TestClient) -> None:
    """A vagus request names its mode in the file and is rendered in full."""
    response = render_client.post(
        f"{_BASE}/vagus/generate",
        json={"duration_s": 5.0, "mode": "anti_inflammatory", "intensity": 0.5},
        headers={"Idempotency-Key": "generate-vagus"},
    )
    _assert_wav(response, "protocol_vagus_anti_inflammatory_5.0s.wav", 5.0)


def test_hrv_generate_returns_a_pacer_wav(render_client: TestClient) -> None:
    """An HRV request is rendered in full."""
    response = render_client.post(
        f"{_BASE}/hrv/generate",
        json={"duration_s": 5.0, "breathing_rate": 5.5},
        headers={"Idempotency-Key": "generate-hrv"},
    )
    _assert_wav(response, "protocol_hrv_5.0s.wav", 5.0)


def test_tinnitus_generate_returns_the_requested_protocol(render_client: TestClient) -> None:
    """A tinnitus request names its protocol in the file and is rendered in full."""
    response = render_client.post(
        f"{_BASE}/tinnitus/generate",
        json={"duration_s": 5.0, "protocol": "masking", "tinnitus_frequency": 6000.0},
        headers={"Idempotency-Key": "generate-tinnitus"},
    )
    _assert_wav(response, "protocol_tinnitus_masking_5.0s.wav", 5.0)


def test_generate_requires_an_idempotency_key(render_client: TestClient) -> None:
    """Without a stable key nothing is admitted or charged."""
    response = render_client.post(f"{_BASE}/hrv/generate", json={"duration_s": 1.0})
    assert response.status_code == 428
    usage = render_client.get("/api/v1/audio/usage").json()
    assert usage["remaining"] == usage["limit"]


def test_generate_replay_returns_the_same_wav_and_charges_one_unit(
    render_client: TestClient,
) -> None:
    """Repeating a request with its key replays the retained WAV."""
    headers = {"Idempotency-Key": "generate-replay"}
    body = {"duration_s": 2.0, "mode": "ssp_inspired"}
    first = render_client.post(f"{_BASE}/vagus/generate", json=body, headers=headers)
    again = render_client.post(f"{_BASE}/vagus/generate", json=body, headers=headers)
    assert first.status_code == again.status_code == 200
    assert again.content == first.content
    usage = render_client.get("/api/v1/audio/usage").json()
    assert usage["remaining"] == usage["limit"] - 1


def test_generate_refuses_durations_and_parameters_outside_their_bounds(
    render_client: TestClient,
) -> None:
    """Over-long renders, sub-audio carriers and unknown modes are refused before admission."""
    headers = {"Idempotency-Key": "generate-bounds"}
    refused = [
        ("/gamma/generate", {"duration_s": 3600.5}),
        ("/gamma/generate", {"carrier_frequency": 10.0}),
        ("/vagus/generate", {"mode": "cardiac"}),
        ("/vagus/generate", {"intensity": 1.5}),
        ("/hrv/generate", {"breathing_rate": 30.0}),
        ("/tinnitus/generate", {"protocol": "silence"}),
        ("/tinnitus/generate", {"notch_width": 10.0}),
    ]
    for path, payload in refused:
        response = render_client.post(f"{_BASE}{path}", json=payload, headers=headers)
        assert response.status_code == 422, (path, payload, response.text)
