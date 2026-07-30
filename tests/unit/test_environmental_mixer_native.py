# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native environmental mixer parity tests
"""Golden PyO3 execution of the authoritative environmental mixer."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

fluctara_engine = pytest.importorskip("fluctara_engine")
native_mix_object = getattr(fluctara_engine, "py_mix_environmental_soundscape", None)
if native_mix_object is None:
    pytest.skip("installed extension predates environmental mixer", allow_module_level=True)
native_mix = cast(
    Callable[[list[list[float]], str], tuple[list[list[float]], list[list[float]], str]],
    native_mix_object,
)
native_verify_object = getattr(fluctara_engine, "py_verify_environmental_mix_receipt", None)
if native_verify_object is None:
    pytest.skip("installed extension predates receipt verifier", allow_module_level=True)
native_verify = cast(Callable[[str], bool], native_verify_object)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "environmental_mixer_golden_v1.json"


def _request(frames: int) -> dict[str, Any]:
    return {
        "schema_version": "fluctara.environmental_mix.v1",
        "source": {
            "kind": "rain",
            "source_id": "golden-rain",
            "source_version": "fluctara-procedural-environment-v1",
            "seed": 42,
        },
        "sample_rate_hz": 48_000,
        "start_frame": 12_345,
        "frame_count": frames,
        "carrier_gain_db": 0.0,
        "bed_gain_db": -36.0,
        "true_peak_ceiling_dbtp": -1.0,
        "channel_map": ["left_ear", "right_ear"],
        "bed_routes": [
            {"source_channel": 0, "output_channel": 0, "gain_db": 0.0},
            {"source_channel": 0, "output_channel": 1, "gain_db": 0.0},
        ],
        "probes": [
            {
                "probe_id": "golden-binaural",
                "kind": "binaural",
                "channels": [0, 1],
                "carrier_hz": 400.0,
                "secondary_carrier_hz": 410.0,
                "modulation_hz": None,
                "spectral_half_width_hz": 2.0,
                "min_spectral_margin_db": 6.0,
                "min_temporal_margin_db": None,
            }
        ],
        "crossfade": None,
    }


def _carrier(frames: int) -> list[list[float]]:
    sample = np.arange(frames, dtype=np.float64) / 48_000.0
    return [
        (0.2 * np.sin(2.0 * np.pi * 400.0 * sample + 0.3)).astype(np.float32).tolist(),
        (0.2 * np.sin(2.0 * np.pi * 410.0 * sample + 0.3)).astype(np.float32).tolist(),
    ]


def test_native_environmental_mix_matches_golden_receipt() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    frames = int(fixture["frames"])
    output, environmental, receipt_json = native_mix(
        _carrier(frames), json.dumps(_request(frames), separators=(",", ":"), sort_keys=True)
    )
    receipt = json.loads(receipt_json)
    assert len(output) == len(environmental) == 2
    assert receipt["passed"] is True
    assert receipt["algorithm"] == "fluctara-environmental-integrity-v1"
    assert receipt["boundary"] == ("not_audibility_efficacy_unchanged_impact_or_hardware_evidence")
    assert {
        "request_sha256": receipt["request_sha256"],
        "carrier_sha256": receipt["carrier"]["sha256"],
        "environmental_sha256": receipt["environmental"]["sha256"],
        "composite_sha256": receipt["composite"]["sha256"],
        "receipt_sha256": receipt["receipt_sha256"],
    } == fixture["sha256"]
    assert native_verify(receipt_json) is True
    receipt["source"]["seed"] += 1
    assert native_verify(json.dumps(receipt, separators=(",", ":"), sort_keys=True)) is False


def test_native_environmental_mix_replays_exactly() -> None:
    frames = 4096
    config = json.dumps(_request(frames), separators=(",", ":"), sort_keys=True)
    first = native_mix(_carrier(frames), config)
    second = native_mix(_carrier(frames), config)
    assert first == second


def test_native_production_route_emits_separable_receipted_audio() -> None:
    from fluctara.api.v1.audio import router

    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).post(
        "/api/v1/audio/environmental-mix",
        json={
            "protocol_type": "binaural",
            "duration_s": 0.25,
            "sample_rate": 48_000,
            "bit_depth": 24,
            "soundscape_kind": "forest",
            "seed": 19,
            "bed_gain_db": -36.0,
        },
    )
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        receipt = json.loads(archive.read("environmental_mix_receipt.json"))
        assert receipt["passed"] is True
        assert receipt["source"]["kind"] == "forest"
        assert receipt["source"]["source_id"] == "procedural-forest"
        assert receipt["carrier"]["sha256"] != receipt["environmental"]["sha256"]
        assert receipt["composite"]["sha256"] not in {
            receipt["carrier"]["sha256"],
            receipt["environmental"]["sha256"],
        }
        assert archive.read("composite.wav")[:4] == b"RIFF"
    assert response.headers["x-fluctara-environmental-receipt-sha256"] == receipt["receipt_sha256"]


def _dominant_frequency(samples: np.ndarray[Any, Any], sample_rate: int) -> float:
    window = np.hanning(samples.size)
    spectrum = np.abs(np.fft.rfft(samples * window))
    frequencies = np.fft.rfftfreq(samples.size, 1.0 / sample_rate)
    return float(frequencies[int(np.argmax(spectrum))])


@pytest.mark.parametrize(
    ("extension", "codec_args", "minimum_correlation"),
    [
        ("flac", ["-c:a", "flac"], 0.99999),
        ("opus", ["-c:a", "libopus", "-b:a", "192k"], 0.97),
    ],
)
def test_decoded_codec_path_retains_carrier_bins_as_separate_observation(
    tmp_path: Path,
    extension: str,
    codec_args: list[str],
    minimum_correlation: float,
) -> None:
    """Observe a real codec round-trip without promoting the render receipt."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is required for decoded codec observations")

    from fluctara.audio.synthesizer import stereo_to_wav_bytes

    frames = 48_000
    output, _, receipt_json = native_mix(
        _carrier(frames),
        json.dumps(_request(frames), separators=(",", ":"), sort_keys=True),
    )
    receipt = json.loads(receipt_json)
    assert receipt["passed"] is True
    reference = np.column_stack(output).astype(np.float32)
    wav_path = tmp_path / "reference.wav"
    encoded_path = tmp_path / f"roundtrip.{extension}"
    wav_path.write_bytes(stereo_to_wav_bytes(reference[:, 0], reference[:, 1], 48_000, 32))
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(wav_path),
            *codec_args,
            str(encoded_path),
        ],
        check=True,
    )
    decoded_bytes = subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(encoded_path),
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ar",
            "48000",
            "-ac",
            "2",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
    ).stdout
    decoded = np.frombuffer(decoded_bytes, dtype=np.float32).reshape(-1, 2)
    frames_compared = min(reference.shape[0], decoded.shape[0])
    assert frames_compared == frames
    for channel, expected_hz in ((0, 400.0), (1, 410.0)):
        assert abs(_dominant_frequency(decoded[:, channel], 48_000) - expected_hz) <= 1.0
        correlation = float(
            np.corrcoef(reference[:frames_compared, channel], decoded[:frames_compared, channel])[
                0, 1
            ]
        )
        assert correlation >= minimum_correlation
    assert receipt["boundary"] == ("not_audibility_efficacy_unchanged_impact_or_hardware_evidence")
