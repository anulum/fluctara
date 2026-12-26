# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Routes
"""Integration tests for `/api/v1/scpn/*` UPDE, stochastic, and compiled Kuramoto routes."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.scpn as scpn_module
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.contracts.calibration_passport import (
    BreathResonanceComponent,
    BreathResonanceProvenance,
    IafComponent,
    IafProvenance,
)
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.personalization.calibration_passport import CalibrationPassportService
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import SQLAlchemyRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.scpn.bridge import _HAS_RUST, StochasticSCPNBridge
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")


@pytest.fixture(autouse=True, scope="module")
def _paying_account(pro_members: None) -> None:
    """Every test of this module uses a tool of the Pro plan."""


_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client(user_id: str = "test") -> TestClient:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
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
    """Evaluate the SEC functional after one solver step."""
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


def test_state_lazily_constructs_rust_bridge_without_init() -> None:
    """A read endpoint hit before /init constructs a default per-account Rust UPDE bridge."""
    scpn_module.clear_scpn_bridges()
    assert scpn_module.get_account_bridge("test") is None
    assert scpn_module.get_account_bridge_source("test") is None
    client = _fresh_client()
    resp = client.get("/api/v1/scpn/state")
    assert resp.status_code == 200
    assert scpn_module.get_account_bridge("test") is not None
    assert scpn_module.get_account_bridge_source("test") == "rust"


def test_stochastic_bridge_dispatch() -> None:
    """Inject a real StochasticSCPNBridge so stochastic dispatch branches are exercised."""
    scpn_module.set_account_bridge("test", StochasticSCPNBridge(), "rust")
    client = _fresh_client()

    step = client.post("/api/v1/scpn/step", params={"n_steps": 2})
    assert step.status_code == 200
    assert "snapshot" in step.json()
    assert "audio_mapping" not in step.json()

    audio = client.get("/api/v1/scpn/audio")
    assert audio.status_code == 200
    assert audio.json() == {"error": "audio_mapping not available for stochastic bridge"}

    sec = client.get("/api/v1/scpn/sec")
    assert sec.status_code == 200
    assert sec.json() == {"error": "SEC not available for stochastic bridge"}


def test_unexpected_backend_returns_500() -> None:
    """An unknown bridge type trips the route dispatch guards cleanly."""
    # A plain object is not a bridge type on purpose, so the setter is called untyped.
    set_bridge_untyped: Callable[..., object] = scpn_module.set_account_bridge
    set_bridge_untyped("test", object(), "unknown")
    try:
        client = _fresh_client()

        step = client.post("/api/v1/scpn/step")
        assert step.status_code == 500
        assert step.json()["detail"] == "Unexpected SCPN bridge backend"

        state = client.get("/api/v1/scpn/state")
        assert state.status_code == 500
        assert state.json()["detail"] == "Unexpected SCPN bridge backend"
    finally:
        scpn_module.set_account_bridge("test", None)


def test_reset_is_noop_when_uninitialised() -> None:
    """/reset before any bridge exists for the caller succeeds without constructing one."""
    scpn_module.clear_scpn_bridges()
    client = _fresh_client()
    resp = client.post("/api/v1/scpn/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"
    assert scpn_module.get_account_bridge("test") is None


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
    tmp_path: Path,
) -> None:
    """Exercise /api/v1/scpn/compile with user-entered anchors, seed_decimal, and 422 refusals."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    scpn_module.clear_scpn_bridges()
    client = _fresh_client()
    assert (
        client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        ).status_code
        == 200
    )
    emp_weights = [[0.0 if i == j else 0.25 for j in range(16)] for i in range(16)]

    # Client-supplied calibrated_from_measurement is rejected with 422 (extra="forbid").
    forged_flag = client.post(
        "/api/v1/scpn/compile",
        json={"calibrated_from_measurement": True},
    )
    assert forged_flag.status_code == 422

    compiled = client.post(
        "/api/v1/scpn/compile",
        json={
            "objective": "phase_synchronisation",
            "dt_s": 0.001,
            "seed_decimal": "18446744073709551615",
            "iaf_hz": 10.4,
            "respiratory_resonance_hz": 0.10,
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
    assert body["seed_decimal"] == "18446744073709551615"
    assert body["calibrated"] is False
    assert body["passport_sha256"] is None
    assert body["iaf_source_record_id"] is None
    assert body["breath_resonance_source_record_id"] is None
    assert body["illustrative"] is True
    assert len(body["node_names"]) == 16

    layers = client.get("/api/v1/scpn/layers/frequency-band", params={"mode": "compiled"})
    assert layers.status_code == 200
    assert layers.json()["layers"][0]["name"] == "auditory_a1_left"
    assert layers.json()["layers"][0]["frequency_hz"] == pytest.approx(10.4, abs=0.5)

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
    active_bridge = scpn_module.get_account_bridge("test")
    assert active_bridge is not None
    monkeypatch.setattr(active_bridge, "_sec", None, raising=False)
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


def test_scpn_per_account_isolation_registry_eviction_passport_consent_and_erasure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two accounts never read or mutate each other's bridge; passport consent & erasure hold."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "scpn-route-passport-key")
    reset_rights_store()
    scpn_module.clear_scpn_bridges()

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _override_db() -> Iterator[Any]:
        with session_factory() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = _override_db

    alice = TestClient(app)
    alice.headers["Authorization"] = f"Bearer {create_token('alice-scpn', _AUTH_SECRET)}"
    bob = TestClient(app)
    bob.headers["Authorization"] = f"Bearer {create_token('bob-scpn', _AUTH_SECRET)}"

    try:
        # mode=compiled before compiling falls back cleanly to the 16 UPDE layers.
        uncompiled_layers = alice.get(
            "/api/v1/scpn/layers/frequency-band", params={"mode": "compiled"}
        ).json()
        assert uncompiled_layers["count"] == 16

        # 1. Multi-account bridge isolation (K1): Alice compiles 8.5 Hz, Bob compiles 12.5 Hz.
        for client in (alice, bob):
            assert (
                client.post(
                    "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
                ).status_code
                == 200
            )
        alice_comp = alice.post("/api/v1/scpn/compile", json={"iaf_hz": 8.5, "seed": 1}).json()
        bob_comp = bob.post("/api/v1/scpn/compile", json={"iaf_hz": 12.5, "seed": 2}).json()
        assert alice_comp["program_sha256"] != bob_comp["program_sha256"]

        assert alice.post("/api/v1/scpn/step", params={"n_steps": 12}).status_code == 200
        assert alice.get("/api/v1/scpn/state").json()["step_count"] == 12
        assert bob.get("/api/v1/scpn/state").json()["step_count"] == 0

        alice_layers = alice.get(
            "/api/v1/scpn/layers/frequency-band", params={"mode": "compiled"}
        ).json()["layers"]
        bob_layers = bob.get(
            "/api/v1/scpn/layers/frequency-band", params={"mode": "compiled"}
        ).json()["layers"]
        assert alice_layers[0]["frequency_hz"] == pytest.approx(8.5, abs=0.5)
        assert bob_layers[0]["frequency_hz"] == pytest.approx(12.5, abs=0.5)
        assert alice_layers[0]["frequency_hz"] < 9.0 < 12.0 < bob_layers[0]["frequency_hz"]

        # Bob resetting his bridge leaves Alice's step_count at 12.
        assert bob.post("/api/v1/scpn/reset").status_code == 200
        assert alice.get("/api/v1/scpn/state").json()["step_count"] == 12

        # 2. Server-verified CalibrationPassport + PUR-PERSONALISE USE gate (K2/C1).
        now = datetime(2026, 11, 19, 9, 0, tzinfo=UTC)
        with session_factory() as db:
            passport = CalibrationPassportService(db).record_measured(
                "alice-scpn",
                iaf=IafComponent(
                    iaf_hz=9.75,
                    provenance=IafProvenance.MEASURED_EEG,
                    measured_at=now,
                    source_record_id="eeg.iaf.alice.1",
                ),
                breath_resonance=BreathResonanceComponent(
                    frequency_hz=0.09,
                    provenance=BreathResonanceProvenance.MEASURED_HRV_SWEEP,
                    measured_at=now,
                    source_record_id="hrv.sweep.alice.1",
                ),
                now=now,
            )

        # Without PUR-PERSONALISE consent, compile succeeds with uncalibrated defaults.
        no_consent = alice.post("/api/v1/scpn/compile", json={"seed": 3}).json()
        assert no_consent["calibrated"] is False
        assert no_consent["passport_sha256"] is None

        # Grant PUR-PERSONALISE -> compile reads passport and attests calibrated=True.
        assert (
            alice.post(
                "/api/v1/privacy/consent",
                json={"purpose": "PUR-PERSONALISE", "granted": True},
            ).status_code
            == 200
        )
        with_consent = alice.post("/api/v1/scpn/compile", json={"seed": 3}).json()
        assert with_consent["calibrated"] is True
        assert with_consent["passport_sha256"] == passport.passport_sha256
        assert with_consent["iaf_source_record_id"] == "eeg.iaf.alice.1"
        assert with_consent["breath_resonance_source_record_id"] == "hrv.sweep.alice.1"

        # Missing PHI key on a sealed passport answers 503 with fixed caller sentence.
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
        key_missing = alice.post("/api/v1/scpn/compile", json={"seed": 3})
        assert key_missing.status_code == 503
        assert key_missing.json() == {
            "detail": "Personal calibration passport custody is unavailable"
        }
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "scpn-route-passport-key")

        # Revoking PUR-PERSONALISE immediately stops reading the stored passport.
        assert (
            alice.post(
                "/api/v1/privacy/consent",
                json={"purpose": "PUR-PERSONALISE", "granted": False},
            ).status_code
            == 200
        )
        revoked = alice.post("/api/v1/scpn/compile", json={"seed": 3}).json()
        assert revoked["calibrated"] is False
        assert revoked["passport_sha256"] is None

        # Corrupted stored passport answers 409 without leaking raw internals.
        assert (
            alice.post(
                "/api/v1/privacy/consent",
                json={"purpose": "PUR-PERSONALISE", "granted": True},
            ).status_code
            == 200
        )
        with session_factory() as db:
            svc = CalibrationPassportService(db)
            svc._store(
                "passport",
                svc._owner_key("alice-scpn"),
                {"passport": "corrupt"},
                user_id="alice-scpn",
            )
        corrupted = alice.post("/api/v1/scpn/compile", json={"seed": 3})
        assert corrupted.status_code == 409
        assert corrupted.json() == {"detail": "Stored calibration passport cannot be verified"}

        # 3. Privacy erasure deletes Alice's retained in-memory bridge while keeping Bob's.
        assert scpn_module.get_account_bridge("alice-scpn") is not None
        assert scpn_module.get_account_bridge("bob-scpn") is not None
        with session_factory() as db:
            SQLAlchemyRightsAdapter(db).process(
                RightsOperation.ERASURE, "alice-scpn", "job-erase-alice"
            )
        assert scpn_module.get_account_bridge("alice-scpn") is None
        assert scpn_module.get_account_bridge("bob-scpn") is not None

        # 4. Bounded LRU eviction & idle TTL expiry on _ScpnBridgeRegistry.
        fake_now = [100.0]
        reg = scpn_module._ScpnBridgeRegistry(
            max_accounts=2, idle_ttl_s=10.0, clock=lambda: fake_now[0]
        )
        reg.get_or_create("u1")
        fake_now[0] = 101.0
        reg.get_or_create("u2")
        fake_now[0] = 102.0
        reg.get_or_create("u1")  # touch u1 so u2 becomes LRU
        fake_now[0] = 103.0
        reg.get_or_create("u3")  # evicts u2
        assert reg.size() == 2
        assert reg.peek("u2") is None
        assert reg.peek("u1") is not None
        fake_now[0] = 120.0
        assert reg.size() == 0

        # Concurrent get_or_create race returns the slot inserted while constructing.
        race_reg = scpn_module._ScpnBridgeRegistry()
        real_construct = scpn_module._construct_default_bridge

        def _racing_construct() -> tuple[Any, str]:
            b, src = real_construct()
            race_reg.set("racer", b, src)
            return b, src

        monkeypatch.setattr(scpn_module, "_construct_default_bridge", _racing_construct)
        assert race_reg.get_or_create("racer").source == "rust"
        monkeypatch.setattr(scpn_module, "_construct_default_bridge", real_construct)
    finally:
        reset_rights_store()
        scpn_module.clear_scpn_bridges()
