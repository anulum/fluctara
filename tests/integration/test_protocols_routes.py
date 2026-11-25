# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocol Route Contract Tests
"""End-to-end contract tests for the generation / reference / calculator surface
of ``/api/v1/protocols``.

The pre-built audio-template CRUD and per-caller template-session lifecycle are
pinned in ``tests/integration/test_protocol_template_audio_routes.py`` and
``tests/integration/test_protocol_session_authz.py`` (which also cover the generic
``/sessions`` owner scoping). This file pins the *residual* surface those leave
uncovered (no mocks; the routes run the real iaf / theta-gamma / ans / breath
modules): the ``/types`` and ``/info/{type}`` catalogues, the IAF estimator (with and without a
valid cognitive state) and EEG detector, theta-gamma PAC + mode catalogue, the ANS
selector + catalogue, the breath pacer + pattern catalogue, the template error
branches (unknown category / template / template-session / template-audio → 404),
and the auth contract (non-exempt prefix -> 401 anonymous). The four queued audio
generators are pinned in ``tests/integration/test_protocol_generator_audio_routes.py``.

The template audio route is a queued generator pinned in
``tests/integration/test_protocol_template_audio_routes.py``; its former manual
``bit_depth`` guard, unreachable behind the ``Literal[16, 24, 32]`` field, is gone.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.protocols.breath_patterns import PATTERNS as CITED_PATTERNS
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/protocols"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the calculators; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.protocols.require_biometric_choice", lambda user_id: None)


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    return _app


def _as(user_id: str = "pr-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestReferenceCatalogues:
    def test_types(self, app: FastAPI) -> None:
        body = _as().get(f"{_BASE}/types").json()
        assert set(body["types"]) == {
            "gamma",
            "vagus",
            "hrv",
            "tinnitus",
            "iaf",
            "theta_gamma",
            "ans",
            "breath_pacer",
        }

    def test_info_for_gamma(self, app: FastAPI) -> None:
        body = _as().get(f"{_BASE}/info/gamma").json()
        assert "Gamma" in body["name"]
        assert body["duration_minutes"] == 60

    def test_info_for_tinnitus_lists_only_the_offered_sounds(self, app: FastAPI) -> None:
        """Neuromodulation is withdrawn, so the catalogue does not offer it."""
        body = _as().get(f"{_BASE}/info/tinnitus").json()
        assert body["protocols"] == ["notched_music", "residual_inhibition", "masking"]

    def test_theta_gamma_modes(self, app: FastAPI) -> None:
        modes = _as().get(f"{_BASE}/theta-gamma/modes").json()["modes"]
        assert {"memory_encoding", "attention", "creativity"} <= set(modes)
        assert modes["memory_encoding"]["theta_hz"] == 6.0

    def test_ans_protocols(self, app: FastAPI) -> None:
        protocols = _as().get(f"{_BASE}/ans/protocols").json()["protocols"]
        assert protocols
        sample = next(iter(protocols.values()))
        assert {"primary_hz", "carrier_hz", "breathing_rate_bpm", "description"} <= set(sample)

    def test_breath_patterns(self, app: FastAPI) -> None:
        patterns = _as().get(f"{_BASE}/breath/patterns").json()["patterns"]
        assert {"coherence", "box"} <= set(patterns)
        assert patterns["coherence"]["freq_hz"] == 0.1

    def test_breath_patterns_serve_each_cited_phase_sequence(self, app: FastAPI) -> None:
        patterns = _as().get(f"{_BASE}/breath/patterns").json()["patterns"]
        assert set(patterns) == set(CITED_PATTERNS)
        for pattern_id, cited in CITED_PATTERNS.items():
            served = patterns[pattern_id]
            assert served["phases"] == [[p.kind.value, p.seconds] for p in cited.phases]
            assert served["citation"] == cited.citation
        sigh = patterns["physiological_sigh"]["phases"]
        assert [kind for kind, _ in sigh] == ["inhale", "inhale_top_up", "exhale"]
        assert max(sigh, key=lambda phase: phase[1])[0] == "exhale"

    def test_breath_start_paces_the_sigh_with_two_inhales(self, app: FastAPI) -> None:
        body = _as().post(f"{_BASE}/breath/start", json={"pattern": "physiological_sigh"}).json()
        assert body["phases"] == [["inhale", 1.5], ["inhale_top_up", 1.5], ["exhale", 6.0]]


class TestCalculators:
    def test_iaf_estimate_invalid_state_yields_no_recommendation(self, app: FastAPI) -> None:
        # The default cognitive_state "resting" is not a CognitiveState -> recommendation None.
        body = _as().post(f"{_BASE}/iaf/estimate", json={"age": 30}).json()
        assert 7.0 <= body["iaf_hz"] <= 13.0
        assert "bands" in body
        assert body["recommendation"] is None

    def test_iaf_estimate_valid_state_yields_recommendation(self, app: FastAPI) -> None:
        body = (
            _as()
            .post(
                f"{_BASE}/iaf/estimate",
                json={"age": 30, "cognitive_state": "focus", "meditation_experience": True},
            )
            .json()
        )
        assert body["recommendation"] is not None
        assert isinstance(body["recommendation"], dict)

    def test_iaf_from_eeg(self, app: FastAPI) -> None:
        signal = [0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, -0.5] * 32
        body = (
            _as()
            .post(f"{_BASE}/iaf/from-eeg", json={"signal": signal, "sample_rate": 256.0})
            .json()
        )
        assert {"iaf_hz", "bands", "confidence"} <= set(body)

    def test_theta_gamma_pac(self, app: FastAPI) -> None:
        signal = [0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, -0.5] * 64
        body = (
            _as()
            .post(f"{_BASE}/theta-gamma/pac", json={"signal": signal, "sample_rate": 256.0})
            .json()
        )
        assert {
            "modulation_index",
            "preferred_phase",
            "coupling_strength",
            "theta_power",
            "gamma_power",
        } <= set(body)

    def test_ans_select(self, app: FastAPI) -> None:
        body = (
            _as()
            .post(
                f"{_BASE}/ans/select",
                json={"rmssd_ms": 40.0, "sdnn_ms": 50.0, "lf_power": 0.4, "hf_power": 0.3},
            )
            .json()
        )
        assert {
            "mode",
            "primary_hz",
            "carrier_hz",
            "breathing_rate_bpm",
            "duration_min",
            "description",
        } <= set(body)


class TestBreathPacer:
    def test_breath_start(self, app: FastAPI) -> None:
        body = _as().post(f"{_BASE}/breath/start", json={"pattern": "box"}).json()
        assert isinstance(body, dict)
        assert body


class TestTemplateErrorBranches:
    def test_unknown_category_is_404(self, app: FastAPI) -> None:
        assert _as().get(f"{_BASE}/templates/category/not-a-category").status_code == 404

    def test_unknown_template_is_404(self, app: FastAPI) -> None:
        assert _as().get(f"{_BASE}/templates/not-a-template").status_code == 404

    def test_known_template_is_returned_by_id(self, app: FastAPI) -> None:
        listed = _as().get(f"{_BASE}/templates").json()["protocols"]
        assert listed
        tid = listed[0]["id"]
        got = _as().get(f"{_BASE}/templates/{tid}")
        assert got.status_code == 200
        assert got.json()["id"] == tid

    def test_unknown_template_session_start_is_404(self, app: FastAPI) -> None:
        r = _as().post(f"{_BASE}/templates/not-a-template/session/start")
        assert r.status_code == 404

    def test_unknown_template_audio_is_404(self, app: FastAPI) -> None:
        r = _as().post(
            f"{_BASE}/templates/not-a-template/audio", json={"sample_rate": 44100, "bit_depth": 16}
        )
        assert r.status_code == 404


class TestProtocolSessions:
    """The generic per-caller session lifecycle: POST /sessions/start,
    GET /sessions, POST /sessions/{id}/stop (own → 200, foreign/unknown → 404)."""

    def test_start_lists_and_stops_own_session(self, app: FastAPI) -> None:
        c = _as("session-owner")
        started = c.post(f"{_BASE}/sessions/start", json={"protocol_type": "gamma"})
        assert started.status_code == 200
        body = started.json()
        sid = body["session_id"]
        assert body["protocol_type"] == "gamma"
        assert body["ended_at"] is None

        listed = c.get(f"{_BASE}/sessions").json()["sessions"]
        assert any(s["session_id"] == sid for s in listed)

        stopped = c.post(f"{_BASE}/sessions/{sid}/stop")
        assert stopped.status_code == 200
        assert stopped.json()["session_id"] == sid

    def test_stop_unknown_session_is_404(self, app: FastAPI) -> None:
        r = _as().post(f"{_BASE}/sessions/nonexistent/stop")
        assert r.status_code == 404
        assert r.json()["detail"] == "Session not found"

    def test_stop_foreign_session_is_404(self, app: FastAPI) -> None:
        # A session is owner-scoped: another caller cannot stop it (reads as
        # not-found rather than leaking its existence).
        owner = _as("alice-protocols")
        sid = owner.post(f"{_BASE}/sessions/start", json={"protocol_type": "gamma"}).json()[
            "session_id"
        ]
        assert _as("mallory-protocols").post(f"{_BASE}/sessions/{sid}/stop").status_code == 404


class TestAuthContract:
    def test_surface_requires_authentication(self) -> None:
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/types").status_code == 401
        assert anon.post(f"{_BASE}/gamma/generate", json={"duration_s": 1.0}).status_code == 401
        assert anon.get(f"{_BASE}/breath/patterns").status_code == 401


class TestNonFiniteRequestNumericsAre422:
    """A non-finite client float (JSON NaN/Infinity) into a protocol request is
    a 422, never a NaN feeding the audio/DSP engine.

    Every request model here carries ``model_config = ConfigDict(allow_inf_nan=
    False)`` so a NaN carrier frequency, an infinite duration (``gt=0`` alone
    admits ``+inf``), or a non-finite PAC band never reaches signal synthesis.
    """

    NAN = float("nan")
    INF = float("inf")

    def _post_nonfinite(self, path: str, payload: dict[str, object]) -> int:
        resp = _as().post(
            f"{_BASE}{path}",
            content=json.dumps(payload, allow_nan=True).encode(),
            headers={"content-type": "application/json"},
        )
        return int(resp.status_code)

    @pytest.mark.parametrize(
        ("path", "payload"),
        [
            ("/gamma/generate", {"carrier_frequency": NAN}),
            ("/gamma/generate", {"modulation_depth": INF}),
            ("/gamma/generate", {"duration_s": INF}),  # gt=0 alone admits +inf
            ("/vagus/generate", {"intensity": NAN}),
            ("/hrv/generate", {"breathing_rate": INF}),
            ("/tinnitus/generate", {"tinnitus_frequency": NAN}),
            ("/tinnitus/generate", {"notch_width": INF}),
            ("/theta-gamma/pac", {"signal": [0.1] * 8, "gamma_hz": NAN}),
            ("/theta-gamma/pac", {"signal": [0.1] * 8, "bandwidth": INF}),
            ("/iaf/from-eeg", {"signal": [0.1] * 8, "sample_rate": NAN}),
            ("/ans/select", {"rmssd_ms": NAN}),
        ],
    )
    def test_non_finite_is_422(self, path: str, payload: dict[str, object]) -> None:
        assert self._post_nonfinite(path, payload) == 422

    def test_non_finite_signal_element_is_422(self) -> None:
        # A NaN inside the list[float] signal is rejected element-wise.
        assert self._post_nonfinite("/theta-gamma/pac", {"signal": [0.1, self.NAN, 0.2]}) == 422
        assert self._post_nonfinite("/iaf/from-eeg", {"signal": [0.1, self.NAN, 0.2]}) == 422


class TestIAFAndPACInputBounds:
    """``POST /iaf/from-eeg`` and ``POST /theta-gamma/pac`` bound signal length and rates."""

    @pytest.mark.parametrize(
        ("payload", "bad_field"),
        [
            ({"signal": [], "sample_rate": 256.0}, "signal"),
            ({"signal": [0.0] * 65537, "sample_rate": 256.0}, "signal"),
            ({"signal": [True, 0.1, 0.2, 0.3], "sample_rate": 256.0}, "signal"),
            ({"signal": [0.1] * 8, "sample_rate": 0.0}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": -256.0}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": 100_001.0}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": 1e20}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": 1e308}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": True}, "sample_rate"),
        ],
    )
    def test_iaf_from_eeg_rejects_out_of_bounds_or_boolean_inputs(
        self, payload: dict[str, object], bad_field: str
    ) -> None:
        """Empty/oversized signals, booleans, and out-of-range sample rates answer 422."""
        r = _as().post(f"{_BASE}/iaf/from-eeg", json=payload)
        assert r.status_code == 422
        assert r.json()["detail"][0]["loc"][:2] == ["body", bad_field]

    def test_iaf_from_eeg_accepts_upper_sample_rate_and_single_sample(self) -> None:
        """Both endpoints of the valid range (1 sample, 100 000 Hz) answer 200."""
        r = _as().post(f"{_BASE}/iaf/from-eeg", json={"signal": [0.1], "sample_rate": 100_000.0})
        assert r.status_code == 200
        assert r.json()["iaf_hz"] == 10.0

    @pytest.mark.parametrize(
        ("payload", "bad_field"),
        [
            ({"signal": [], "sample_rate": 256.0}, "signal"),
            ({"signal": [0.0] * 65537, "sample_rate": 256.0}, "signal"),
            ({"signal": [False, 0.1, 0.2, 0.3], "sample_rate": 256.0}, "signal"),
            ({"signal": [0.1] * 8, "sample_rate": 0.0}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": -1.0}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": 100_001.0}, "sample_rate"),
            ({"signal": [0.1] * 8, "sample_rate": True}, "sample_rate"),
            ({"signal": [0.1] * 8, "theta_hz": 0.0}, "theta_hz"),
            ({"signal": [0.1] * 8, "theta_hz": 50_001.0}, "theta_hz"),
            ({"signal": [0.1] * 8, "theta_hz": True}, "theta_hz"),
            ({"signal": [0.1] * 8, "gamma_hz": 0.0}, "gamma_hz"),
            ({"signal": [0.1] * 8, "gamma_hz": 50_001.0}, "gamma_hz"),
            ({"signal": [0.1] * 8, "gamma_hz": True}, "gamma_hz"),
            ({"signal": [0.1] * 8, "bandwidth": 0.0}, "bandwidth"),
            ({"signal": [0.1] * 8, "bandwidth": 50_001.0}, "bandwidth"),
            ({"signal": [0.1] * 8, "bandwidth": True}, "bandwidth"),
            ({"signal": [0.1] * 8, "gamma_bandwidth": 0.0}, "gamma_bandwidth"),
            ({"signal": [0.1] * 8, "gamma_bandwidth": 50_001.0}, "gamma_bandwidth"),
            ({"signal": [0.1] * 8, "gamma_bandwidth": True}, "gamma_bandwidth"),
        ],
    )
    def test_pac_rejects_out_of_bounds_or_boolean_inputs(
        self, payload: dict[str, object], bad_field: str
    ) -> None:
        """PAC refuses empty/oversized signals, booleans, and invalid rates/bands with 422."""
        r = _as().post(f"{_BASE}/theta-gamma/pac", json=payload)
        assert r.status_code == 422
        assert r.json()["detail"][0]["loc"][:2] == ["body", bad_field]

    def test_pac_accepts_upper_sample_rate_boundary(self) -> None:
        """Valid upper-bound sample_rate (100 000 Hz) answers 200 with finite metrics."""
        r = _as().post(
            f"{_BASE}/theta-gamma/pac",
            json={"signal": [0.1] * 16, "sample_rate": 100_000.0},
        )
        assert r.status_code == 200
        assert r.json()["modulation_index"] >= 0.0
