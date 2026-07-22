# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Routes

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scpn as scpn_module
from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import _HAS_RUST, StochasticSCPNBridge
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")

_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client() -> TestClient:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_scpn_init() -> None:
    client = _fresh_client()
    resp = client.post("/api/v1/scpn/init")
    assert resp.status_code == 200
    assert resp.json()["status"] == "initialized"


def test_scpn_step() -> None:
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.post("/api/v1/scpn/step", params={"n_steps": 5})
    assert resp.status_code == 200
    data = resp.json()
    assert data["snapshot"]["step_count"] == 5
    assert "beat_hz" in data["audio_mapping"]


def test_scpn_state() -> None:
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    client.post("/api/v1/scpn/step", params={"n_steps": 1})
    resp = client.get("/api/v1/scpn/state")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["theta"]) == 16
    assert data["step_count"] == 1


def test_scpn_audio() -> None:
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.get("/api/v1/scpn/audio")
    assert resp.status_code == 200
    assert "entrainment_intensity" in resp.json()


def test_scpn_sec() -> None:
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    client.post("/api/v1/scpn/step", params={"n_steps": 1})
    resp = client.get("/api/v1/scpn/sec")
    assert resp.status_code == 200
    data = resp.json()
    assert "v" in data
    assert "coherence_score" in data


def test_scpn_reset() -> None:
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.post("/api/v1/scpn/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"


def test_band_for_frequency_maps_all_five_bands() -> None:
    # The layer-band lookup helper classifies a frequency into the five EEG
    # bands; the /layers endpoint only exercises the bands its fixed layers
    # fall in, so assert every boundary directly.
    assert scpn_module._band_for_frequency(2.0) == "delta"
    assert scpn_module._band_for_frequency(6.0) == "theta"
    assert scpn_module._band_for_frequency(10.0) == "alpha"
    assert scpn_module._band_for_frequency(20.0) == "beta"
    assert scpn_module._band_for_frequency(40.0) == "gamma"


def test_state_lazily_constructs_rust_bridge_without_init(monkeypatch: pytest.MonkeyPatch) -> None:
    # A read endpoint hit before /init (fresh-process state) exercises the
    # lazy _get_bridge() Rust branch that builds a default SCPNBridge on first
    # use and records the "rust" source.
    monkeypatch.setattr(scpn_module, "_bridge", None)
    monkeypatch.setattr(scpn_module, "_bridge_source", None)
    client = _fresh_client()
    resp = client.get("/api/v1/scpn/state")
    assert resp.status_code == 200
    assert scpn_module._bridge is not None
    assert scpn_module._bridge_source == "rust"


def test_stochastic_bridge_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    # Inject a real StochasticSCPNBridge (a genuine alternate backend that
    # /init never selects) so the stochastic dispatch branches of
    # /step, /audio and /sec are exercised end to end.
    monkeypatch.setattr(scpn_module, "_bridge", StochasticSCPNBridge())
    monkeypatch.setattr(scpn_module, "_bridge_source", "rust")
    client = _fresh_client()

    step = client.post("/api/v1/scpn/step", params={"n_steps": 2})
    assert step.status_code == 200
    assert "snapshot" in step.json()
    # The stochastic bridge exposes no audio mapping, so /step omits it.
    assert "audio_mapping" not in step.json()

    audio = client.get("/api/v1/scpn/audio")
    assert audio.status_code == 200
    assert audio.json() == {"error": "audio_mapping not available for stochastic bridge"}

    sec = client.get("/api/v1/scpn/sec")
    assert sec.status_code == 200
    assert sec.json() == {"error": "SEC not available for stochastic bridge"}


def test_unexpected_backend_returns_500(monkeypatch: pytest.MonkeyPatch) -> None:
    # A bridge of an unknown type (neither Rust, stochastic nor Python-live)
    # trips the route dispatch guards rather than returning a bogus payload.
    monkeypatch.setattr(scpn_module, "_bridge", object())
    monkeypatch.setattr(scpn_module, "_bridge_source", "unknown")
    client = _fresh_client()

    step = client.post("/api/v1/scpn/step")
    assert step.status_code == 500
    assert step.json()["detail"] == "Unexpected SCPN bridge backend"

    state = client.get("/api/v1/scpn/state")
    assert state.status_code == 500
    assert state.json()["detail"] == "Unexpected SCPN bridge backend"


def test_reset_is_noop_when_uninitialised(monkeypatch: pytest.MonkeyPatch) -> None:
    # /reset before any bridge exists takes neither the Python-live re-init nor
    # the reset() branch and simply reports success.
    monkeypatch.setattr(scpn_module, "_bridge", None)
    client = _fresh_client()
    resp = client.post("/api/v1/scpn/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"


def test_knowledge_search_and_sync() -> None:
    # The knowledge endpoints back onto a real KnowledgeStore singleton.
    client = _fresh_client()
    search = client.get("/api/v1/scpn/knowledge/search", params={"query": "alpha"})
    assert search.status_code == 200
    assert search.json()["query"] == "alpha"
    assert "result" in search.json()

    sync = client.post("/api/v1/scpn/knowledge/sync")
    assert sync.status_code == 200
    assert sync.json()["status"] == "synced"
    assert isinstance(sync.json()["parameters_loaded"], int)
