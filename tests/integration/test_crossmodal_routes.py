# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-modal Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/crossmodal`` route module.

Drives the real cross-modal entrainment HTTP surface through ``TestClient``
against the live ``CrossModalSynchronizer`` singleton (no mocks): modality
registration, master-clock set/read, phase update, the ``tick`` correction
frame, the status snapshot, pattern application (the four named patterns and the
unknown-pattern 404), the stateless Schumann / Solfeggio / golden-ratio
frequency catalogues, and the auth contract (no exempt prefix -> 401 anonymous).
The surface is an intentionally shared stateless/entrainment calculator with a
process-global engine — reset between tests here for determinism. The underlying
phase-lock maths lives in ``tests/unit/test_cross_modal.py``; this file pins the
HTTP route contract.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.crossmodal as cm_module
from fluctara.platform.auth import create_token
from fluctara.protocols.cross_modal import (
    PATTERNS,
    SCHUMANN_HARMONICS,
    SOLFEGGIO,
    golden_ratio_set,
)
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


@pytest.fixture(autouse=True)
def reset_engine() -> Iterator[None]:
    """Each test starts from a fresh cross-modal synchronizer singleton."""
    cm_module._engine = None
    yield
    cm_module._engine = None


def _as(app: FastAPI, uid: str = "cm-user") -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


class TestModalityAndMaster:
    def test_register_returns_ack(self, app: FastAPI) -> None:
        r = _as(app).post(
            "/api/v1/crossmodal/register", json={"modality": "audio", "frequency": 10.0}
        )
        assert r.status_code == 200
        assert r.json() == {"status": "ok", "modality": "audio"}

    def test_get_master_defaults_and_hasattr_fallback(self, app: FastAPI) -> None:
        r = _as(app).get("/api/v1/crossmodal/master")
        assert r.status_code == 200
        body = r.json()
        assert body["master_frequency"] == 10.0
        assert body["sync_mode"] == "phase_locked"
        assert isinstance(body["master_phase"], float)

    def test_set_master_valid_and_invalid_mode(self, app: FastAPI) -> None:
        cm = _as(app)
        ok = cm.post("/api/v1/crossmodal/master", json={"frequency": 12.0, "mode": "harmonic"})
        assert ok.status_code == 200
        assert ok.json() == {"status": "ok", "frequency": 12.0, "mode": "harmonic"}
        # The change is visible via both /state and /master.
        assert cm.get("/api/v1/crossmodal/state").json()["master_frequency"] == 12.0
        assert cm.get("/api/v1/crossmodal/state").json()["sync_mode"] == "harmonic"
        master = cm.get("/api/v1/crossmodal/master").json()
        assert master["master_frequency"] == 12.0
        assert master["sync_mode"] == "harmonic"
        bad = cm.post("/api/v1/crossmodal/master", json={"frequency": 10.0, "mode": "bogus"})
        assert bad.status_code == 400

    def test_update_phase_ack(self, app: FastAPI) -> None:
        cm = _as(app)
        cm.post("/api/v1/crossmodal/register", json={"modality": "visual", "frequency": 10.0})
        r = cm.post("/api/v1/crossmodal/update", json={"modality": "visual", "phase": 0.5})
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}


class TestTickAndState:
    def test_tick_frame_on_empty_engine(self, app: FastAPI) -> None:
        r = _as(app).post("/api/v1/crossmodal/tick")
        assert r.status_code == 200
        body = r.json()
        assert body["master_frequency"] == 10.0
        assert body["sync_mode"] == "phase_locked"
        assert body["quality"] == "excellent"
        assert body["corrections"] == {}
        assert set(body) == {
            "master_frequency",
            "master_phase",
            "sync_mode",
            "quality",
            "avg_error_deg",
            "corrections",
        }

    def test_state_reports_registered_modalities(self, app: FastAPI) -> None:
        cm = _as(app)
        cm.post(
            "/api/v1/crossmodal/register",
            json={"modality": "audio", "frequency": 8.0, "harmonic_ratio": 2.0},
        )
        state = cm.get("/api/v1/crossmodal/state").json()
        assert state["master_frequency"] == 10.0
        assert state["sync_mode"] == "phase_locked"
        assert "audio" in state["modalities"]
        assert state["modalities"]["audio"]["harmonic_ratio"] == 2.0


class TestPatterns:
    def test_list_patterns_matches_registry(self, app: FastAPI) -> None:
        r = _as(app).get("/api/v1/crossmodal/patterns")
        assert r.status_code == 200
        assert set(r.json()["patterns"]) == set(PATTERNS)
        assert "deep_theta" in r.json()["patterns"]

    def test_apply_known_pattern_registers_its_modalities(self, app: FastAPI) -> None:
        cm = _as(app)
        r = cm.post("/api/v1/crossmodal/pattern", json={"pattern_name": "gamma_40_sync"})
        assert r.status_code == 200
        assert r.json() == {"status": "applied", "pattern": "gamma_40_sync"}
        state = cm.get("/api/v1/crossmodal/state").json()
        assert set(state["modalities"]) == set(PATTERNS["gamma_40_sync"]["modalities"])
        assert state["master_frequency"] == 40.0
        assert state["sync_mode"] == "harmonic"

    def test_apply_unknown_pattern_is_404(self, app: FastAPI) -> None:
        r = _as(app).post("/api/v1/crossmodal/pattern", json={"pattern_name": "nope"})
        assert r.status_code == 404


class TestFrequencyCatalogues:
    def test_schumann(self, app: FastAPI) -> None:
        assert _as(app).get("/api/v1/crossmodal/frequencies/schumann").json() == {
            "harmonics": SCHUMANN_HARMONICS
        }

    def test_solfeggio(self, app: FastAPI) -> None:
        assert _as(app).get("/api/v1/crossmodal/frequencies/solfeggio").json() == {
            "frequencies": SOLFEGGIO
        }

    def test_golden_ratio_default_and_parametrised(self, app: FastAPI) -> None:
        cm = _as(app)
        default = cm.get("/api/v1/crossmodal/frequencies/golden").json()["frequencies"]
        assert default == golden_ratio_set(8.0, 8)
        assert default[0] == 8.0
        custom = cm.get(
            "/api/v1/crossmodal/frequencies/golden", params={"base_hz": 5.0, "count": 3}
        ).json()["frequencies"]
        assert custom == golden_ratio_set(5.0, 3)
        assert len(custom) == 3
        # Extreme counts (which previously overflowed PHI**i) and non-finite/non-positive
        # base frequencies are rejected with 422 rather than HTTP 500.
        for bad_params in (
            {"count": 2000},
            {"count": 0},
            {"base_hz": "nan"},
            {"base_hz": 0.0},
            {"base_hz": 25000.0},
        ):
            assert (
                cm.get("/api/v1/crossmodal/frequencies/golden", params=bad_params).status_code
                == 422
            )


class TestAuthContract:
    def test_no_token_is_rejected(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/crossmodal/patterns").status_code == 401
        assert anon.get("/api/v1/crossmodal/frequencies/schumann").status_code == 401
        assert (
            anon.post(
                "/api/v1/crossmodal/register", json={"modality": "audio", "frequency": 10.0}
            ).status_code
            == 401
        )
