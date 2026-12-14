# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sleep
"""Unit tests for the in-memory SleepSuite reported-record facade."""

from __future__ import annotations

from fluctara.sleep.suite import SleepSuite
from tests.unit._optional import must


def test_start_sleep_session() -> None:
    """Starting a sleep session creates a document with the target stage and awake default."""
    eng = SleepSuite()
    s = eng.start_sleep_session("n3")
    assert s.session_id
    assert s.target_stage == "n3"
    assert s.current_stage == "awake"


def test_update_stage() -> None:
    """Updating a stage records the editorial frequency and returns None for unknown IDs."""
    eng = SleepSuite()
    s = eng.start_sleep_session()
    result = eng.update_stage(s.session_id, "n2", duration_min=10.0)
    assert result is not None
    assert result["stage"] == "n2"
    assert "recommended_frequency" in result
    assert eng.update_stage("nonexistent", "n1") is None


def test_update_stage_deep_accumulates() -> None:
    """Reported N3 and REM durations accumulate into their respective minute totals."""
    eng = SleepSuite()
    s = eng.start_sleep_session()
    eng.update_stage(s.session_id, "n3", duration_min=15.0)
    eng.update_stage(s.session_id, "n3", duration_min=20.0)
    result = eng.update_stage(s.session_id, "rem", duration_min=10.0)
    assert must(result)["total_deep_min"] == 35.0
    assert must(result)["total_rem_min"] == 10.0


def test_stop_sleep_session() -> None:
    """Stopping a session freezes completion time with unknown score and user provenance."""
    eng = SleepSuite()
    s = eng.start_sleep_session()
    eng.update_stage(s.session_id, "n3", duration_min=30.0)
    eng.update_stage(s.session_id, "rem", duration_min=20.0)
    stopped = eng.stop_sleep_session(s.session_id)
    assert stopped is not None
    assert stopped.ended_at is not None
    assert stopped.sleep_score is None
    assert stopped.measurement_source == "user_report"
    assert eng.stop_sleep_session("nonexistent") is None


def test_get_sleep_session() -> None:
    """Direct lookup returns the stored session snapshot and None when absent."""
    eng = SleepSuite()
    s = eng.start_sleep_session()
    result = eng.get_sleep_session(s.session_id)
    assert result is not None
    assert result["session_id"] == s.session_id
    assert eng.get_sleep_session("nonexistent") is None


def test_list_sleep_sessions() -> None:
    """Listing sleep sessions returns all started sessions for the suite."""
    eng = SleepSuite()
    eng.start_sleep_session()
    eng.start_sleep_session()
    sessions = eng.list_sleep_sessions()
    assert len(sessions) == 2


def test_set_circadian_profile() -> None:
    """Saving a circadian profile stores clocks while leaving hormone and light fields None."""
    eng = SleepSuite()
    p = eng.set_circadian_profile("u1", "early", "06:00", "22:00")
    assert p.user_id == "u1"
    assert p.chronotype == "early"
    assert p.wake_time == "06:00"
    assert p.melatonin_onset_est is None
    assert p.light_exposure_min is None


def test_get_circadian_profile() -> None:
    """Reading a circadian profile returns the saved record and None for unknown users."""
    eng = SleepSuite()
    eng.set_circadian_profile("u1")
    result = eng.get_circadian_profile("u1")
    assert result is not None
    assert eng.get_circadian_profile("u2") is None


def test_circadian_recommendation_morning() -> None:
    """Morning civil hours map to the morning phase and editorial 18 Hz tone."""
    eng = SleepSuite()
    eng.set_circadian_profile("u1", wake_time="07:00", sleep_time="23:00")
    rec = eng.get_circadian_recommendation("u1", 8)
    assert rec["phase"] == "morning"
    assert rec["frequency"] == 18.0


def test_circadian_recommendation_night() -> None:
    """Bedtime civil hours map to the night phase and editorial 2 Hz tone."""
    eng = SleepSuite()
    eng.set_circadian_profile("u1", wake_time="07:00", sleep_time="23:00")
    rec = eng.get_circadian_recommendation("u1", 23)
    assert rec["phase"] == "night"
    assert rec["frequency"] == 2.0


def test_start_dream_session() -> None:
    """Starting a dream session stores the requested protocol and editorial target frequency."""
    eng = SleepSuite()
    d = eng.start_dream_session("lucid_induction")
    assert d.session_id
    assert d.protocol == "lucid_induction"
    assert d.target_frequency == 6.3


def test_send_lucidity_cue() -> None:
    """Lucidity cue requests increment intent counters while reporting zero emitted output."""
    eng = SleepSuite()
    d = eng.start_dream_session()
    result = eng.send_lucidity_cue(d.session_id)
    assert result is not None
    assert result["cues_sent"] == 0
    assert result["cue_requests"] == 1
    assert result["output_emitted"] is False
    eng.send_lucidity_cue(d.session_id)
    result2 = eng.send_lucidity_cue(d.session_id)
    assert must(result2)["cues_sent"] == 0
    assert must(result2)["cue_requests"] == 3
    assert eng.send_lucidity_cue("nonexistent") is None


def test_stop_dream_session() -> None:
    """Stopping a dream session stores the caller report and returns None for unknown IDs."""
    eng = SleepSuite()
    d = eng.start_dream_session("dream_recall")
    stopped = eng.stop_dream_session(d.session_id, "I flew over mountains")
    assert stopped is not None
    assert stopped.dream_report == "I flew over mountains"
    assert stopped.ended_at is not None
    assert eng.stop_dream_session("nonexistent") is None


def test_list_dream_sessions() -> None:
    """Listing dream sessions returns every started dream journal record."""
    eng = SleepSuite()
    eng.start_dream_session("lucid_induction")
    eng.start_dream_session("nightmare_relief")
    sessions = eng.list_dream_sessions()
    assert len(sessions) == 2
