# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Expansion Suite
"""Tests for the clinical expansion suite.

Covers the six clinical protocols (pain gate, psychedelic support, addiction
recovery, PTSD bilateral, autism sensory, Parkinson gait), the intensity →
target-frequency interpolation across the protocol band, pain and anxiety
score recording with 0–10 clamping, the session lifecycle from start through
scoring to stop, and a start-plus-params timing budget.

The engine maps protocol metadata and clamps scores; it has no sample-rate
compute kernel, so it carries no Rust path.
"""

from __future__ import annotations

import time
from typing import Any

from fluctara.expansion.suite import ExpansionSession, ExpansionSuite
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


class TestExpansionSuite:
    def setup_method(self) -> Any:
        self.engine = ExpansionSuite()

    def test_get_protocols(self) -> None:
        protos = self.engine.get_protocols()
        assert len(protos) == 6
        assert all("id" in p for p in protos)

    def test_get_protocol(self) -> None:
        p = self.engine.get_protocol("pain_gate")
        assert p is not None
        assert p["id"] == "pain_gate"

    def test_get_protocol_all(self) -> None:
        """Each advertised protocol lookup returns that exact protocol's descriptor."""
        for pid in [
            "pain_gate",
            "psychedelic_support",
            "addiction_recovery",
            "ptsd_bilateral",
            "autism_sensory",
            "parkinson_gait",
        ]:
            p = self.engine.get_protocol(pid)
            assert p is not None
            assert p["id"] == pid

    def test_get_protocol_nonexistent(self) -> None:
        assert self.engine.get_protocol("nonexistent") is None

    def test_generate_audio_params(self) -> None:
        result = self.engine.generate_audio_params("pain_gate", intensity=0.5)
        assert result["protocol"] == "pain_gate"
        assert result["intensity"] == 0.5

    def test_generate_audio_params_high_intensity(self) -> None:
        result = self.engine.generate_audio_params("pain_gate", intensity=1.0)
        assert result["target_frequency_hz"] == 10.0

    def test_generate_audio_params_low_intensity(self) -> None:
        result = self.engine.generate_audio_params("pain_gate", intensity=0.0)
        assert result["target_frequency_hz"] == 4.0

    def test_generate_audio_params_midpoint(self) -> None:
        # pain_gate band is (4.0, 10.0); intensity 0.5 interpolates to 7.0.
        result = self.engine.generate_audio_params("pain_gate", intensity=0.5)
        assert result["target_frequency_hz"] == 7.0
        assert result["carrier_frequency_hz"] == 200.0

    def test_generate_audio_params_unknown(self) -> None:
        result = self.engine.generate_audio_params("nonexistent")
        assert result == {"error": "unknown protocol"}

    def test_start_session(self) -> None:
        s = self.engine.start_session("pain_gate")
        assert isinstance(s, ExpansionSession)
        assert s.protocol == "pain_gate"
        assert s.ended_at is None

    def test_start_session_with_config(self) -> None:
        s = self.engine.start_session("ptsd_bilateral", config={"intensity": 0.3})
        assert s.config == {"intensity": 0.3}

    def test_record_pain_score(self) -> None:
        s = self.engine.start_session("pain_gate")
        result = self.engine.record_pain_score(s.session_id, 5.0)
        assert result is not None
        assert 5.0 in result["pain_scores"]

    def test_record_pain_score_clamps(self) -> None:
        s = self.engine.start_session("pain_gate")
        high = self.engine.record_pain_score(s.session_id, 15.0)
        assert high is not None
        assert high["pain_scores"][-1] == 10.0
        low = self.engine.record_pain_score(s.session_id, -5.0)
        assert low is not None
        assert low["pain_scores"][-1] == 0.0

    def test_record_pain_score_nonexistent(self) -> None:
        assert self.engine.record_pain_score("no-id", 5.0) is None

    def test_record_anxiety_score(self) -> None:
        s = self.engine.start_session("ptsd_bilateral")
        result = self.engine.record_anxiety_score(s.session_id, 7.0)
        assert result is not None
        assert 7.0 in result["anxiety_scores"]

    def test_record_anxiety_score_clamps(self) -> None:
        s = self.engine.start_session("ptsd_bilateral")
        high = self.engine.record_anxiety_score(s.session_id, 12.0)
        assert high is not None
        assert high["anxiety_scores"][-1] == 10.0
        low = self.engine.record_anxiety_score(s.session_id, -3.0)
        assert low is not None
        assert low["anxiety_scores"][-1] == 0.0

    def test_record_anxiety_score_nonexistent(self) -> None:
        assert self.engine.record_anxiety_score("no-id", 5.0) is None

    def test_stop_session(self) -> None:
        s = self.engine.start_session("pain_gate")
        stopped = self.engine.stop_session(s.session_id, notes="Good session")
        assert stopped is not None
        assert stopped.ended_at is not None
        assert stopped.outcome_notes == "Good session"

    def test_stop_session_no_notes(self) -> None:
        s = self.engine.start_session("pain_gate")
        stopped = self.engine.stop_session(s.session_id)
        assert must(stopped).outcome_notes == ""

    def test_stop_session_nonexistent(self) -> None:
        assert self.engine.stop_session("no-id") is None

    def test_get_session(self) -> None:
        s = self.engine.start_session("pain_gate")
        fetched = self.engine.get_session(s.session_id)
        assert fetched is not None
        assert fetched["session_id"] == s.session_id

    def test_get_session_nonexistent(self) -> None:
        assert self.engine.get_session("no-id") is None

    def test_list_sessions(self) -> None:
        self.engine.start_session("pain_gate")
        self.engine.start_session("ptsd_bilateral")
        sessions = self.engine.list_sessions()
        assert len(sessions) == 2

    def test_list_sessions_limit(self) -> None:
        for _ in range(5):
            self.engine.start_session("pain_gate")
        assert len(self.engine.list_sessions(limit=3)) == 3


class TestExpansionOwnerConfinement:
    """A session is private to the authenticated user who started it."""

    def setup_method(self) -> Any:
        self.engine = ExpansionSuite()

    def test_start_session_binds_owner(self) -> None:
        s = self.engine.start_session("pain_gate", user_id="alice")
        assert s.user_id == "alice"

    def test_record_pain_confined_to_owner(self) -> None:
        s = self.engine.start_session("pain_gate", user_id="alice")
        # A foreign owner is refused, identically to a missing session.
        assert self.engine.record_pain_score(s.session_id, 5.0, user_id="bob") is None
        assert self.engine.record_pain_score("no-id", 5.0, user_id="alice") is None
        # The rejected write left no score behind.
        assert must(self.engine.get_session(s.session_id, user_id="alice"))["pain_scores"] == []
        # The owner records their own.
        assert self.engine.record_pain_score(s.session_id, 5.0, user_id="alice") is not None

    def test_record_anxiety_confined_to_owner(self) -> None:
        s = self.engine.start_session("ptsd_bilateral", user_id="alice")
        assert self.engine.record_anxiety_score(s.session_id, 7.0, user_id="bob") is None
        assert self.engine.record_anxiety_score(s.session_id, 7.0, user_id="alice") is not None

    def test_stop_confined_to_owner(self) -> None:
        s = self.engine.start_session("pain_gate", user_id="alice")
        assert self.engine.stop_session(s.session_id, user_id="bob") is None
        assert must(self.engine.get_session(s.session_id, user_id="alice"))["ended_at"] is None
        assert self.engine.stop_session(s.session_id, user_id="alice") is not None

    def test_get_confined_to_owner(self) -> None:
        s = self.engine.start_session("pain_gate", user_id="alice")
        assert self.engine.get_session(s.session_id, user_id="bob") is None
        assert (
            must(self.engine.get_session(s.session_id, user_id="alice"))["session_id"]
            == s.session_id
        )

    def test_list_scoped_to_owner(self) -> None:
        self.engine.start_session("pain_gate", user_id="alice")
        self.engine.start_session("ptsd_bilateral", user_id="bob")
        # Unscoped (in-process caller) sees everything.
        assert len(self.engine.list_sessions()) == 2
        # Scoped to a user returns only that user's sessions.
        alice_sessions = self.engine.list_sessions(user_id="alice")
        assert len(alice_sessions) == 1
        assert alice_sessions[0]["user_id"] == "alice"


class TestExpansionLifecycle:
    """Start a protocol, log scores during it, stop with notes, and read it back."""

    def test_session_lifecycle_preserves_scores_and_notes(self) -> None:
        engine = ExpansionSuite()
        s = engine.start_session("pain_gate", config={"intensity": 0.4})
        engine.record_pain_score(s.session_id, 8.0)
        engine.record_pain_score(s.session_id, 5.0)
        engine.record_anxiety_score(s.session_id, 6.0)

        stopped = engine.stop_session(s.session_id, notes="improved")
        assert stopped is not None
        assert stopped.ended_at is not None

        fetched = engine.get_session(s.session_id)
        assert must(fetched)["pain_scores"] == [8.0, 5.0]
        assert must(fetched)["anxiety_scores"] == [6.0]
        assert must(fetched)["outcome_notes"] == "improved"
        assert must(fetched)["config"] == {"intensity": 0.4}


class TestExpansionPerformance:
    """Session start and parameter generation sit on the request path."""

    def test_start_and_params_budget(self) -> None:
        engine = ExpansionSuite()
        start = time.perf_counter()
        for _ in range(5_000):
            engine.start_session("pain_gate")
            engine.generate_audio_params("pain_gate", intensity=0.5)
        elapsed = time.perf_counter() - start
        # Coarse regression guard, not a precise benchmark: CI runs this under
        # coverage instrumentation (~10x line-tracing overhead), so the ceiling
        # must clear that, not the ~0.5 s un-instrumented local time. A genuine
        # algorithmic regression on 5k start+params cycles blows past 12 s even
        # under coverage.
        assert elapsed < perf_budget(12.0), f"start+params too slow: {elapsed:.3f}s for 5k cycles"
