# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocol Route Contract Tests
"""End-to-end contract tests for the generation / reference / calculator surface
of ``/api/v1/protocols``.

Exercises the real SQLite session tables, isolated ``PUR-BIOMETRIC`` rights store,
durable queued audio renderers, phase-scheduled templates, and real ``iaf``,
``theta_gamma``, ``ans``, and ``breath_pacer`` modules with zero global overrides.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.protocols.templates as templates
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.api.v1.protocols import BreathHRVRequest, TemplateAudioRequest
from fluctara.api.v1.protocols.generated_audio import rendered_wav_response
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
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
    """Yield an isolated in-memory SQLAlchemy session for protocol route tests."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path: Path) -> Iterator[None]:
    """Reset session tables, template cache, and isolated rights/billing stores."""
    saved_env = dict(os.environ)
    os.environ["FLUCTARA_RIGHTS_DB_PATH"] = str(tmp_path / "rights.db")
    os.environ["FLUCTARA_BILLING_DB_PATH"] = str(tmp_path / "billing.db")
    os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = "test-protocols-custody-key"
    os.environ.pop("POLAR_ACCESS_TOKEN", None)
    os.environ.pop("STRIPE_SECRET_KEY", None)
    reset_rights_store()
    templates._ACTIVE_TEMPLATE_SESSIONS.clear()
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    get_rights_store().record_grant(
        "pr-user",
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    try:
        yield
    finally:
        templates._ACTIVE_TEMPLATE_SESSIONS.clear()
        reset_rights_store()
        os.environ.clear()
        os.environ.update(saved_env)


@pytest.fixture
def app() -> FastAPI:
    """Return the shared FastAPI test application bound to the SQLite test engine."""
    return _app


def _as(user_id: str = "pr-user", *, raise_server_exceptions: bool = True) -> TestClient:
    """Return an authenticated TestClient bearing a signed token for ``user_id``."""
    c = TestClient(_app, raise_server_exceptions=raise_server_exceptions)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestReferenceCatalogues:
    """Reference catalogue endpoints under ``/api/v1/protocols``."""

    def test_types(self, app: FastAPI) -> None:
        """List all eight built-in clinical protocol types."""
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
        """Return reference metadata for the 40 Hz gamma protocol."""
        body = _as().get(f"{_BASE}/info/gamma").json()
        assert "Gamma" in body["name"]
        assert body["duration_minutes"] == 60

    def test_info_for_tinnitus_lists_only_the_offered_sounds(self, app: FastAPI) -> None:
        """Neuromodulation is withdrawn, so the catalogue does not offer it."""
        body = _as().get(f"{_BASE}/info/tinnitus").json()
        assert body["protocols"] == ["notched_music", "residual_inhibition", "masking"]

    def test_info_covers_all_eight_types_and_refuses_unknown(self, app: FastAPI) -> None:
        """Every listed type returns reference metadata; unknown types answer 404."""
        client = _as()
        types_list = client.get(f"{_BASE}/types").json()["types"]
        for ptype in types_list:
            resp = client.get(f"{_BASE}/info/{ptype}")
            assert resp.status_code == 200, (ptype, resp.text)
            payload = resp.json()
            assert payload["name"]
            assert payload["duration_minutes"] > 0
            assert payload["references"]
        missing = client.get(f"{_BASE}/info/unknown_protocol")
        assert missing.status_code == 404
        assert missing.json()["detail"] == "Protocol type not found"

    def test_theta_gamma_modes(self, app: FastAPI) -> None:
        """List theta-gamma coupling modes and verify memory-encoding defaults."""
        modes = _as().get(f"{_BASE}/theta-gamma/modes").json()["modes"]
        assert {"memory_encoding", "attention", "creativity"} <= set(modes)
        assert modes["memory_encoding"]["theta_hz"] == 6.0

    def test_ans_protocols(self, app: FastAPI) -> None:
        """List ANS protocol definitions with required stimulation fields."""
        protocols = _as().get(f"{_BASE}/ans/protocols").json()["protocols"]
        assert protocols
        sample = next(iter(protocols.values()))
        assert {"primary_hz", "carrier_hz", "breathing_rate_bpm", "description"} <= set(sample)

    def test_breath_patterns(self, app: FastAPI) -> None:
        """List breathing patterns including coherence and box presets."""
        patterns = _as().get(f"{_BASE}/breath/patterns").json()["patterns"]
        assert {"coherence", "box"} <= set(patterns)
        assert patterns["coherence"]["freq_hz"] == 0.1

    def test_breath_patterns_serve_each_cited_phase_sequence(self, app: FastAPI) -> None:
        """Match every served breathing pattern's phases and citation to the cited registry."""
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
        """Start a cyclic-sighing breath session with two inhales before the long exhale."""
        body = _as().post(f"{_BASE}/breath/start", json={"pattern": "physiological_sigh"}).json()
        assert body["phases"] == [["inhale", 1.5], ["inhale_top_up", 1.5], ["exhale", 6.0]]


class TestCalculators:
    """IAF, theta-gamma PAC, demo PAC, and ANS calculator routes."""

    def test_iaf_estimate_invalid_state_yields_no_recommendation(self, app: FastAPI) -> None:
        """Default cognitive_state 'resting' produces an IAF estimate with null recommendation."""
        body = _as().post(f"{_BASE}/iaf/estimate", json={"age": 30}).json()
        assert 7.0 <= body["iaf_hz"] <= 13.0
        assert "bands" in body
        assert body["recommendation"] is None

    def test_iaf_estimate_valid_state_yields_recommendation(self, app: FastAPI) -> None:
        """Valid CognitiveState 'focus' with meditation experience returns a recommendation."""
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
        """Detect IAF from raw EEG samples for a caller holding PUR-BIOMETRIC."""
        signal = [0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, -0.5] * 32
        body = (
            _as()
            .post(f"{_BASE}/iaf/from-eeg", json={"signal": signal, "sample_rate": 256.0})
            .json()
        )
        assert {"iaf_hz", "bands", "confidence"} <= set(body)

    def test_theta_gamma_pac(self, app: FastAPI) -> None:
        """Measure theta-gamma PAC with default bands for a consented caller."""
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
        """Select an ANS protocol from valid HRV metrics for a consented caller."""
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

    def test_demo_pac_sideband_bounds_and_biometric_gate(self, app: FastAPI) -> None:
        """Verify demo PAC, explicit gamma_bandwidth validation, and PUR-BIOMETRIC 403 gating."""
        demo = _as("unconsented-caller").post(
            f"{_BASE}/theta-gamma/demo/pac",
            json={"theta_hz": 6.0, "gamma_hz": 40.0, "coupling": 0.6},
        )
        assert demo.status_code == 200, demo.text
        assert demo.json()["source"] == "synthetic"
        assert "modulation_index" in demo.json()

        signal = [0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, -0.5] * 32
        explicit_ok = _as().post(
            f"{_BASE}/theta-gamma/pac",
            json={"signal": signal, "sample_rate": 256.0, "theta_hz": 6.0, "gamma_bandwidth": 12.0},
        )
        assert explicit_ok.status_code == 200, explicit_ok.text

        clipped = _as().post(
            f"{_BASE}/theta-gamma/pac",
            json={"signal": signal, "sample_rate": 256.0, "theta_hz": 6.0, "gamma_bandwidth": 6.0},
        )
        assert clipped.status_code == 422
        assert "gamma_bandwidth must exceed theta_hz" in clipped.text

        unconsented = _as("unconsented-caller")
        assert unconsented.post(f"{_BASE}/iaf/from-eeg", json={"signal": signal}).status_code == 403
        assert (
            unconsented.post(f"{_BASE}/theta-gamma/pac", json={"signal": signal}).status_code == 403
        )
        assert (
            unconsented.post(
                f"{_BASE}/ans/select",
                json={"rmssd_ms": 40.0, "sdnn_ms": 50.0, "lf_power": 0.4, "hf_power": 0.3},
            ).status_code
            == 403
        )
        assert unconsented.post(f"{_BASE}/iaf/estimate", json={"age": 30}).status_code == 200


class TestBreathPacer:
    """Breath-pacer session start route."""

    def test_breath_start(self, app: FastAPI) -> None:
        """Start a box-breathing session and return a populated session dict."""
        body = _as().post(f"{_BASE}/breath/start", json={"pattern": "box"}).json()
        assert isinstance(body, dict)
        assert body


class TestTemplateErrorBranches:
    """Template catalogue, browsing bounds, error branches, and guided session routes."""

    def test_unknown_category_is_404(self, app: FastAPI) -> None:
        """Return 404 when listing an unknown template category."""
        assert _as().get(f"{_BASE}/templates/category/not-a-category").status_code == 404

    def test_unknown_template_is_404(self, app: FastAPI) -> None:
        """Return 404 when fetching an unknown protocol template id."""
        assert _as().get(f"{_BASE}/templates/not-a-template").status_code == 404

    def test_known_template_is_returned_by_id(self, app: FastAPI) -> None:
        """Return a listed protocol template with matching id and digest."""
        listed = _as().get(f"{_BASE}/templates").json()["protocols"]
        assert listed
        tid = listed[0]["id"]
        got = _as().get(f"{_BASE}/templates/{tid}")
        assert got.status_code == 200
        assert got.json()["id"] == tid

    def test_unknown_template_session_start_is_404(self, app: FastAPI) -> None:
        """Return 404 when starting a template session for an unknown id."""
        r = _as().post(f"{_BASE}/templates/not-a-template/session/start")
        assert r.status_code == 404

    def test_unknown_template_audio_is_404(self, app: FastAPI) -> None:
        """Return 404 when requesting audio for an unknown template id."""
        r = _as().post(
            f"{_BASE}/templates/not-a-template/audio", json={"sample_rate": 44100, "bit_depth": 16}
        )
        assert r.status_code == 404

    def test_template_browsing_bounds_and_session_lifecycle(self, app: FastAPI) -> None:
        """Cover template browsing routes, query validation, and standalone session lifecycle."""
        client = _as()
        cats = client.get(f"{_BASE}/templates/categories")
        assert cats.status_code == 200
        assert cats.json()["categories"]

        focus = client.get(f"{_BASE}/templates/category/focus")
        assert focus.status_code == 200
        assert focus.json()["total"] >= 1

        pop = client.get(f"{_BASE}/templates/popular", params={"limit": 3})
        assert pop.status_code == 200
        assert pop.json()["total"] == 3
        assert client.get(f"{_BASE}/templates/popular", params={"limit": 0}).status_code == 422
        assert client.get(f"{_BASE}/templates/popular", params={"limit": -1}).status_code == 422
        assert client.get(f"{_BASE}/templates/popular", params={"limit": 51}).status_code == 422

        found = client.get(f"{_BASE}/templates/search", params={"q": " calm "})
        assert found.status_code == 200
        assert found.json()["query"] == "calm"
        assert found.json()["total"] >= 1
        assert client.get(f"{_BASE}/templates/search", params={"q": ""}).status_code == 422
        assert client.get(f"{_BASE}/templates/search", params={"q": "   "}).status_code == 422

        started_alias = client.post(f"{_BASE}/templates/power_nap/session/start")
        assert started_alias.status_code == 200

        started = client.post(f"{_BASE}/session/start/power_nap")
        assert started.status_code == 200
        sid = started.json()["session_id"]
        assert client.post(f"{_BASE}/session/start/not-a-template").status_code == 404

        assert client.get(f"{_BASE}/session/{sid}").status_code == 200
        assert client.get(f"{_BASE}/session/missing-session").status_code == 404
        assert client.post(f"{_BASE}/session/{sid}/next").status_code == 200
        assert client.post(f"{_BASE}/session/missing-session/next").status_code == 404
        assert client.post(f"{_BASE}/session/{sid}/stop").status_code == 200
        assert client.post(f"{_BASE}/session/missing-session/stop").status_code == 404


class TestQueuedAudioAndContracts:
    """Queued protocol WAV generators, template audio, and strict input contracts."""

    def test_queued_generators_and_template_audio_contracts(self, app: FastAPI) -> None:
        """Render all queued protocol WAV routes, verify carrier headers, and check refusals."""
        fresh_app = create_app()
        fresh_app.dependency_overrides[get_db] = _override_get_db
        with TestClient(fresh_app) as qc:
            headers_a = {"Authorization": f"Bearer {create_token('proto-q-a', _AUTH_SECRET)}"}
            headers_b = {"Authorization": f"Bearer {create_token('proto-q-b', _AUTH_SECRET)}"}

            r_gamma = qc.post(
                f"{_BASE}/gamma/generate",
                json={"duration_s": 0.2},
                headers={**headers_a, "Idempotency-Key": "p-gamma"},
            )
            assert r_gamma.status_code == 200, r_gamma.text
            assert r_gamma.headers["content-type"] == "audio/wav"
            assert r_gamma.headers["x-fluctara-carrier-hz"] == "250"
            assert float(r_gamma.headers["x-fluctara-carrier-level-dbfs"]) <= 0.0

            r_vagus = qc.post(
                f"{_BASE}/vagus/generate",
                json={
                    "duration_s": 0.2,
                    "mode": "anti_inflammatory",
                    "carrier_hz": 432,
                    "delivery": "binaural",
                },
                headers={**headers_a, "Idempotency-Key": "p-vagus"},
            )
            assert r_vagus.status_code == 200, r_vagus.text
            assert r_vagus.headers["x-fluctara-carrier-hz"] == "432"

            r_hrv = qc.post(
                f"{_BASE}/hrv/generate",
                json={"duration_s": 0.2},
                headers={**headers_a, "Idempotency-Key": "p-hrv"},
            )
            assert r_hrv.status_code == 200, r_hrv.text
            assert "x-fluctara-carrier-hz" not in r_hrv.headers

            r_tin_notch = qc.post(
                f"{_BASE}/tinnitus/generate",
                json={"duration_s": 0.2, "protocol": "notched_music"},
                headers={**headers_b, "Idempotency-Key": "p-tin-notch"},
            )
            assert r_tin_notch.status_code == 200, r_tin_notch.text

            r_tin_mask = qc.post(
                f"{_BASE}/tinnitus/generate",
                json={"duration_s": 0.2, "protocol": "masking"},
                headers={**headers_b, "Idempotency-Key": "p-tin-mask"},
            )
            assert r_tin_mask.status_code == 200, r_tin_mask.text

            r_tin_neuro = qc.post(
                f"{_BASE}/tinnitus/generate",
                json={"duration_s": 0.2, "protocol": "neuromodulation"},
                headers={**headers_b, "Idempotency-Key": "p-tin-neuro"},
            )
            assert r_tin_neuro.status_code == 422

            r_tin_zero = qc.post(
                f"{_BASE}/tinnitus/generate",
                json={
                    "duration_s": 0.2,
                    "protocol": "notched_music",
                    "tinnitus_frequency": 250.0,
                    "notch_width": 600.0,
                },
                headers={**headers_b, "Idempotency-Key": "p-tin-zero"},
            )
            assert r_tin_zero.status_code == 422

            r_tmpl = qc.post(
                f"{_BASE}/templates/deep_sleep_induction/audio",
                json={"duration_s": 0.2, "sample_rate": 8000, "bit_depth": 16},
                headers={**headers_b, "Idempotency-Key": "p-tmpl"},
            )
            assert r_tmpl.status_code == 200, r_tmpl.text
            assert r_tmpl.content[:4] == b"RIFF"

            r_tmpl_bad = qc.post(
                f"{_BASE}/templates/deep_focus/audio",
                json={"duration_s": 0.0003, "sample_rate": 8000},
                headers={**headers_b, "Idempotency-Key": "p-tmpl-bad"},
            )
            assert r_tmpl_bad.status_code == 422

            assert (
                qc.post(
                    f"{_BASE}/gamma/generate",
                    json={"duration_s": 0.2, "extra": 1},
                    headers={**headers_a, "Idempotency-Key": "p-gamma-extra"},
                ).status_code
                == 422
            )
            assert (
                qc.post(
                    f"{_BASE}/gamma/generate",
                    json={"duration_s": 0.2, "include_binaural": "yes"},
                    headers={**headers_a, "Idempotency-Key": "p-gamma-bool"},
                ).status_code
                == 422
            )
            assert (
                qc.post(
                    f"{_BASE}/templates/deep_focus/audio",
                    json={"sample_rate": 8000, "extra": 1},
                    headers={**headers_b, "Idempotency-Key": "p-tmpl-extra"},
                ).status_code
                == 422
            )

        with pytest.raises(ValidationError, match="unknown protocol template"):
            TemplateAudioRequest.model_validate({"protocol_id": "retired_template"})

        def _silent_blocks() -> Iterator[np.ndarray]:
            """Yield one silent stereo block for carrier-level header verification."""
            yield np.zeros((2, 4410), dtype=np.float64)

        silent_stream = PcmWavStream.measure(
            sample_rate=44_100,
            frame_count=4410,
            channels=2,
            peak=None,
            blocks=_silent_blocks,
        )
        silent_resp = rendered_wav_response(silent_stream, "gamma", 0.1, carrier_hz=250.0)
        assert silent_resp.headers["X-Fluctara-Carrier-Level-dBFS"] == "silent"

    def test_strict_request_contracts_reject_invalid_inputs(self, app: FastAPI) -> None:
        """Reject unknown patterns/types, negative HRV metrics, coercion, and extra fields."""
        safe_client = _as(raise_server_exceptions=False)
        assert (
            safe_client.post(f"{_BASE}/breath/start", json={"pattern": "nonexistent"}).status_code
            == 422
        )
        assert safe_client.post(f"{_BASE}/breath/start", json={"pattern": 123}).status_code == 422
        assert (
            safe_client.post(
                f"{_BASE}/breath/start", json={"pattern": "box", "user_id": "spoof"}
            ).status_code
            == 422
        )

        client = _as()
        assert (
            client.post(f"{_BASE}/sessions/start", json={"protocol_type": "unknown"}).status_code
            == 422
        )
        assert client.post(f"{_BASE}/sessions/start", json={"protocol_type": ""}).status_code == 422
        assert (
            client.post(
                f"{_BASE}/sessions/start", json={"protocol_type": "gamma", "extra": 1}
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"{_BASE}/sessions/start", json={"protocol_type": "gamma", "config": "bad"}
            ).status_code
            == 422
        )
        nonfinite_cfg = client.post(
            f"{_BASE}/sessions/start",
            content=json.dumps(
                {"protocol_type": "gamma", "config": {"hz": float("nan")}}, allow_nan=True
            ).encode(),
            headers={"content-type": "application/json"},
        )
        assert nonfinite_cfg.status_code == 422

        valid_ans = {"rmssd_ms": 40.0, "sdnn_ms": 50.0, "lf_power": 0.4, "hf_power": 0.3}
        assert (
            client.post(f"{_BASE}/ans/select", json={**valid_ans, "rmssd_ms": -1.0}).status_code
            == 422
        )
        assert (
            client.post(f"{_BASE}/ans/select", json={**valid_ans, "lf_power": -0.1}).status_code
            == 422
        )
        assert (
            client.post(f"{_BASE}/ans/select", json={**valid_ans, "sdnn_ms": True}).status_code
            == 422
        )
        assert (
            client.post(f"{_BASE}/ans/select", json={**valid_ans, "hf_power": "0.3"}).status_code
            == 422
        )
        assert client.post(f"{_BASE}/ans/select", json={**valid_ans, "goal": ""}).status_code == 422
        assert client.post(f"{_BASE}/ans/select", json={**valid_ans, "extra": 1}).status_code == 422

        assert client.post(f"{_BASE}/iaf/estimate", json={"age": "30"}).status_code == 422
        assert client.post(f"{_BASE}/iaf/estimate", json={"age": 30.5}).status_code == 422
        assert (
            client.post(
                f"{_BASE}/iaf/estimate", json={"age": 30, "meditation_experience": "yes"}
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"{_BASE}/iaf/estimate", json={"age": 30, "cognitive_state": ""}
            ).status_code
            == 422
        )
        assert (
            client.post(f"{_BASE}/iaf/estimate", json={"age": 30, "signal": [0.1, 0.2]}).status_code
            == 422
        )

        assert (
            client.post(f"{_BASE}/iaf/from-eeg", json={"signal": [0.1] * 8, "extra": 1}).status_code
            == 422
        )
        assert (
            client.post(
                f"{_BASE}/theta-gamma/pac", json={"signal": [0.1] * 8, "extra": 1}
            ).status_code
            == 422
        )

        assert BreathHRVRequest(ibi_ms=850.0).ibi_ms == 850.0
        with pytest.raises(ValidationError):
            BreathHRVRequest(ibi_ms=0.0)
        with pytest.raises(ValidationError):
            BreathHRVRequest(ibi_ms=-5.0)
        with pytest.raises(ValidationError):
            BreathHRVRequest(ibi_ms=True)
        with pytest.raises(ValidationError):
            BreathHRVRequest(ibi_ms=float("nan"))
        with pytest.raises(ValidationError):
            BreathHRVRequest.model_validate({"ibi_ms": 800.0, "extra": 1})


class TestProtocolSessions:
    """The generic per-caller session lifecycle: POST /sessions/start,
    GET /sessions, POST /sessions/{id}/stop (own → 200, foreign/unknown → 404)."""

    def test_start_lists_and_stops_own_session(self, app: FastAPI) -> None:
        """Start, list, and stop a generic protocol session for its owner."""
        c = _as("session-owner")
        started = c.post(f"{_BASE}/sessions/start", json={"protocol_type": "gamma"})
        assert started.status_code == 200
        body = started.json()
        sid = body["session_id"]
        assert body["protocol_type"] == "gamma"
        assert body["ended_at"] is None

        listed = c.get(f"{_BASE}/sessions").json()["sessions"]
        assert sid in [s["session_id"] for s in listed]

        stopped = c.post(f"{_BASE}/sessions/{sid}/stop")
        assert stopped.status_code == 200
        assert stopped.json()["session_id"] == sid

    def test_stop_unknown_session_is_404(self, app: FastAPI) -> None:
        """Return 404 when stopping a nonexistent protocol session id."""
        r = _as().post(f"{_BASE}/sessions/nonexistent/stop")
        assert r.status_code == 404
        assert r.json()["detail"] == "Session not found"

    def test_stop_foreign_session_is_404(self, app: FastAPI) -> None:
        """Return 404 when a foreign caller attempts to stop another owner's session."""
        owner = _as("alice-protocols")
        sid = owner.post(f"{_BASE}/sessions/start", json={"protocol_type": "gamma"}).json()[
            "session_id"
        ]
        assert _as("mallory-protocols").post(f"{_BASE}/sessions/{sid}/stop").status_code == 404


class TestAuthContract:
    """Authentication requirement on the protocols surface."""

    def test_surface_requires_authentication(self) -> None:
        """Reject unauthenticated requests across protocol routes with 401."""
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
        """Send raw JSON containing NaN/Infinity to ``path`` and return its HTTP status."""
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
        """Reject top-level NaN and Infinity numeric fields with HTTP 422."""
        assert self._post_nonfinite(path, payload) == 422

    def test_non_finite_signal_element_is_422(self) -> None:
        """Reject NaN values embedded inside EEG signal arrays with HTTP 422."""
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
