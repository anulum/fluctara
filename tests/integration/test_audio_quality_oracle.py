# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Production-entry regression oracle for protocol-template WAVE bytes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.audio.quality import decode_wav, inspect_wav, observe_channel, observe_seam
from fluctara.protocols.stream_cache import render_to_cache
from fluctara.protocols.templates import render_protocol_template_wav

CONTRACT = Path(__file__).parents[1] / "fixtures" / "audio_quality_contract_v1.json"


def test_direct_api_and_stream_cache_are_the_exact_same_render(
    client: TestClient,
    tmp_path: Path,
    monkeypatch,
) -> None:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    fixture = contract["fixture"]
    kwargs = {
        "duration_s": fixture["duration_s"],
        "sample_rate": fixture["sample_rate"],
        "bit_depth": fixture["bit_depth"],
        "amplitude_scale": 1.0,
    }
    direct = render_protocol_template_wav(fixture["protocol_id"], **kwargs)

    response = client.post(
        f"/api/v1/protocols/templates/{fixture['protocol_id']}/audio",
        json=kwargs,
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"

    monkeypatch.setenv("FLUCTARA_STREAM_CACHE_DIR", str(tmp_path))
    cached = render_to_cache(fixture["protocol_id"], **kwargs).read_bytes()
    assert direct == response.content == cached
    assert hashlib.sha256(direct).hexdigest() == fixture["sha256"]

    report = inspect_wav(direct, boundaries=fixture["phase_boundaries"])
    limits = contract["regression_limits"]
    assert report["channels"] == limits["channel_count_exact"]
    assert report["channel_order"] == limits["channel_order_exact"]
    assert report["frames"] == limits["duration_frames_exact"]
    assert all(
        channel["sample_peak"] <= limits["sample_peak_max"]
        for channel in report["channels_observed"]
    )
    assert all(
        abs(channel["sample_jump"]) <= limits["absolute_sample_jump_max"]
        for seam in report["seams"]
        for channel in seam["channels"]
    )
    assert all(
        channel["edge_to_shoulder_rms"] <= limits["known_defect_template_edge_to_shoulder_rms_max"]
        for seam in report["seams"]
        for channel in seam["channels"]
    )


def test_browser_noise_api_exposes_the_known_finite_loop_endpoint(client: TestClient) -> None:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    fixture = contract["stochastic_loop_fixture"]
    response = client.post(
        "/api/v1/audio/noise",
        json={
            "color": fixture["color"],
            "amplitude": fixture["amplitude"],
            "seed": fixture["seed"],
            "duration_s": fixture["duration_s"],
            "sample_rate": fixture["sample_rate"],
            "bit_depth": 16,
        },
    )
    assert response.status_code == 200
    samples, fmt = decode_wav(response.content)
    assert fmt["channels"] == 2
    looped = np.concatenate([samples[:, 0], samples[:, 0]])
    seam = observe_seam(looped, samples.shape[0], fmt["sample_rate"])
    assert abs(seam.sample_jump) >= fixture["absolute_sample_jump_min"]


def test_contract_does_not_claim_automatic_inaudibility() -> None:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    assert "no automatic inaudibility" in contract["authority"]
    assert contract["codec_matrix"][-1]["state"] == "not_in_current_production_plan_path"


def test_rust_and_numpy_binaural_paths_share_quality_semantics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("fluctara_engine")
    from fluctara.audio import synthesizer

    params = synthesizer.BinauralParams(carrier_hz=200.0, beat_hz=10.0, amplitude=0.6)
    rust_channels = synthesizer.AudioSynthesizer(44_100).binaural(params, 1.0)
    monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
    numpy_channels = synthesizer.AudioSynthesizer(44_100).binaural(params, 1.0)

    for rust_samples, numpy_samples in zip(rust_channels, numpy_channels, strict=True):
        assert rust_samples.shape == numpy_samples.shape == (44_100,)
        assert np.max(np.abs(rust_samples - numpy_samples)) < 3.0e-5
        rust_channel = observe_channel(rust_samples.astype(np.float64), "channel")
        numpy_channel = observe_channel(numpy_samples.astype(np.float64), "channel")
        assert rust_channel.rms == pytest.approx(numpy_channel.rms, abs=1.0e-7)

        rust_loop = np.concatenate([rust_samples, rust_samples]).astype(np.float64)
        numpy_loop = np.concatenate([numpy_samples, numpy_samples]).astype(np.float64)
        rust_seam = observe_seam(rust_loop, 44_100, 44_100)
        numpy_seam = observe_seam(numpy_loop, 44_100, 44_100)
        assert rust_seam.sample_jump == pytest.approx(numpy_seam.sample_jump, abs=3.0e-5)
        assert rust_seam.jump_over_derivative_rms == pytest.approx(
            numpy_seam.jump_over_derivative_rms, abs=3.0e-3
        )
