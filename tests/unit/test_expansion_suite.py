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
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fluctara.expansion.suite import ExpansionSession, ExpansionSuite
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


class TestExpansionSuite:
    """Exercise catalogue lookups, frequency interpolation and session operations."""

    def setup_method(self) -> Any:
        """Give each test an independent in-memory store."""
        self.engine = ExpansionSuite()

    def test_get_protocols(self) -> None:
        """Check that every catalogue entry includes an ID."""
        protos = self.engine.get_protocols()
        assert len(protos) == 6
        assert all("id" in p for p in protos)

    def test_get_protocol(self) -> None:
        """Look up a single catalogue entry by its public identifier."""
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
        """Return no descriptor for an unknown protocol."""
        assert self.engine.get_protocol("nonexistent") is None

    def test_generate_audio_params(self) -> None:
        """Preserve the requested protocol and intensity in the parameter set."""
        result = self.engine.generate_audio_params("pain_gate", intensity=0.5)
        assert result["protocol"] == "pain_gate"
        assert result["intensity"] == 0.5

    def test_generate_audio_params_high_intensity(self) -> None:
        """Select the upper band edge at full intensity."""
        result = self.engine.generate_audio_params("pain_gate", intensity=1.0)
        assert result["target_frequency_hz"] == 10.0

    def test_generate_audio_params_low_intensity(self) -> None:
        """Select the lower band edge at zero intensity."""
        result = self.engine.generate_audio_params("pain_gate", intensity=0.0)
        assert result["target_frequency_hz"] == 4.0

    def test_generate_audio_params_midpoint(self) -> None:
        # pain_gate band is (4.0, 10.0); intensity 0.5 interpolates to 7.0.
        """Check the midpoint of the band and the fixed carrier frequency."""
        result = self.engine.generate_audio_params("pain_gate", intensity=0.5)
        assert result["target_frequency_hz"] == 7.0
        assert result["carrier_frequency_hz"] == 200.0

    def test_generate_audio_params_unknown(self) -> None:
        """Return an explicit error for a missing protocol."""
        result = self.engine.generate_audio_params("nonexistent")
        assert result == {"error": "unknown protocol"}

    def test_start_session(self) -> None:
        """Start with the requested protocol and no end time."""
        s = self.engine.start_session("pain_gate")
        assert isinstance(s, ExpansionSession)
        assert s.protocol == "pain_gate"
        assert s.ended_at is None

    def test_start_session_with_config(self) -> None:
        """Retain the configuration supplied at session creation."""
        s = self.engine.start_session("ptsd_bilateral", config={"intensity": 0.3})
        assert s.config == {"intensity": 0.3}

    def test_record_pain_score(self) -> None:
        """Include the new pain score in the returned history."""
        s = self.engine.start_session("pain_gate")
        result = self.engine.record_pain_score(s.session_id, 5.0)
        assert result is not None
        assert 5.0 in result["pain_scores"]

    def test_record_pain_score_clamps(self) -> None:
        """Clamp pain scores above and below the allowed range."""
        s = self.engine.start_session("pain_gate")
        high = self.engine.record_pain_score(s.session_id, 15.0)
        assert high is not None
        assert high["pain_scores"][-1] == 10.0
        low = self.engine.record_pain_score(s.session_id, -5.0)
        assert low is not None
        assert low["pain_scores"][-1] == 0.0

    def test_record_pain_score_nonexistent(self) -> None:
        """Return no pain history for a missing session."""
        assert self.engine.record_pain_score("no-id", 5.0) is None

    def test_record_anxiety_score(self) -> None:
        """Include the new anxiety score in the returned history."""
        s = self.engine.start_session("ptsd_bilateral")
        result = self.engine.record_anxiety_score(s.session_id, 7.0)
        assert result is not None
        assert 7.0 in result["anxiety_scores"]

    def test_record_anxiety_score_clamps(self) -> None:
        """Clamp anxiety scores above and below the allowed range."""
        s = self.engine.start_session("ptsd_bilateral")
        high = self.engine.record_anxiety_score(s.session_id, 12.0)
        assert high is not None
        assert high["anxiety_scores"][-1] == 10.0
        low = self.engine.record_anxiety_score(s.session_id, -3.0)
        assert low is not None
        assert low["anxiety_scores"][-1] == 0.0

    def test_record_anxiety_score_nonexistent(self) -> None:
        """Return no anxiety history for a missing session."""
        assert self.engine.record_anxiety_score("no-id", 5.0) is None

    def test_stop_session(self) -> None:
        """Record the end time and supplied notes together."""
        s = self.engine.start_session("pain_gate")
        stopped = self.engine.stop_session(s.session_id, notes="Good session")
        assert stopped is not None
        assert stopped.ended_at is not None
        assert stopped.outcome_notes == "Good session"

    def test_stop_session_no_notes(self) -> None:
        """Use empty notes when the caller omits them."""
        s = self.engine.start_session("pain_gate")
        stopped = self.engine.stop_session(s.session_id)
        assert must(stopped).outcome_notes == ""

    def test_stop_session_nonexistent(self) -> None:
        """Return no stopped record for a missing session."""
        assert self.engine.stop_session("no-id") is None

    def test_get_session(self) -> None:
        """Read a session by its generated ID."""
        s = self.engine.start_session("pain_gate")
        fetched = self.engine.get_session(s.session_id)
        assert fetched is not None
        assert fetched["session_id"] == s.session_id

    def test_get_session_nonexistent(self) -> None:
        """Return no record for an unknown ID."""
        assert self.engine.get_session("no-id") is None

    def test_list_sessions(self) -> None:
        """List sessions created with different protocols."""
        self.engine.start_session("pain_gate")
        self.engine.start_session("ptsd_bilateral")
        sessions = self.engine.list_sessions()
        assert len(sessions) == 2

    def test_list_sessions_limit(self) -> None:
        """Respect the requested maximum number of sessions."""
        for _ in range(5):
            self.engine.start_session("pain_gate")
        assert len(self.engine.list_sessions(limit=3)) == 3


class TestExpansionOwnerConfinement:
    """A session is private to the authenticated user who started it."""

    def setup_method(self) -> Any:
        """Start each owner check with a separate store."""
        self.engine = ExpansionSuite()

    def test_start_session_binds_owner(self) -> None:
        """Bind the session to its creator."""
        s = self.engine.start_session("pain_gate", user_id="alice")
        assert s.user_id == "alice"

    def test_record_pain_confined_to_owner(self) -> None:
        """Reject a different user's pain score without changing the record."""
        s = self.engine.start_session("pain_gate", user_id="alice")
        # A foreign owner is refused, identically to a missing session.
        assert self.engine.record_pain_score(s.session_id, 5.0, user_id="bob") is None
        assert self.engine.record_pain_score("no-id", 5.0, user_id="alice") is None
        # The rejected write left no score behind.
        assert must(self.engine.get_session(s.session_id, user_id="alice"))["pain_scores"] == []
        # The owner records their own.
        assert self.engine.record_pain_score(s.session_id, 5.0, user_id="alice") is not None

    def test_record_anxiety_confined_to_owner(self) -> None:
        """Restrict anxiety score updates to the session owner."""
        s = self.engine.start_session("ptsd_bilateral", user_id="alice")
        assert self.engine.record_anxiety_score(s.session_id, 7.0, user_id="bob") is None
        assert self.engine.record_anxiety_score(s.session_id, 7.0, user_id="alice") is not None

    def test_stop_confined_to_owner(self) -> None:
        """Leave the end time untouched when a different user attempts to stop."""
        s = self.engine.start_session("pain_gate", user_id="alice")
        assert self.engine.stop_session(s.session_id, user_id="bob") is None
        assert must(self.engine.get_session(s.session_id, user_id="alice"))["ended_at"] is None
        assert self.engine.stop_session(s.session_id, user_id="alice") is not None

    def test_get_confined_to_owner(self) -> None:
        """Return a record only when the supplied user owns it."""
        s = self.engine.start_session("pain_gate", user_id="alice")
        assert self.engine.get_session(s.session_id, user_id="bob") is None
        assert (
            must(self.engine.get_session(s.session_id, user_id="alice"))["session_id"]
            == s.session_id
        )

    def test_list_scoped_to_owner(self) -> None:
        """Compare an unscoped listing with the owner's filtered listing."""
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
        """Keep both score histories and configuration when saving final notes."""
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
        """Measure the combined cost of 5,000 session starts and parameter calculations."""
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


def test_concurrent_scores_preserve_both_histories() -> None:
    """Interleaved writes must keep every score in the correct series exactly once."""
    engine = ExpansionSuite()
    session = engine.start_session("pain_gate", user_id="owner")
    key = session.session_id
    pain = [i / 10 for i in range(40)]
    anxiety = [10 - score for score in pain]
    with ThreadPoolExecutor(max_workers=4) as pool:
        writes = [
            pool.submit(record, key, score, "owner")
            for first, second in zip(pain, anxiety, strict=True)
            for record, score in (
                (engine.record_pain_score, first),
                (engine.record_anxiety_score, second),
            )
        ]
        snapshots = [must(write.result()) for write in writes]
    for field in ("pain_scores", "anxiety_scores"):
        lengths = sorted(len(snapshot[field]) for snapshot in snapshots if field in snapshot)
        assert lengths == list(range(1, 41))

    stopped = must(engine.stop_session(key, user_id="owner"))
    assert sorted(stopped.pain_scores) == pain
    assert sorted(stopped.anxiety_scores, reverse=True) == anxiety


def test_session_configuration_is_copied_at_creation() -> None:
    """Editing a reused configuration must not rewrite a previous session."""
    engine = ExpansionSuite()
    config = {"params": {"intensity": 0.25}}
    first = engine.start_session("pain_gate", config, user_id="owner")
    config["params"]["intensity"] = 0.75
    assert first.config == {"params": {"intensity": 0.25}}
    second = engine.start_session("pain_gate", config, user_id="owner")
    saved = must(engine.get_session(first.session_id, user_id="owner"))
    assert saved["config"] == {"params": {"intensity": 0.25}}
    assert must(engine.get_session(second.session_id, user_id="owner"))["config"] == config


def test_catalogue_references_are_independent() -> None:
    """Edits to either lookup must not change the shared catalogue for another caller."""
    suite = ExpansionSuite()
    entry = must(suite.get_protocol("pain_gate"))
    original = list(entry["references"])
    entry["references"].append("local edit")
    listed = next(p for p in suite.get_protocols() if p["id"] == "pain_gate")
    assert listed["references"] == original
    listed["references"].clear()
    assert must(ExpansionSuite().get_protocol("pain_gate"))["references"] == original


def test_session_results_cannot_rewrite_saved_state() -> None:
    """Nested configuration and score lists belong to each returned snapshot."""
    suite = ExpansionSuite()
    started = suite.start_session("pain_gate", {"nested": [1]}, user_id="owner")
    key = started.session_id
    started.config["nested"].append(2)
    pain = must(suite.record_pain_score(key, 3, "owner"))
    anxiety = must(suite.record_anxiety_score(key, 5, "owner"))
    pain["pain_scores"].append(42)
    anxiety["anxiety_scores"].clear()
    fetched = must(suite.get_session(key, "owner"))
    fetched["pain_scores"].append(90)
    fetched["config"]["nested"].append(3)
    listed = suite.list_sessions(user_id="owner")[0]
    listed["anxiety_scores"].append(80)
    listed["config"]["nested"].clear()
    stopped = must(suite.stop_session(key, "done", "owner"))
    assert stopped.pain_scores == [3]
    assert stopped.anxiety_scores == [5]
    assert stopped.config == {"nested": [1]}
    stopped.pain_scores.clear()
    stopped.anxiety_scores.clear()
    stopped.config["nested"].clear()
    saved = must(suite.get_session(key, "owner"))
    assert saved["pain_scores"] == [3]
    assert saved["anxiety_scores"] == [5]
    assert saved["config"] == {"nested": [1]}
