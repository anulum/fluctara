# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Routes
"""Integration tests for `/api/v1/scpn/*` UPDE, stochastic, and compiled Kuramoto routes."""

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
    """Initialise the default 16-layer UPDE bridge over HTTP."""
    client = _fresh_client()
    resp = client.post("/api/v1/scpn/init")
    assert resp.status_code == 200
    assert resp.json()["status"] == "initialized"


def test_scpn_step() -> None:
    """Advance the initialised UPDE solver by five steps and return its audio mapping."""
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.post("/api/v1/scpn/step", params={"n_steps": 5})
    assert resp.status_code == 200
    data = resp.json()
    assert data["snapshot"]["step_count"] == 5
    assert "beat_hz" in data["audio_mapping"]


def test_scpn_state() -> None:
    """Return the 16-element phase vector and updated step count after one step."""
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    client.post("/api/v1/scpn/step", params={"n_steps": 1})
    resp = client.get("/api/v1/scpn/state")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["theta"]) == 16
    assert data["step_count"] == 1


def test_scpn_audio() -> None:
    """Return entrainment audio mapping fields from the active UPDE bridge."""
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.get("/api/v1/scpn/audio")
    assert resp.status_code == 200
    assert "entrainment_intensity" in resp.json()


def test_scpn_sec() -> None:
    """Evaluate the SEC Lyapunov functional after one solver step."""
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    client.post("/api/v1/scpn/step", params={"n_steps": 1})
    resp = client.get("/api/v1/scpn/sec")
    assert resp.status_code == 200
    data = resp.json()
    assert "v" in data
    assert "coherence_score" in data


def test_scpn_reset() -> None:
    """Reset the initialised UPDE bridge back to t = 0."""
    client = _fresh_client()
    client.post("/api/v1/scpn/init")
    resp = client.post("/api/v1/scpn/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"


def test_scpn_layer_catalogue_exposes_public_band_classification() -> None:
    """Classify all sixteen canonical UPDE layers into standard EEG frequency bands."""
    response = _fresh_client().get("/api/v1/scpn/layers/frequency-band")

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 16
    assert len(payload["layers"]) == 16
    assert all(
        layer["band"] in {"delta", "theta", "alpha", "beta", "gamma"} for layer in payload["layers"]
    )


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


def test_scpn_compile_step_state_audio_sec_layers_and_refusals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise /api/v1/scpn/compile and downstream endpoints with provenance and 422 refusals."""
    client = _fresh_client()
    emp_weights = [[0.0 if i == j else 0.25 for j in range(16)] for i in range(16)]
    compiled = client.post(
        "/api/v1/scpn/compile",
        json={
            "objective": "phase_synchronisation",
            "dt_s": 0.001,
            "seed": 108,
            "iaf_hz": 10.4,
            "respiratory_resonance_hz": 0.10,
            "calibrated_from_measurement": True,
            "empirical_estimator": "wpli",
            "empirical_weights": emp_weights,
            "empirical_effective_samples": 120.0,
        },
    )
    assert compiled.status_code == 200
    body = compiled.json()
    assert body["status"] == "compiled"
    assert body["model_name"] == "fluctara.compiled-kuramoto-sakaguchi-prc"
    assert body["model_version"] == "1.0.0"
    assert len(body["program_sha256"]) == 64
    assert body["calibrated"] is True
    assert body["illustrative"] is True
    assert len(body["node_names"]) == 16

    layers = client.get("/api/v1/scpn/layers/frequency-band", params={"mode": "compiled"})
    assert layers.status_code == 200
    assert layers.json()["layers"][0]["name"] == "auditory_a1_left"

    step = client.post("/api/v1/scpn/step", params={"n_steps": 25})
    assert step.status_code == 200
    step_json = step.json()
    assert step_json["snapshot"]["step_count"] == 25
    assert step_json["snapshot"]["program_sha256"] == body["program_sha256"]
    assert "metastability" in step_json["snapshot"]
    assert "beat_hz" in step_json["audio_mapping"]

    state = client.get("/api/v1/scpn/state")
    assert state.status_code == 200
    assert state.json()["step_count"] == 25

    audio = client.get("/api/v1/scpn/audio")
    assert audio.status_code == 200
    assert "entrainment_intensity" in audio.json()

    sec = client.get("/api/v1/scpn/sec")
    assert sec.status_code in (200, 501)
    if sec.status_code == 200:
        assert 0.0 <= sec.json()["coherence_score"] <= 1.0
    assert client.get("/api/v1/scpn/sec", params={"dt": 0.0}).status_code == 422

    # Exercise 501 fallback when SEC evaluator is absent on compiled bridge.
    assert scpn_module._bridge is not None
    monkeypatch.setattr(scpn_module._bridge, "_sec", None, raising=False)
    assert client.get("/api/v1/scpn/sec").status_code == 501

    reset = client.post("/api/v1/scpn/reset")
    assert reset.status_code == 200
    assert client.get("/api/v1/scpn/state").json()["step_count"] == 0

    # Caller-safe 422 and 503 refusals.
    bad_pair = client.post("/api/v1/scpn/compile", json={"empirical_estimator": "wpli"})
    assert bad_pair.status_code == 422
    assert "supplied together" in bad_pair.json()["detail"]

    bad_dt = client.post("/api/v1/scpn/compile", json={"dt_s": 9.0})
    assert bad_dt.status_code == 422
    assert "dt_s must be within" in bad_dt.json()["detail"]

    bad_step = client.post("/api/v1/scpn/step", params={"n_steps": 0})
    assert bad_step.status_code == 422

    def _unavailable(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("internal detail hidden from caller")

    monkeypatch.setattr(scpn_module, "CompiledKuramotoBridge", _unavailable)
    unavailable = client.post("/api/v1/scpn/compile", json={})
    assert unavailable.status_code == 503
    assert "internal detail" not in unavailable.json()["detail"]
    monkeypatch.undo()

    # Restore classic UPDE bridge so subsequent tests see standard state.
    assert client.post("/api/v1/scpn/init").status_code == 200
