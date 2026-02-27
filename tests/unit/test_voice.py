# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.voice.engine import VoiceEngine


def test_process_start_session():
    eng = VoiceEngine()
    cmd = eng.process("start a session")
    assert cmd.intent == "start_session"
    assert cmd.confidence == 1.0


def test_process_start_typed_session():
    eng = VoiceEngine()
    cmd = eng.process("start a focus session")
    assert cmd.intent == "start_session"
    assert cmd.params.get("session_type") == "focus"


def test_process_stop_session():
    eng = VoiceEngine()
    cmd = eng.process("stop the session")
    assert cmd.intent == "stop_session"


def test_process_pause():
    eng = VoiceEngine()
    cmd = eng.process("pause")
    assert cmd.intent == "pause"


def test_process_volume_up():
    eng = VoiceEngine()
    cmd = eng.process("turn up the volume")
    assert cmd.intent == "volume_up"


def test_process_set_volume():
    eng = VoiceEngine()
    cmd = eng.process("set volume to 75")
    assert cmd.intent == "set_volume"
    assert cmd.params.get("level") == "75"


def test_process_set_frequency():
    eng = VoiceEngine()
    cmd = eng.process("set frequency to 10.5 hz")
    assert cmd.intent == "set_frequency"
    assert cmd.params.get("frequency_hz") == "10.5"


def test_process_set_duration():
    eng = VoiceEngine()
    cmd = eng.process("set duration to 30 minutes")
    assert cmd.intent == "set_duration"
    assert cmd.params.get("duration_minutes") == "30"


def test_process_show_dashboard():
    eng = VoiceEngine()
    cmd = eng.process("show the dashboard")
    assert cmd.intent == "show_dashboard"


def test_process_status():
    eng = VoiceEngine()
    cmd = eng.process("what's the status")
    assert cmd.intent == "status"


def test_process_unknown():
    eng = VoiceEngine()
    cmd = eng.process("quantum flux capacitor")
    assert cmd.intent == "unknown"
    assert cmd.confidence == 0.0


def test_wake_word_detection():
    eng = VoiceEngine()
    assert eng.detect_wake_word("fluctara start session") is True
    assert eng.detect_wake_word("hey fluctara pause") is True
    assert eng.detect_wake_word("start session") is False


def test_wake_word_stripping():
    eng = VoiceEngine()
    cmd = eng.process("fluctara, start a session")
    assert cmd.intent == "start_session"


def test_get_history():
    eng = VoiceEngine()
    eng.process("start a session")
    eng.process("pause")
    history = eng.get_history()
    assert len(history) == 2


def test_clear_history():
    eng = VoiceEngine()
    eng.process("play")
    eng.process("stop")
    n = eng.clear_history()
    assert n == 2
    assert len(eng.get_history()) == 0


def test_list_intents():
    eng = VoiceEngine()
    intents = eng.list_intents()
    intent_names = [i["intent"] for i in intents]
    assert "start_session" in intent_names
    assert "set_frequency" in intent_names


def test_list_categories():
    eng = VoiceEngine()
    cats = eng.list_categories()
    assert "session" in cats
    assert "playback" in cats


def test_suggest():
    eng = VoiceEngine()
    suggestions = eng.suggest()
    assert len(suggestions) >= 8
