# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tonal renders name their carrier and its measured level
"""Gamma and vagus renders name their carrier and the level a listener hears it at.

``X-Fluctara-Carrier-Level-dBFS`` must be the level of the file the queue delivers: each test
decodes the delivered WAV and measures it independently (per ear, the loudest Hann-weighted
100 ms sine-equivalent level over the first 10 s, capped at the ear's sample peak, the louder ear
counting). The level never exceeds the render's output peak, also at full intensity on a carrier
whose cycles do not fit a window whole. Renders without a fixed carrier (the HRV guide, tinnitus
noise) name none. A silent or very short stream is measured too.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.audio.carrier_level import carrier_level_dbfs
from fluctara.audio.pcm_stream import PcmWavStream

_BASE = "/api/v1/protocols"
_RATE = 44_100


def _delivered_level_dbfs(body: bytes) -> float:
    """Measure the delivered 16-bit WAV the way the header promises."""
    channels = int.from_bytes(body[22:24], "little")
    samples = np.frombuffer(body[44:], dtype="<i2").reshape(-1, channels) / 32768.0
    window = _RATE // 10
    span = min(samples.shape[0], 10 * _RATE)
    whole = (span // window) * window
    ears = samples[:whole].T.reshape(channels, -1, window)
    taper = np.hanning(window + 2)[1:-1]
    loudest = np.sqrt(2.0 * np.sum(ears**2 * (taper / taper.sum()), axis=2)).max(axis=1)
    peaks = np.abs(samples[:span]).max(axis=0)
    return 20.0 * math.log10(float(np.minimum(loudest, peaks).max()))


def _render(client: TestClient, path: str, body: dict[str, Any], key: str) -> Any:
    response = client.post(f"{_BASE}/{path}", json=body, headers={"Idempotency-Key": key})
    assert response.status_code == 200, response.text
    return response


@pytest.mark.parametrize(
    ("path", "body", "carrier", "peak"),
    [
        ("gamma/generate", {"duration_s": 12.0}, "250", 0.8),
        (
            "gamma/generate",
            {"duration_s": 3.0, "include_binaural": False, "carrier_frequency": 432.5},
            "432.5",
            0.8,
        ),
        (
            "vagus/generate",
            {"duration_s": 12.0, "mode": "anti_inflammatory", "intensity": 0.5},
            "432",
            0.5,
        ),
        (
            "vagus/generate",
            {
                "duration_s": 12.0,
                "mode": "ssp_inspired",
                "delivery": "binaural",
                "carrier_hz": 300.0,
            },
            "300",
            0.7,
        ),
        (
            "vagus/generate",
            {"duration_s": 12.0, "mode": "ssp_inspired", "intensity": 1.0, "carrier_hz": 103},
            "103",
            1.0,
        ),
    ],
)
def test_a_tonal_render_names_its_carrier_and_the_level_it_delivers(
    render_client: TestClient, path: str, body: dict[str, Any], carrier: str, peak: float
) -> None:
    """The header equals the delivered file's level and stays below the render's peak."""
    key = "carrier-" + "".join(ch for ch in f"{path}{carrier}{peak}" if ch.isalnum())
    response = _render(render_client, path, body, key)
    assert response.headers["x-fluctara-carrier-hz"] == carrier
    level = float(response.headers["x-fluctara-carrier-level-dbfs"])
    assert level == pytest.approx(_delivered_level_dbfs(response.content), abs=0.05)
    assert level <= 20.0 * math.log10(peak) + 0.005


@pytest.mark.parametrize(
    ("path", "body"),
    [("hrv/generate", {"duration_s": 2.0}), ("tinnitus/generate", {"duration_s": 2.0})],
)
def test_a_render_without_a_fixed_carrier_names_none(
    render_client: TestClient, path: str, body: dict[str, Any]
) -> None:
    """The breathing guide glides and tinnitus sounds are noise: no carrier level is offered."""
    response = _render(render_client, path, body, "carrier-none-" + path.split("/")[0])
    assert "x-fluctara-carrier-level-dbfs" not in response.headers
    assert "x-fluctara-carrier-hz" not in response.headers


def _stream(signal: np.ndarray, peak: float | None, *, linked: bool = False) -> PcmWavStream:
    """Measure ``signal`` (channels × frames) as a stream in two blocks."""

    def blocks() -> Iterator[np.ndarray]:
        half = signal.shape[1] // 2
        yield signal[:, :half]
        yield signal[:, half:]

    return PcmWavStream.measure(
        sample_rate=_RATE,
        frame_count=signal.shape[1],
        channels=signal.shape[0],
        peak=peak,
        blocks=blocks,
        linked=linked,
    )


def test_a_silent_render_has_no_level() -> None:
    """Silence is reported as no level, not as minus infinity."""
    assert carrier_level_dbfs(_stream(np.zeros((1, _RATE)), None)) is None


def test_a_render_shorter_than_one_window_is_measured_whole() -> None:
    """A 50 ms tone at amplitude 0.5 measures 0.5, about −6 dBFS."""
    t = np.arange(_RATE // 20) / _RATE
    tone = 0.5 * np.sin(2 * np.pi * 1000.0 * t)[np.newaxis, :]
    assert carrier_level_dbfs(_stream(tone, None)) == pytest.approx(20 * math.log10(0.5), abs=0.01)


def test_the_stream_scale_and_the_louder_ear_count() -> None:
    """With one shared scale to a 0.8 peak, the louder ear reports 0.8, not its quieter partner."""
    t = np.arange(2 * _RATE) / _RATE
    pair = np.stack((0.2 * np.sin(2 * np.pi * 500.0 * t), 0.1 * np.sin(2 * np.pi * 540.0 * t)))
    level = carrier_level_dbfs(_stream(pair, 0.8, linked=True))
    assert level == pytest.approx(20 * math.log10(0.8), abs=0.01)
