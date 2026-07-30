# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Audio Routes
"""Integration tests for audio API routes.

Core audio endpoints return valid WAV audio through Rust when available and
through the NumPy fallback otherwise.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NoReturn, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response


def _registered_paths(app: FastAPI) -> set[str]:
    """Collect every route path, descending into nested router groups.

    Newer Starlette/FastAPI wrap included routers in container objects that
    carry their child routes in ``.routes`` instead of a flat ``.path``; walk
    recursively so the assertions hold regardless of the installed version.
    """
    paths: set[str] = set()

    def walk(routes: Iterable[Any]) -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path is not None:
                paths.add(path)
            children = getattr(route, "routes", None) or getattr(
                getattr(route, "original_router", None), "routes", None
            )
            if children:
                walk(children)

    walk(app.routes)
    return paths


def test_audio_routes_registered(client: TestClient) -> None:
    routes = _registered_paths(cast(FastAPI, client.app))
    assert "/api/v1/audio/binaural" in routes
    assert "/api/v1/audio/monaural" in routes
    assert "/api/v1/audio/isochronic" in routes
    assert "/api/v1/audio/noise" in routes
    assert "/api/v1/audio/mix" in routes
    assert "/api/v1/audio/environmental-mix" in routes


def _assert_wav(resp: Response) -> None:
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content[:4] == b"RIFF"
    assert b"WAVE" in resp.content[:20]


def test_binaural_returns_wav_without_rust(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/binaural", json={})
    _assert_wav(resp)


def test_monaural_returns_wav(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/audio/monaural",
        json={"carrier_hz": 200.0, "beat_hz": 8.0, "duration_s": 1.0},
    )
    _assert_wav(resp)


def test_monaural_validates_beat_hz(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/monaural", json={"beat_hz": 0.0})
    assert resp.status_code == 422


def test_isochronic_returns_wav_without_rust(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/isochronic", json={})
    _assert_wav(resp)


def test_noise_returns_wav_without_rust(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/noise", json={})
    _assert_wav(resp)


def test_mix_returns_wav_without_rust(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/mix", json={})
    _assert_wav(resp)


def test_environmental_mix_returns_separable_package(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import json
    import zipfile

    import numpy as np

    from fluctara.audio.synthesizer import AudioSynthesizer

    def fake_environmental_mix(
        self: AudioSynthesizer, carrier_channels: list[np.ndarray[Any, Any]], params: object
    ) -> tuple[list[np.ndarray[Any, Any]], list[np.ndarray[Any, Any]], dict[str, Any]]:
        environment = [np.zeros_like(channel) for channel in carrier_channels]
        return (
            carrier_channels,
            environment,
            {
                "schema_version": "fluctara.environmental_mix_receipt.v1",
                "passed": True,
                "receipt_sha256": "b" * 64,
                "boundary": "not_audibility_efficacy_unchanged_impact_or_hardware_evidence",
            },
        )

    monkeypatch.setattr(AudioSynthesizer, "environmental_mix", fake_environmental_mix)
    request = {"duration_s": 0.1, "sample_rate": 8000, "bit_depth": 16}
    first = client.post("/api/v1/audio/environmental-mix", json=request)
    assert first.status_code == 200
    assert first.headers["content-type"] == "application/zip"
    assert first.headers["x-fluctara-environmental-receipt-sha256"] == "b" * 64
    with zipfile.ZipFile(io.BytesIO(first.content)) as archive:
        assert set(archive.namelist()) == {
            "carrier.wav",
            "environmental.wav",
            "composite.wav",
            "environmental_mix_receipt.json",
        }
        assert archive.read("carrier.wav")[:4] == b"RIFF"
        assert archive.read("environmental.wav")[:4] == b"RIFF"
        receipt = json.loads(archive.read("environmental_mix_receipt.json"))
        assert receipt["passed"] is True


def test_environmental_mix_gate_failure_returns_receipt_without_audio(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import numpy as np

    from fluctara.audio.synthesizer import AudioSynthesizer

    def reject(
        self: AudioSynthesizer, carrier_channels: list[np.ndarray[Any, Any]], params: object
    ) -> tuple[list[np.ndarray[Any, Any]], list[np.ndarray[Any, Any]], dict[str, Any]]:
        return [], [], {"passed": False, "violations": ["probe_failed:api-binaural-carrier"]}

    monkeypatch.setattr(AudioSynthesizer, "environmental_mix", reject)
    response = client.post(
        "/api/v1/audio/environmental-mix", json={"duration_s": 0.1, "sample_rate": 8000}
    )
    assert response.status_code == 422
    receipt = response.json()["detail"]["environmental_mix_receipt"]
    assert receipt["passed"] is False
    assert receipt["violations"] == ["probe_failed:api-binaural-carrier"]


def test_environmental_mix_rejects_unapproved_or_unknown_fields() -> None:
    from pydantic import ValidationError

    from fluctara.api.v1.audio import EnvironmentalMixRequest

    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"soundscape_kind": "thunder"})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"asset_path": "/tmp/untrusted.wav"})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"source_id": "client-chosen-provenance"})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"duration_s": 30.0, "sample_rate": 192000})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate(
            {"carrier_hz": 7_999.0, "modulation_hz": 10.0, "sample_rate": 8_000}
        )


def test_binaural_validates_carrier_hz(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/binaural", json={"carrier_hz": 5.0})
    assert resp.status_code == 422  # below ge=20.0


def test_noise_validates_color(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/noise", json={"color": "infrared"})
    assert resp.status_code == 422  # not in Literal enum


def test_binaural_accepts_192khz(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/binaural", json={"sample_rate": 192000})
    # 503 if no Rust, but NOT 422 — the validator must accept 192kHz
    assert resp.status_code != 422


def test_binaural_rejects_above_192khz(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/binaural", json={"sample_rate": 200000})
    assert resp.status_code == 422


def test_binaural_accepts_32bit(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/binaural", json={"bit_depth": 32})
    assert resp.status_code != 422


def test_binaural_rejects_invalid_bit_depth(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/binaural", json={"bit_depth": 8})
    assert resp.status_code == 422


def test_generative_returns_silence_when_no_model_configured(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With no server-configured model the endpoint returns a silent WAV rather
    # than loading any file — works even without the Rust extension.
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_generative_blank_model_env_is_treated_as_unset(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "   ")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_generative_rejects_client_supplied_model_path(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A client must not be able to choose the file the server loads.
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    resp = client.post(
        "/api/v1/audio/generative",
        json={"model_path": "/etc/passwd", "duration_s": 0.1},
    )
    assert resp.status_code == 422  # extra="forbid" rejects the unknown field


def test_generative_rejects_out_of_range_latent_dim(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/generative", json={"latent_dim": 0})
    assert resp.status_code == 422


def test_generative_rejects_above_192khz(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/generative", json={"sample_rate": 200000})
    assert resp.status_code == 422


def test_generative_reports_503_when_engine_cannot_load_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With a server-configured model but no usable engine, the route surfaces the
    # RuntimeError as 503 (not an unhandled 500). Forcing the failure keeps the
    # test deterministic whether or not the Rust extension is built.
    from fluctara.audio.synthesizer import AudioSynthesizer

    def _boom(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("fluctara_engine not available")

    monkeypatch.setattr(AudioSynthesizer, "ai_soundscape", _boom)
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "/srv/models/soundscape.onnx")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    assert resp.status_code == 503


def test_generative_renders_wav_when_model_available(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With a configured model and a working engine, the route returns a WAV.
    import numpy as np

    from fluctara.audio.synthesizer import AudioSynthesizer

    monkeypatch.setattr(
        AudioSynthesizer, "ai_soundscape", lambda self, *a, **k: np.zeros(64, dtype=np.float32)
    )
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "/srv/models/soundscape.onnx")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_chaos_returns_wav(client: TestClient) -> None:
    # The Lorenz attractor has a NumPy floor, so this renders a real WAV with or
    # without the Rust extension.
    resp = client.post("/api/v1/audio/chaos", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_binaural_chaos_returns_wav(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/binaural/chaos", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_isochronic_chaos_returns_wav(client: TestClient) -> None:
    resp = client.post("/api/v1/audio/isochronic/chaos", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_multichannel_returns_zip(client: TestClient) -> None:
    # A fully specified carrier yields a non-empty channel map, so the route zips
    # one WAV stem per channel. Real engine (Rust or the NumPy floor) — no mock.
    resp = client.post(
        "/api/v1/audio/multichannel",
        json={
            "duration_s": 0.1,
            "carriers": [
                {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}
            ],
        },
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert resp.content[:2] == b"PK"  # zip local-file-header / EOCD signature


def test_lazy_engine_reports_503_when_engine_construction_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed engine construction surfaces as 503, not an unhandled 500.

    ``AudioSynthesizer.__init__`` normally never raises (it falls back to NumPy when the
    Rust extension is absent), so ``_lazy_engine``'s ``except RuntimeError`` guard is
    a defence against a catastrophic native-init failure. Force that real failure by
    patching the real constructor to raise — the same fault-injection style as
    ``test_generative_reports_503`` — and confirm the route answers 503.
    """
    from fluctara.audio.synthesizer import AudioSynthesizer

    def _boom(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("fluctara_engine failed to initialise")

    monkeypatch.setattr(AudioSynthesizer, "__init__", _boom)
    resp = client.post("/api/v1/audio/binaural", json={"duration_s": 0.1})
    assert resp.status_code == 503


def test_chaos_reports_503_when_engine_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/chaos`` surfaces an engine ``RuntimeError`` as 503 (defensive guard)."""
    from fluctara.audio.synthesizer import AudioSynthesizer

    def _boom(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("fluctara_engine not available")

    monkeypatch.setattr(AudioSynthesizer, "generate_chaos", _boom)
    resp = client.post("/api/v1/audio/chaos", json={"duration_s": 0.1})
    assert resp.status_code == 503


def test_binaural_chaos_reports_503_when_engine_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/binaural/chaos`` surfaces an engine ``RuntimeError`` as 503."""
    from fluctara.audio.synthesizer import AudioSynthesizer

    def _boom(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("fluctara_engine not available")

    monkeypatch.setattr(AudioSynthesizer, "binaural_chaos", _boom)
    resp = client.post("/api/v1/audio/binaural/chaos", json={"duration_s": 0.1})
    assert resp.status_code == 503


def test_isochronic_chaos_reports_503_when_engine_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/isochronic/chaos`` surfaces an engine ``RuntimeError`` as 503."""
    from fluctara.audio.synthesizer import AudioSynthesizer

    def _boom(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("fluctara_engine not available")

    monkeypatch.setattr(AudioSynthesizer, "isochronic_chaos", _boom)
    resp = client.post("/api/v1/audio/isochronic/chaos", json={"duration_s": 0.1})
    assert resp.status_code == 503
