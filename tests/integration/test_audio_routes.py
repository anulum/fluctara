# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Integration tests for audio API routes.

When Rust engine is absent, endpoints return 503.
When present, they return valid WAV audio.
"""

from __future__ import annotations


def test_audio_routes_registered(client):
    routes = [r.path for r in client.app.routes]
    assert "/api/v1/audio/binaural" in routes
    assert "/api/v1/audio/isochronic" in routes
    assert "/api/v1/audio/noise" in routes
    assert "/api/v1/audio/mix" in routes


def test_binaural_returns_503_without_rust(client):
    try:
        from fluctara_engine import RustBinauralGenerator  # noqa: F401

        return  # Rust available — skip this test
    except ImportError:
        pass
    resp = client.post("/api/v1/audio/binaural", json={})
    assert resp.status_code == 503


def test_isochronic_returns_503_without_rust(client):
    try:
        from fluctara_engine import RustIsochronicGenerator  # noqa: F401

        return
    except ImportError:
        pass
    resp = client.post("/api/v1/audio/isochronic", json={})
    assert resp.status_code == 503


def test_noise_returns_503_without_rust(client):
    try:
        from fluctara_engine import RustNoiseGenerator  # noqa: F401

        return
    except ImportError:
        pass
    resp = client.post("/api/v1/audio/noise", json={})
    assert resp.status_code == 503


def test_mix_returns_503_without_rust(client):
    try:
        from fluctara_engine import RustMultiCarrierMixer  # noqa: F401

        return
    except ImportError:
        pass
    resp = client.post("/api/v1/audio/mix", json={})
    assert resp.status_code == 503


def test_binaural_validates_carrier_hz(client):
    resp = client.post("/api/v1/audio/binaural", json={"carrier_hz": 5.0})
    assert resp.status_code == 422  # below ge=20.0


def test_noise_validates_color(client):
    resp = client.post("/api/v1/audio/noise", json={"color": "infrared"})
    assert resp.status_code == 422  # not in Literal enum
