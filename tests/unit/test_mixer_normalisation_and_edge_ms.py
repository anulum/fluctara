# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mixer normalisation mode and rate-scaled isochronic edge tests
"""Golden default byte-identity, opt-in peak-safe mixing, and rate-scaled edge_ms tests."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from fluctara.api.v1.audio import MixRequest
from fluctara.audio import generator_streams, synthesizer
from fluctara.audio.carrier_mix import MAX_EDGE_MS, edge_samples_from_ms
from fluctara.audio.lut_mixer import mixer_carriers, mixer_stereo
from fluctara.audio.synthesizer import (
    _HAS_RUST,
    AudioSynthesizer,
    ChaosParams,
    IsochronicParams,
    MixerParams,
)
from fluctara.db.engine import sqlite_url_for_path

# Exact pre-change SHA-256 digests of default /isochronic, /isochronic/chaos, and /mix WAV outputs.
_GOLDEN_ISOCHRONIC_44100 = "312a3ff92a610fdb3efcbb03f7615202238eb7ac013136e47355352c91e65d34"
_GOLDEN_ISOCHRONIC_48000 = "06d00e1e537747dbf7a82beade3d2559a9e9c6928cc923cc89b159242c7221f6"
_GOLDEN_ISOCHRONIC_CHAOS_48000 = "5e49ea81176daeae5b46508d1c60163f8e65185458dde8ee58882b87a1110d49"
_GOLDEN_MIX_44100 = "411473b3f9eb8b6fda3f18d0aeb4c8c62712ce2da0065af77c0057f93b77720e"
_GOLDEN_MIX_48000 = "24e075e16dff5b63ce5ff348d973ec766488b887c8c609aaa27c655b95ecc8d9"

_MIX_CARRIERS: list[dict[str, Any]] = [
    {"type": "binaural", "carrier_hz": 220.0, "beat_hz": 6.0, "amplitude": 0.7},
    {"type": "binaural", "carrier_hz": 330.0, "beat_hz": 10.0, "amplitude": 0.6},
    {"type": "isochronic", "carrier_hz": 440.0, "beat_hz": 12.0, "amplitude": 0.5},
]


@pytest.fixture
def audio_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Authenticated audio API client with isolated render queue and billing store."""
    from fluctara.api.v1 import billing
    from fluctara.billing.subscriptions import SubscriptionBilling
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-audio-regression-key")
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_STORE_DIR", str(tmp_path / "renders"))
    monkeypatch.setenv("FLUCTARA_RENDER_QUEUE_MAX_CONCURRENT", "4")
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as client:
        client.headers["Authorization"] = (
            f"Bearer {create_token('golden-audio-owner', _AUTH_SECRET)}"
        )
        yield client


def _wav_peak(wav_bytes: bytes) -> float:
    """Return peak normalised amplitude of a 16-bit PCM WAV payload."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    return float(np.max(np.abs(pcm)))


def test_default_isochronic_and_mix_routes_are_byte_identical_to_goldens(
    audio_client: TestClient,
) -> None:
    """Omitting opt-in normalisation_mode and edge_ms produces byte-identical WAV digests."""
    for sr, expected_sha in (
        (44100, _GOLDEN_ISOCHRONIC_44100),
        (48000, _GOLDEN_ISOCHRONIC_48000),
    ):
        resp = audio_client.post(
            "/api/v1/audio/isochronic",
            headers={"Idempotency-Key": f"golden-iso-{sr}"},
            json={
                "carrier_hz": 340.0,
                "pulse_hz": 10.0,
                "amplitude": 0.6,
                "duty_cycle": 0.5,
                "duration_s": 0.25,
                "sample_rate": sr,
                "bit_depth": 16,
            },
        )
        assert resp.status_code == 200, resp.text
        assert hashlib.sha256(resp.content).hexdigest() == expected_sha

    chaos_resp = audio_client.post(
        "/api/v1/audio/isochronic/chaos",
        headers={"Idempotency-Key": "golden-iso-chaos-48000"},
        json={
            "carrier_hz": 340.0,
            "pulse_hz": 10.0,
            "amplitude": 0.6,
            "duty_cycle": 0.5,
            "chaos_type": "lorenz",
            "chaos_intensity": 0.3,
            "duration_s": 0.25,
            "sample_rate": 48000,
            "bit_depth": 16,
        },
    )
    assert chaos_resp.status_code == 200, chaos_resp.text
    assert hashlib.sha256(chaos_resp.content).hexdigest() == _GOLDEN_ISOCHRONIC_CHAOS_48000

    for sr, expected_sha in (
        (44100, _GOLDEN_MIX_44100),
        (48000, _GOLDEN_MIX_48000),
    ):
        resp = audio_client.post(
            "/api/v1/audio/mix",
            headers={"Idempotency-Key": f"golden-mix-{sr}"},
            json={
                "carriers": _MIX_CARRIERS,
                "master_amplitude": 0.85,
                "ramp_seconds": 0.05,
                "duration_s": 0.25,
                "sample_rate": sr,
                "bit_depth": 16,
            },
        )
        assert resp.status_code == 200, resp.text
        assert hashlib.sha256(resp.content).hexdigest() == expected_sha


def test_edge_samples_from_ms_scaling_and_validation() -> None:
    """edge_samples_from_ms matches Rust rounding across 44.1-192 kHz and validates bounds."""
    assert MAX_EDGE_MS == 100.0
    assert edge_samples_from_ms(5.0, 44100) == 221
    assert edge_samples_from_ms(5.0, 48000) == 240
    assert edge_samples_from_ms(5.0, 96000) == 480
    assert edge_samples_from_ms(5.0, 192000) == 960
    assert edge_samples_from_ms(0.0, 48000) == 0
    assert edge_samples_from_ms(100.0, 48000) == 4800

    with pytest.raises(ValueError, match="sample_rate"):
        edge_samples_from_ms(5.0, 0)
    for bad in (-0.1, 100.1, math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError, match="edge_ms"):
            edge_samples_from_ms(bad, 48000)

    # mixer_carriers resolves edge_ms when sample_rate is given and refuses without it.
    iso_dict: dict[str, Any] = {
        "type": "isochronic",
        "carrier_hz": 340.0,
        "beat_hz": 10.0,
        "amplitude": 0.6,
        "edge_ms": 5.0,
    }
    parsed = mixer_carriers([iso_dict], sample_rate=96000)
    assert parsed[0].edge_samples == 480
    with pytest.raises(ValueError, match="sample_rate"):
        mixer_carriers([iso_dict])


def test_peak_safe_mode_and_edge_ms_rust_python_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rust and NumPy backends produce bit-identical mixes for peak_safe and edge_ms."""
    carriers: list[dict[str, Any]] = [
        {"type": "binaural", "carrier_hz": 200.0 + i * 3.0, "beat_hz": 4.0, "amplitude": 1.0}
        for i in range(16)
    ]
    synth = AudioSynthesizer(sample_rate=48000)

    # Native Rust (when present) vs pure-Python NumPy fallback parity on both modes.
    rms_l_nat, rms_r_nat = synth.mix(
        MixerParams(carriers=carriers, master_amplitude=0.85, ramp_seconds=0.0), 1.0
    )
    safe_l_nat, safe_r_nat = synth.mix(
        MixerParams(
            carriers=carriers,
            master_amplitude=0.85,
            ramp_seconds=0.0,
            normalisation_mode="peak_safe",
        ),
        1.0,
    )
    assert float(max(np.max(np.abs(rms_l_nat)), np.max(np.abs(rms_r_nat)))) > 1.2
    assert float(max(np.max(np.abs(safe_l_nat)), np.max(np.abs(safe_r_nat)))) <= 0.85 + 1e-6

    monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
    safe_l_py, safe_r_py = synth.mix(
        MixerParams(
            carriers=carriers,
            master_amplitude=0.85,
            ramp_seconds=0.0,
            normalisation_mode="peak_safe",
        ),
        1.0,
    )
    np.testing.assert_array_equal(safe_l_nat, safe_l_py)
    np.testing.assert_array_equal(safe_r_nat, safe_r_py)

    # IsochronicParams.edge_ms matches explicit edge_samples on both isochronic and chaos paths.
    iso_ms = IsochronicParams(carrier_hz=340.0, pulse_hz=10.0, amplitude=0.6, edge_ms=5.0)
    iso_explicit = IsochronicParams(
        carrier_hz=340.0, pulse_hz=10.0, amplitude=0.6, edge_samples=240
    )
    np.testing.assert_array_equal(
        synth.isochronic(iso_ms, 0.1), synth.isochronic(iso_explicit, 0.1)
    )
    chaos = ChaosParams(attractor_type="lorenz", dt=0.01)
    np.testing.assert_array_equal(
        synth.isochronic_chaos(iso_ms, chaos, 0.3, 0.1),
        synth.isochronic_chaos(iso_explicit, chaos, 0.3, 0.1),
    )

    # Direct invalid normalisation_mode refusals on Python and Rust surfaces.
    bad_mode: Any = "loud"
    with pytest.raises(ValueError, match="normalisation_mode"):
        mixer_stereo(
            mixer_carriers(carriers),
            sample_rate=48000,
            master_amplitude=0.85,
            ramp_seconds=0.0,
            frames=480,
            start=0,
            stop=480,
            normalisation_mode=bad_mode,
        )
    with pytest.raises(ValueError, match="normalisation_mode"):
        generator_streams.mix_stream(
            carriers,
            master_amplitude=0.85,
            ramp_seconds=0.0,
            duration_s=0.1,
            sample_rate=48000,
            bit_depth=16,
            normalisation_mode=bad_mode,
        )
    if _HAS_RUST:
        from fluctara_engine import RustMultiCarrierMixer

        with pytest.raises(ValueError, match="normalisation_mode"):
            RustMultiCarrierMixer(carriers, 48000, 0.85, 0.0, "loud")
        iso_with_ms: list[dict[str, int | float | str]] = [
            {
                "type": "isochronic",
                "carrier_hz": 340.0,
                "beat_hz": 10.0,
                "amplitude": 0.6,
                "edge_ms": 5.0,
            }
        ]
        iso_with_samples: list[dict[str, int | float | str]] = [
            {
                "type": "isochronic",
                "carrier_hz": 340.0,
                "beat_hz": 10.0,
                "amplitude": 0.6,
                "edge_samples": 480,
            }
        ]
        assert RustMultiCarrierMixer(iso_with_ms, 96000, 0.85, 0.0, "peak_safe").generate(
            2048
        ) == RustMultiCarrierMixer(iso_with_samples, 96000, 0.85, 0.0, "peak_safe").generate(2048)
        with pytest.raises(ValueError, match="edge_ms"):
            RustMultiCarrierMixer([{**iso_with_ms[0], "edge_ms": 150.0}], 96000, 0.85, 0.0, "rms")

    # Stream fallback parity when engine_class returns None.
    monkeypatch.setattr(generator_streams, "engine_class", lambda _name: None)
    py_stream = b"".join(
        generator_streams.mix_stream(
            carriers[:4],
            master_amplitude=0.85,
            ramp_seconds=0.0,
            duration_s=0.1,
            sample_rate=48000,
            bit_depth=16,
            normalisation_mode="peak_safe",
        ).iter_bytes()
    )
    assert _wav_peak(py_stream) <= 0.85 + 1e-3


def test_http_opt_in_peak_safe_and_edge_ms_and_422_validation(audio_client: TestClient) -> None:
    """HTTP /mix, /isochronic, and /isochronic/chaos accept valid opt-in params and refuse bad."""
    # 1. Opt-in edge_ms=5.0 at 96 kHz matches explicit edge_samples=480 byte-for-byte.
    resp_ms = audio_client.post(
        "/api/v1/audio/isochronic",
        headers={"Idempotency-Key": "iso-edge-ms-96k"},
        json={
            "carrier_hz": 340.0,
            "pulse_hz": 10.0,
            "amplitude": 0.6,
            "duty_cycle": 0.5,
            "edge_ms": 5.0,
            "duration_s": 0.25,
            "sample_rate": 96000,
            "bit_depth": 16,
        },
    )
    resp_samples = audio_client.post(
        "/api/v1/audio/isochronic",
        headers={"Idempotency-Key": "iso-edge-samples-96k"},
        json={
            "carrier_hz": 340.0,
            "pulse_hz": 10.0,
            "amplitude": 0.6,
            "duty_cycle": 0.5,
            "edge_samples": 480,
            "duration_s": 0.25,
            "sample_rate": 96000,
            "bit_depth": 16,
        },
    )
    assert resp_ms.status_code == 200 and resp_samples.status_code == 200
    assert resp_ms.content == resp_samples.content

    # 2. Opt-in edge_ms on /isochronic/chaos also matches explicit edge_samples byte-for-byte.
    chaos_ms = audio_client.post(
        "/api/v1/audio/isochronic/chaos",
        headers={"Idempotency-Key": "iso-chaos-ms-96k"},
        json={
            "carrier_hz": 340.0,
            "pulse_hz": 10.0,
            "amplitude": 0.6,
            "duty_cycle": 0.5,
            "edge_ms": 5.0,
            "chaos_type": "lorenz",
            "chaos_intensity": 0.3,
            "duration_s": 0.25,
            "sample_rate": 96000,
            "bit_depth": 16,
        },
    )
    chaos_samples = audio_client.post(
        "/api/v1/audio/isochronic/chaos",
        headers={"Idempotency-Key": "iso-chaos-samples-96k"},
        json={
            "carrier_hz": 340.0,
            "pulse_hz": 10.0,
            "amplitude": 0.6,
            "duty_cycle": 0.5,
            "edge_samples": 480,
            "chaos_type": "lorenz",
            "chaos_intensity": 0.3,
            "duration_s": 0.25,
            "sample_rate": 96000,
            "bit_depth": 16,
        },
    )
    assert chaos_ms.status_code == 200 and chaos_samples.status_code == 200
    assert chaos_ms.content == chaos_samples.content

    # 3. Opt-in normalisation_mode="peak_safe" and carrier edge_ms on /mix.
    mix_ms = audio_client.post(
        "/api/v1/audio/mix",
        headers={"Idempotency-Key": "mix-peak-safe-ms"},
        json={
            "carriers": [
                {"type": "binaural", "carrier_hz": 220.0, "beat_hz": 6.0, "amplitude": 1.0},
                {"type": "binaural", "carrier_hz": 223.0, "beat_hz": 6.0, "amplitude": 1.0},
                {
                    "type": "isochronic",
                    "carrier_hz": 440.0,
                    "beat_hz": 10.0,
                    "amplitude": 1.0,
                    "edge_ms": 5.0,
                },
            ],
            "master_amplitude": 0.8,
            "ramp_seconds": 0.0,
            "duration_s": 0.25,
            "sample_rate": 96000,
            "bit_depth": 16,
            "normalisation_mode": "peak_safe",
        },
    )
    assert mix_ms.status_code == 200, mix_ms.text
    assert _wav_peak(mix_ms.content) <= 0.8 + 1e-3

    # 4. Unknown normalisation_mode and invalid edge_ms return HTTP 422.
    bad_mode = audio_client.post(
        "/api/v1/audio/mix",
        headers={"Idempotency-Key": "mix-bad-mode"},
        json={
            "carriers": _MIX_CARRIERS,
            "duration_s": 0.25,
            "normalisation_mode": "unbounded",
        },
    )
    assert bad_mode.status_code == 422

    for bad_edge in (-1.0, 100.5):
        r_iso = audio_client.post(
            "/api/v1/audio/isochronic",
            headers={"Idempotency-Key": f"iso-bad-edge-{bad_edge}"},
            json={"carrier_hz": 340.0, "pulse_hz": 10.0, "edge_ms": bad_edge, "duration_s": 0.25},
        )
        assert r_iso.status_code == 422
        r_mix = audio_client.post(
            "/api/v1/audio/mix",
            headers={"Idempotency-Key": f"mix-bad-edge-{bad_edge}"},
            json={
                "carriers": [
                    {
                        "type": "isochronic",
                        "carrier_hz": 340.0,
                        "beat_hz": 10.0,
                        "amplitude": 0.5,
                        "edge_ms": bad_edge,
                    }
                ],
                "duration_s": 0.25,
            },
        )
        assert r_mix.status_code == 422


def test_mix_request_forbids_unknown_top_level_fields() -> None:
    """MixRequest refuses misspelt and unknown top-level fields with extra_forbidden."""
    for extra in (
        {"normalization_mode": "peak_safe"},
        {"unknown_option": True},
        {"carrier_hz": 300.0},
    ):
        with pytest.raises(ValidationError) as exc_info:
            MixRequest.model_validate({"carriers": _MIX_CARRIERS, "duration_s": 0.25, **extra})
        assert any(err["type"] == "extra_forbidden" for err in exc_info.value.errors())


def test_mix_and_multichannel_routes_refuse_unknown_fields_and_accept_web_payload(
    audio_client: TestClient,
) -> None:
    """Misspelt top-level fields return 422 on /mix and /multichannel; valid FE shape passes."""
    misspelt_mix = audio_client.post(
        "/api/v1/audio/mix",
        headers={"Idempotency-Key": "mix-misspelt-normalisation"},
        json={
            "carriers": _MIX_CARRIERS,
            "duration_s": 0.25,
            "normalization_mode": "peak_safe",
        },
    )
    assert misspelt_mix.status_code == 422
    assert any(err.get("type") == "extra_forbidden" for err in misspelt_mix.json()["detail"])

    unknown_multi = audio_client.post(
        "/api/v1/audio/multichannel",
        headers={"Idempotency-Key": "multichannel-unknown-field"},
        json={
            "carriers": _MIX_CARRIERS,
            "duration_s": 0.25,
            "unexpected_flag": 1,
        },
    )
    assert unknown_multi.status_code == 422
    assert any(err.get("type") == "extra_forbidden" for err in unknown_multi.json()["detail"])

    # Exact payload shape produced by the web mixer's mixBody() helper.
    web_payload: dict[str, Any] = {
        "carriers": [
            {"type": "binaural", "carrier_hz": 400.0, "beat_hz": 10.0, "amplitude": 0.8},
            {
                "type": "isochronic",
                "carrier_hz": 340.0,
                "beat_hz": 40.0,
                "amplitude": 0.6,
                "duty_cycle": 0.5,
                "edge_samples": 220,
            },
        ],
        "master_amplitude": 0.85,
        "ramp_seconds": 0.05,
        "duration_s": 0.25,
        "sample_rate": 44100,
        "bit_depth": 16,
    }
    ok_mix = audio_client.post(
        "/api/v1/audio/mix",
        headers={"Idempotency-Key": "mix-web-payload-ok"},
        json=web_payload,
    )
    assert ok_mix.status_code == 200, ok_mix.text

    ok_multi = audio_client.post(
        "/api/v1/audio/multichannel",
        headers={"Idempotency-Key": "multichannel-web-payload-ok"},
        json=web_payload,
    )
    assert ok_multi.status_code == 200, ok_multi.text


def _extract_tutorial_mix_example(doc_path: Path) -> tuple[str, str, dict[str, Any]]:
    """Extract Part 3 text, its curl code block, and its JSON body from a tutorial doc."""
    text = doc_path.read_text(encoding="utf-8")
    part3_start = text.index("Part 3")
    part4_start = text.index("Part 4", part3_start)
    part3 = text[part3_start:part4_start]
    curl_start = part3.index("export FLUCTARA_TOKEN=")
    end_match = re.search(r"^\s*fi\b", part3[curl_start:], flags=re.MULTILINE)
    assert end_match is not None, f"Missing fi terminator in {doc_path}"
    code_block = part3[curl_start : curl_start + end_match.end()]
    match = re.search(r"-d '(\{.*?\})'", code_block, flags=re.DOTALL)
    assert match is not None, f"Missing -d JSON payload in {doc_path}"
    return part3, code_block, json.loads(match.group(1))


def test_tutorial_mix_example_transport_headers_and_bounded_render(
    audio_client: TestClient,
) -> None:
    """Both tutorial docs match, document auth/key/200-vs-202 recovery, and pass real HTTP."""
    repo_root = Path(__file__).resolve().parents[2]
    md_part3, md_code, md_payload = _extract_tutorial_mix_example(
        repo_root / "docs/manual/tutorials/binaural-session.md"
    )
    rst_part3, rst_code, rst_payload = _extract_tutorial_mix_example(
        repo_root / "docs/sphinx/tutorials/binaural-session.rst"
    )
    assert md_payload == rst_payload
    for code_block in (md_code, rst_code):
        assert '-H "Authorization: Bearer ${FLUCTARA_TOKEN}"' in code_block
        assert '-H "Idempotency-Key: ${MIX_KEY}"' in code_block
        assert 'STATUS" = "200"' in code_block
        assert 'STATUS" = "202"' in code_block
    for section in (md_part3, rst_part3):
        assert "/api/v1/audio/operations/{operation_id}" in section
        assert "/api/v1/audio/operations/{operation_id}/result" in section

    # Full 1800 s tutorial payload validates cleanly against MixRequest without rendering 30 min.
    validated = MixRequest.model_validate(md_payload)
    assert validated.duration_s == 1800

    # Real HTTP missing-header controls using the exact unchanged tutorial payload.
    auth_header = audio_client.headers.pop("Authorization")
    try:
        no_auth = audio_client.post(
            "/api/v1/audio/mix",
            headers={"Idempotency-Key": "tutorial-no-auth"},
            json=md_payload,
        )
        assert no_auth.status_code == 401
    finally:
        audio_client.headers["Authorization"] = auth_header

    no_key = audio_client.post("/api/v1/audio/mix", json=md_payload)
    assert no_key.status_code == 428
    assert no_key.json() == {"detail": "A stable Idempotency-Key is required for audio generation"}

    # Bounded valid render using the tutorial carriers & peak_safe settings + operation recovery.
    bounded_payload = {**md_payload, "duration_s": 0.25}
    ok = audio_client.post(
        "/api/v1/audio/mix",
        headers={"Idempotency-Key": "deep-meditation-theta-bounded-001"},
        json=bounded_payload,
    )
    assert ok.status_code == 200, ok.text
    assert ok.content[:4] == b"RIFF" and ok.content[8:12] == b"WAVE"
    op_id = ok.headers["X-Fluctara-Operation-ID"]

    receipt = audio_client.get(f"/api/v1/audio/operations/{op_id}")
    assert receipt.status_code == 200
    assert receipt.json()["state"] == "completed"

    recovered = audio_client.get(f"/api/v1/audio/operations/{op_id}/result")
    assert recovered.status_code == 200
    assert recovered.content == ok.content
