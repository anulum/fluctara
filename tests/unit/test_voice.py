# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Voice

from __future__ import annotations

import pytest

from fluctara.voice import commands as commands_module
from fluctara.voice.commands import MAX_HISTORY_COMMANDS, CommandPattern, VoiceCommandParser
from tests.unit._module_copy import fresh_copy

#: The implementations this process can run: the Python matcher always, and the
#: compiled one when the engine is installed, as on CI's coverage shards.
IMPLEMENTATIONS = ["python", *(["native"] if commands_module._HAS_RUST else [])]

#: Phrases covering every pattern family, a parameterised one per kind, and a refusal.
PHRASES = [
    "start a session",
    "start a focus session",
    "stop the session",
    "pause",
    "volume up",
    "set volume to 40",
    "set frequency to 10 hz",
    "set duration to 20 minutes",
    "show dashboard",
    "status",
    "make me a sandwich",
    "",
]


@pytest.fixture(autouse=True, params=IMPLEMENTATIONS)
def implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run every test against each implementation of the command matcher."""
    if request.param == "python":
        monkeypatch.setattr(commands_module, "_HAS_RUST", False)
    return str(request.param)


OWNER = "voice-owner"


def test_process_start_session() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("start a session", OWNER)
    assert cmd.intent == "start_session"
    assert cmd.confidence == 1.0


def test_process_start_typed_session() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("start a focus session", OWNER)
    assert cmd.intent == "start_session"
    assert cmd.params.get("session_type") == "focus"


def test_process_stop_session() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("stop the session", OWNER)
    assert cmd.intent == "stop_session"


def test_process_pause() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("pause", OWNER)
    assert cmd.intent == "pause"


def test_process_volume_up() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("turn up the volume", OWNER)
    assert cmd.intent == "volume_up"


def test_process_set_volume() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("set volume to 75", OWNER)
    assert cmd.intent == "set_volume"
    assert cmd.params.get("level") == "75"


def test_process_set_frequency() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("set frequency to 10.5 hz", OWNER)
    assert cmd.intent == "set_frequency"
    assert cmd.params.get("frequency_hz") == "10.5"


def test_process_set_duration() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("set duration to 30 minutes", OWNER)
    assert cmd.intent == "set_duration"
    assert cmd.params.get("duration_minutes") == "30"


def test_process_show_dashboard() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("show the dashboard", OWNER)
    assert cmd.intent == "show_dashboard"


def test_process_status() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("what's the status", OWNER)
    assert cmd.intent == "status"


def test_process_unknown() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("quantum flux capacitor", OWNER)
    assert cmd.intent == "unknown"
    assert cmd.confidence == 0.0


def test_wake_word_detection() -> None:
    eng = VoiceCommandParser()
    assert eng.detect_wake_word("fluctara start session") is True
    assert eng.detect_wake_word("hey fluctara pause") is True
    assert eng.detect_wake_word("start session") is False


def test_wake_word_stripping() -> None:
    eng = VoiceCommandParser()
    cmd = eng.process("fluctara, start a session", OWNER)
    assert cmd.intent == "start_session"


def test_get_history() -> None:
    """An account reads back the commands it spoke, newest last."""
    eng = VoiceCommandParser()
    eng.process("start a session", OWNER)
    eng.process("pause", OWNER)
    history = eng.get_history(OWNER)
    assert [h["raw_text"] for h in history] == ["start a session", "pause"]


def test_history_is_per_account() -> None:
    """One account never reads or clears another account's commands."""
    eng = VoiceCommandParser()
    eng.process("start a sleep session", OWNER)
    assert eng.get_history("other") == []
    assert eng.clear_history("other") == 0
    assert len(eng.get_history(OWNER)) == 1


def test_history_keeps_the_newest_commands_within_the_bound() -> None:
    """Beyond the bound the oldest commands are dropped."""
    eng = VoiceCommandParser()
    for index in range(MAX_HISTORY_COMMANDS + 3):
        eng.process(f"set volume to {index}", OWNER)
    history = eng.get_history(OWNER, limit=MAX_HISTORY_COMMANDS)
    assert len(history) == MAX_HISTORY_COMMANDS
    assert history[0]["params"] == {"level": "3"}


def test_clear_history() -> None:
    """Clearing returns how many of the caller's own commands went."""
    eng = VoiceCommandParser()
    eng.process("play", OWNER)
    eng.process("stop", OWNER)
    n = eng.clear_history(OWNER)
    assert n == 2
    assert len(eng.get_history(OWNER)) == 0


def test_list_intents(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = VoiceCommandParser()
    intents = eng.list_intents()
    intent_names = [i["intent"] for i in intents]
    assert "start_session" in intent_names
    assert "set_frequency" in intent_names

    # Optional capture group + trailing param name verify Rust/Python parity on live patterns.
    optional_pat = CommandPattern(
        "calibrate_mode",
        "settings",
        r"calibrate(?:\s+(\w+))?\s+sensor",
        "Calibrating {0}.",
        ["mode", "extra"],
    )
    monkeypatch.setattr(
        commands_module,
        "COMMAND_PATTERNS",
        [*commands_module.COMMAND_PATTERNS, optional_pat],
    )
    missing_opt = eng.process("calibrate sensor", OWNER)
    assert missing_opt.intent == "calibrate_mode"
    assert missing_opt.params == {}
    assert missing_opt.response == "Calibrating {0}."

    matched_opt = eng.process("calibrate alpha sensor", OWNER)
    assert matched_opt.intent == "calibrate_mode"
    assert matched_opt.params == {"mode": "alpha"}
    assert matched_opt.response == "Calibrating alpha."


def test_list_categories() -> None:
    eng = VoiceCommandParser()
    cats = eng.list_categories()
    assert "session" in cats
    assert "playback" in cats


def test_suggest() -> None:
    eng = VoiceCommandParser()
    suggestions = eng.suggest()
    assert len(suggestions) >= 8


def test_without_the_engine_the_parser_selects_the_python_matcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An absent engine is detected at import and the Python matcher serves."""
    without = fresh_copy(commands_module, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False
    assert fresh_copy(commands_module, monkeypatch)._HAS_RUST is ("native" in IMPLEMENTATIONS)


if "native" in IMPLEMENTATIONS:

    def test_the_python_matcher_and_the_engine_agree(monkeypatch: pytest.MonkeyPatch) -> None:
        """Both matchers give every phrase the same intent, parameters, reply and confidence."""
        parser = commands_module.VoiceCommandParser()

        def heard() -> list[tuple[object, ...]]:
            commands = [parser.process(phrase, OWNER) for phrase in PHRASES]
            return [
                (item.intent, item.category, item.params, item.response, item.confidence)
                for item in commands
            ]

        monkeypatch.setattr(commands_module, "_HAS_RUST", True)
        native = heard()
        monkeypatch.setattr(commands_module, "_HAS_RUST", False)
        floor = heard()
        assert floor == native

        optional_pat = CommandPattern(
            "calibrate_mode",
            "settings",
            r"calibrate(?:\s+(\w+))?\s+sensor",
            "Calibrating {0}.",
            ["mode", "extra"],
        )
        monkeypatch.setattr(
            commands_module,
            "COMMAND_PATTERNS",
            [*commands_module.COMMAND_PATTERNS, optional_pat],
        )
        for phrase in ("calibrate sensor", "calibrate alpha sensor"):
            monkeypatch.setattr(commands_module, "_HAS_RUST", True)
            rs_cmd = parser.process(phrase, OWNER)
            monkeypatch.setattr(commands_module, "_HAS_RUST", False)
            py_cmd = parser.process(phrase, OWNER)
            assert (
                py_cmd.intent,
                py_cmd.category,
                py_cmd.params,
                py_cmd.response,
                py_cmd.confidence,
            ) == (
                rs_cmd.intent,
                rs_cmd.category,
                rs_cmd.params,
                rs_cmd.response,
                rs_cmd.confidence,
            )
