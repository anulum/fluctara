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


def _registered_paths(app) -> set[str]:
    """Collect every route path, descending into nested router groups.

    Newer Starlette/FastAPI wrap included routers in container objects that
    carry their child routes in ``.routes`` instead of a flat ``.path``; walk
    recursively so the assertions hold regardless of the installed version.
    """
    paths: set[str] = set()

    def walk(routes) -> None:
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


def test_audio_routes_registered(client):
    routes = _registered_paths(client.app)
    assert "/api/v1/audio/binaural" in routes
    assert "/api/v1/audio/monaural" in routes
    assert "/api/v1/audio/isochronic" in routes
    assert "/api/v1/audio/noise" in routes
    assert "/api/v1/audio/mix" in routes


def _assert_wav(resp):
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content[:4] == b"RIFF"
    assert b"WAVE" in resp.content[:20]


def test_binaural_returns_wav_without_rust(client):
    resp = client.post("/api/v1/audio/binaural", json={})
    _assert_wav(resp)


def test_monaural_returns_wav(client):
    resp = client.post(
        "/api/v1/audio/monaural",
        json={"carrier_hz": 200.0, "beat_hz": 8.0, "duration_s": 1.0},
    )
    _assert_wav(resp)


def test_monaural_validates_beat_hz(client):
    resp = client.post("/api/v1/audio/monaural", json={"beat_hz": 0.0})
    assert resp.status_code == 422


def test_isochronic_returns_wav_without_rust(client):
    resp = client.post("/api/v1/audio/isochronic", json={})
    _assert_wav(resp)


def test_noise_returns_wav_without_rust(client):
    resp = client.post("/api/v1/audio/noise", json={})
    _assert_wav(resp)


def test_mix_returns_wav_without_rust(client):
    resp = client.post("/api/v1/audio/mix", json={})
    _assert_wav(resp)


def test_binaural_validates_carrier_hz(client):
    resp = client.post("/api/v1/audio/binaural", json={"carrier_hz": 5.0})
    assert resp.status_code == 422  # below ge=20.0


def test_noise_validates_color(client):
    resp = client.post("/api/v1/audio/noise", json={"color": "infrared"})
    assert resp.status_code == 422  # not in Literal enum


def test_binaural_accepts_192khz(client):
    resp = client.post("/api/v1/audio/binaural", json={"sample_rate": 192000})
    # 503 if no Rust, but NOT 422 — the validator must accept 192kHz
    assert resp.status_code != 422


def test_binaural_rejects_above_192khz(client):
    resp = client.post("/api/v1/audio/binaural", json={"sample_rate": 200000})
    assert resp.status_code == 422


def test_binaural_accepts_32bit(client):
    resp = client.post("/api/v1/audio/binaural", json={"bit_depth": 32})
    assert resp.status_code != 422


def test_binaural_rejects_invalid_bit_depth(client):
    resp = client.post("/api/v1/audio/binaural", json={"bit_depth": 8})
    assert resp.status_code == 422


def test_generative_returns_silence_when_no_model_configured(client, monkeypatch):
    # With no server-configured model the endpoint returns a silent WAV rather
    # than loading any file — works even without the Rust extension.
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_generative_blank_model_env_is_treated_as_unset(client, monkeypatch):
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "   ")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_generative_rejects_client_supplied_model_path(client, monkeypatch):
    # A client must not be able to choose the file the server loads.
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    resp = client.post(
        "/api/v1/audio/generative",
        json={"model_path": "/etc/passwd", "duration_s": 0.1},
    )
    assert resp.status_code == 422  # extra="forbid" rejects the unknown field


def test_generative_rejects_out_of_range_latent_dim(client):
    resp = client.post("/api/v1/audio/generative", json={"latent_dim": 0})
    assert resp.status_code == 422


def test_generative_rejects_above_192khz(client):
    resp = client.post("/api/v1/audio/generative", json={"sample_rate": 200000})
    assert resp.status_code == 422


def test_generative_reports_503_when_engine_cannot_load_model(client, monkeypatch):
    # With a server-configured model but no usable engine, the route surfaces the
    # RuntimeError as 503 (not an unhandled 500). Forcing the failure keeps the
    # test deterministic whether or not the Rust extension is built.
    from fluctara.audio.engine import AudioEngine

    def _boom(self, *args, **kwargs):
        raise RuntimeError("fluctara_engine not available")

    monkeypatch.setattr(AudioEngine, "ai_soundscape", _boom)
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "/srv/models/soundscape.onnx")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    assert resp.status_code == 503


def test_generative_renders_wav_when_model_available(client, monkeypatch):
    # With a configured model and a working engine, the route returns a WAV.
    import numpy as np

    from fluctara.audio.engine import AudioEngine

    monkeypatch.setattr(
        AudioEngine, "ai_soundscape", lambda self, *a, **k: np.zeros(64, dtype=np.float32)
    )
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "/srv/models/soundscape.onnx")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    _assert_wav(resp)
