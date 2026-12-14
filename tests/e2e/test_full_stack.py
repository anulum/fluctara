# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Full Stack
"""End-to-end tests exercising the full Fluctara stack."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Iterator
from importlib import import_module

import pytest
from fastapi.testclient import TestClient

from fluctara import __version__
from fluctara.api.v1.sessions import set_store
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

try:
    import_module("fluctara_engine")

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


@pytest.fixture(autouse=True)
def _fresh_session_store() -> Iterator[None]:
    set_store(SessionStore())
    yield


@pytest.fixture
def _auth_token() -> str:
    return create_token("test_user", _AUTH_SECRET)


@pytest.fixture
def client(_auth_token: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {_auth_token}"
    return c


def test_health_returns_version(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["version"] == __version__


def test_session_lifecycle(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    grant_biometrics("test_user")
    created = client.post("/api/v1/sessions", json={"protocol_id": "e2e_test"}).json()
    sid = created["id"]
    assert created["protocol_id"] == "e2e_test"

    updated = client.patch(
        f"/api/v1/sessions/{sid}",
        json={"duration_s": 120.0, "evs_grade": "B", "evs_avg": 71.0},
    ).json()
    assert updated["duration_s"] == 120.0
    assert updated["evs_grade"] == "B"

    listing = client.get("/api/v1/sessions").json()
    assert any(s["id"] == sid for s in listing)

    resp = client.delete(f"/api/v1/sessions/{sid}")
    assert resp.status_code == 200

    assert client.get(f"/api/v1/sessions/{sid}").status_code == 404


def test_audio_binaural_endpoint(
    render_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queued binaural render on the Python backend returns its WAV."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    resp = render_client.post(
        "/api/v1/audio/binaural",
        json={"carrier_hz": 400, "beat_hz": 10, "duration_s": 0.25, "sample_rate": 8000},
        headers={"Idempotency-Key": "e2e-binaural"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content[:4] == b"RIFF"
    assert len(resp.content) == 44 + int(0.25 * 8000) * 2 * 2


def test_audio_multichannel_endpoint_python_backend_returns_wav_zip(
    render_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queued multichannel render on the Python backend returns one WAV per channel."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    resp = render_client.post(
        "/api/v1/audio/multichannel",
        json={
            "carriers": [
                {"type": "binaural", "carrier_hz": 400, "beat_hz": 10, "amplitude": 0.5},
                {"type": "isochronic", "carrier_hz": 240, "beat_hz": 20, "amplitude": 0.4},
            ],
            "duration_s": 0.25,
            "sample_rate": 8000,
            "bit_depth": 16,
            "master_amplitude": 0.8,
            "ramp_seconds": 0.0,
        },
        headers={"Idempotency-Key": "e2e-multichannel"},
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert sorted(zf.namelist()) == ["ch_0_L.wav", "ch_0_R.wav", "ch_1.wav"]
        for name in zf.namelist():
            wav = zf.read(name)
            assert wav[:4] == b"RIFF"
            assert len(wav) == 44 + int(0.25 * 8000) * 2 * 2


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
def test_entrainment_protocol_lifecycle(client: TestClient) -> None:
    data = client.get("/api/v1/entrainment/protocols").json()
    protos = data["protocols"]
    assert len(protos) > 0

    resp = client.post(
        "/api/v1/entrainment/start",
        json={"protocol_id": protos[0]["id"]},
    )
    assert resp.status_code == 200
    assert resp.json()["state"] == "running"


def test_middleware_request_id(client: TestClient) -> None:
    resp = client.get("/health")
    assert "x-request-id" in resp.headers


def test_cors_headers(client: TestClient) -> None:
    resp = client.options(
        "/health",
        headers={
            "Origin": "https://fluctara.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") == "https://fluctara.com"
