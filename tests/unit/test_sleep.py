# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.sleep.engine import SleepEngine


def test_start_sleep_session():
    eng = SleepEngine()
    s = eng.start_sleep_session("n3")
    assert s.session_id
    assert s.target_stage == "n3"
    assert s.current_stage == "awake"


def test_update_stage():
    eng = SleepEngine()
    s = eng.start_sleep_session()
    result = eng.update_stage(s.session_id, "n2", duration_min=10.0)
    assert result is not None
    assert result["stage"] == "n2"
    assert "recommended_frequency" in result
    assert eng.update_stage("nonexistent", "n1") is None


def test_update_stage_deep_accumulates():
    eng = SleepEngine()
    s = eng.start_sleep_session()
    eng.update_stage(s.session_id, "n3", duration_min=15.0)
    eng.update_stage(s.session_id, "n3", duration_min=20.0)
    result = eng.update_stage(s.session_id, "rem", duration_min=10.0)
    assert result["total_deep_min"] == 35.0
    assert result["total_rem_min"] == 10.0


def test_stop_sleep_session():
    eng = SleepEngine()
    s = eng.start_sleep_session()
    eng.update_stage(s.session_id, "n3", duration_min=30.0)
    eng.update_stage(s.session_id, "rem", duration_min=20.0)
    stopped = eng.stop_sleep_session(s.session_id)
    assert stopped is not None
    assert stopped.ended_at is not None
    assert stopped.sleep_score > 0
    assert eng.stop_sleep_session("nonexistent") is None


def test_get_sleep_session():
    eng = SleepEngine()
    s = eng.start_sleep_session()
    result = eng.get_sleep_session(s.session_id)
    assert result is not None
    assert result["session_id"] == s.session_id
    assert eng.get_sleep_session("nonexistent") is None


def test_list_sleep_sessions():
    eng = SleepEngine()
    eng.start_sleep_session()
    eng.start_sleep_session()
    sessions = eng.list_sleep_sessions()
    assert len(sessions) == 2


def test_set_circadian_profile():
    eng = SleepEngine()
    p = eng.set_circadian_profile("u1", "early", "06:00", "22:00")
    assert p.user_id == "u1"
    assert p.chronotype == "early"
    assert p.wake_time == "06:00"
    assert p.melatonin_onset_est == "20:30"


def test_get_circadian_profile():
    eng = SleepEngine()
    eng.set_circadian_profile("u1")
    result = eng.get_circadian_profile("u1")
    assert result is not None
    assert eng.get_circadian_profile("u2") is None


def test_circadian_recommendation_morning():
    eng = SleepEngine()
    eng.set_circadian_profile("u1", wake_time="07:00", sleep_time="23:00")
    rec = eng.get_circadian_recommendation("u1", 8)
    assert rec["phase"] == "morning"
    assert rec["frequency"] == 18.0


def test_circadian_recommendation_night():
    eng = SleepEngine()
    eng.set_circadian_profile("u1", wake_time="07:00", sleep_time="23:00")
    rec = eng.get_circadian_recommendation("u1", 23)
    assert rec["phase"] == "night"
    assert rec["frequency"] == 2.0


def test_start_dream_session():
    eng = SleepEngine()
    d = eng.start_dream_session("lucid_induction")
    assert d.session_id
    assert d.protocol == "lucid_induction"
    assert d.target_frequency == 6.3


def test_send_lucidity_cue():
    eng = SleepEngine()
    d = eng.start_dream_session()
    result = eng.send_lucidity_cue(d.session_id)
    assert result is not None
    assert result["cues_sent"] == 1
    eng.send_lucidity_cue(d.session_id)
    result2 = eng.send_lucidity_cue(d.session_id)
    assert result2["cues_sent"] == 3
    assert eng.send_lucidity_cue("nonexistent") is None


def test_stop_dream_session():
    eng = SleepEngine()
    d = eng.start_dream_session("dream_recall")
    stopped = eng.stop_dream_session(d.session_id, "I flew over mountains")
    assert stopped is not None
    assert stopped.dream_report == "I flew over mountains"
    assert stopped.ended_at is not None
    assert eng.stop_dream_session("nonexistent") is None


def test_list_dream_sessions():
    eng = SleepEngine()
    eng.start_dream_session("lucid_induction")
    eng.start_dream_session("nightmare_relief")
    sessions = eng.list_dream_sessions()
    assert len(sessions) == 2
