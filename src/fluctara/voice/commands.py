# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice Commands
"""Voice command parser: regex pattern matching, wake word detection, command history.

Rust path: _match → py_voice_match (686µs/32 patterns, Rust regex crate).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin

if TYPE_CHECKING:
    from fluctara_engine import py_voice_match as _rust_match
else:
    try:
        from fluctara_engine import py_voice_match as _rust_match
    except ImportError:
        _rust_match = None

_HAS_RUST = _rust_match is not None


class CommandCategory(StrEnum):
    """Top-level functional categories for parsed voice commands."""

    SESSION = "session"
    PLAYBACK = "playback"
    SETTINGS = "settings"
    NAVIGATION = "navigation"
    QUERY = "query"
    PRESET = "preset"
    BIOFEEDBACK = "biofeedback"


class CommandIntent(StrEnum):
    """Canonical intent identifiers emitted by :class:`VoiceCommandParser`."""

    START_SESSION = "start_session"
    STOP_SESSION = "stop_session"
    PAUSE = "pause"
    RESUME = "resume"
    PLAY = "play"
    STOP = "stop"
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    SET_VOLUME = "set_volume"
    MUTE = "mute"
    UNMUTE = "unmute"
    SET_FREQUENCY = "set_frequency"
    SET_DURATION = "set_duration"
    SET_LAYER = "set_layer"
    GO_TO_TAB = "go_to_tab"
    SHOW_DASHBOARD = "show_dashboard"
    SHOW_HISTORY = "show_history"
    STATUS = "status"
    TIME_REMAINING = "time_remaining"
    CURRENT_FREQUENCY = "current_frequency"
    LOAD_PRESET = "load_preset"
    SAVE_PRESET = "save_preset"
    SHOW_HEART_RATE = "show_heart_rate"
    SHOW_HRV = "show_hrv"
    CONNECT_DEVICE = "connect_device"
    UNKNOWN = "unknown"


@dataclass
class CommandPattern:
    """Regex pattern entry mapping spoken text to an intent and reply template."""

    intent: str
    category: str
    pattern: str
    response_template: str
    param_names: list[str] = field(default_factory=list)


@dataclass
class VoiceCommand:
    """Parsed voice utterance with extracted parameters, reply text, and metadata."""

    command_id: str
    raw_text: str
    intent: str
    category: str
    params: dict[str, Any] = field(default_factory=dict)
    response: str = ""
    confidence: float = 1.0
    timestamp: str = ""


WAKE_WORDS = ["fluctara", "hey fluctara"]

COMMAND_PATTERNS: list[CommandPattern] = [
    # Session
    CommandPattern(
        CommandIntent.START_SESSION,
        CommandCategory.SESSION,
        r"(?:start|begin|launch)\s+(?:a\s+)?session",
        "Starting session.",
    ),
    CommandPattern(
        CommandIntent.START_SESSION,
        CommandCategory.SESSION,
        r"(?:start|begin)\s+(?:a\s+)?(\w+)\s+session",
        "Starting {0} session.",
        ["session_type"],
    ),
    CommandPattern(
        CommandIntent.STOP_SESSION,
        CommandCategory.SESSION,
        r"(?:stop|end|finish|terminate)\s+(?:the\s+)?session",
        "Session stopped.",
    ),
    CommandPattern(
        CommandIntent.PAUSE, CommandCategory.SESSION, r"pause(?:\s+(?:the\s+)?session)?", "Paused."
    ),
    CommandPattern(
        CommandIntent.RESUME,
        CommandCategory.SESSION,
        r"(?:resume|continue|unpause)(?:\s+(?:the\s+)?session)?",
        "Resumed.",
    ),
    # Playback
    CommandPattern(CommandIntent.PLAY, CommandCategory.PLAYBACK, r"play(?:\s+audio)?", "Playing."),
    CommandPattern(
        CommandIntent.STOP,
        CommandCategory.PLAYBACK,
        r"stop(?:\s+(?:the\s+)?audio)?$",
        "Audio stopped.",
    ),
    CommandPattern(
        CommandIntent.VOLUME_UP,
        CommandCategory.PLAYBACK,
        r"(?:turn\s+up|increase|raise|louder)\s*(?:the\s+)?(?:volume)?",
        "Volume up.",
    ),
    CommandPattern(
        CommandIntent.VOLUME_DOWN,
        CommandCategory.PLAYBACK,
        r"(?:turn\s+down|decrease|lower|quieter)\s*(?:the\s+)?(?:volume)?",
        "Volume down.",
    ),
    CommandPattern(
        CommandIntent.SET_VOLUME,
        CommandCategory.PLAYBACK,
        r"(?:set\s+)?volume\s+(?:to\s+)?(\d+)",
        "Volume set to {0}.",
        ["level"],
    ),
    CommandPattern(CommandIntent.MUTE, CommandCategory.PLAYBACK, r"mute", "Muted."),
    CommandPattern(CommandIntent.UNMUTE, CommandCategory.PLAYBACK, r"unmute", "Unmuted."),
    # Settings
    CommandPattern(
        CommandIntent.SET_FREQUENCY,
        CommandCategory.SETTINGS,
        r"(?:set\s+)?(?:frequency|freq)\s+(?:to\s+)?(\d+(?:\.\d+)?)\s*(?:hz|hertz)?",
        "Frequency set to {0} Hz.",
        ["frequency_hz"],
    ),
    CommandPattern(
        CommandIntent.SET_DURATION,
        CommandCategory.SETTINGS,
        r"(?:set\s+)?(?:duration|time|timer)\s+(?:to\s+)?(\d+)\s*(?:min(?:utes?)?)?",
        "Duration set to {0} minutes.",
        ["duration_minutes"],
    ),
    CommandPattern(
        CommandIntent.SET_LAYER,
        CommandCategory.SETTINGS,
        r"(?:set|switch|change)\s+(?:to\s+)?layer\s+(\d+)",
        "Switched to layer {0}.",
        ["layer"],
    ),
    CommandPattern(
        CommandIntent.SET_LAYER,
        CommandCategory.SETTINGS,
        r"(?:activate|enable)\s+layer\s+(\d+)",
        "Layer {0} activated.",
        ["layer"],
    ),
    # Navigation
    CommandPattern(
        CommandIntent.GO_TO_TAB,
        CommandCategory.NAVIGATION,
        r"(?:go\s+to|open|show|switch\s+to)\s+(?:the\s+)?(\w+)\s+tab",
        "Navigating to {0}.",
        ["tab_name"],
    ),
    CommandPattern(
        CommandIntent.SHOW_DASHBOARD,
        CommandCategory.NAVIGATION,
        r"(?:show|open)\s+(?:the\s+)?dashboard",
        "Opening dashboard.",
    ),
    CommandPattern(
        CommandIntent.SHOW_HISTORY,
        CommandCategory.NAVIGATION,
        r"(?:show|open|view)\s+(?:the\s+)?(?:session\s+)?history",
        "Opening history.",
    ),
    CommandPattern(
        CommandIntent.GO_TO_TAB,
        CommandCategory.NAVIGATION,
        r"(?:go\s+to|navigate\s+to)\s+(\w+)",
        "Navigating to {0}.",
        ["tab_name"],
    ),
    # Query
    CommandPattern(
        CommandIntent.STATUS,
        CommandCategory.QUERY,
        r"(?:what(?:'s|\s+is)\s+(?:the\s+)?)?status",
        "Fetching status.",
    ),
    CommandPattern(
        CommandIntent.TIME_REMAINING,
        CommandCategory.QUERY,
        r"(?:how\s+much\s+)?time\s+(?:is\s+)?(?:remaining|left)",
        "Checking time remaining.",
    ),
    CommandPattern(
        CommandIntent.CURRENT_FREQUENCY,
        CommandCategory.QUERY,
        r"(?:what(?:'s|\s+is)\s+(?:the\s+)?)?(?:current\s+)?frequency",
        "Fetching current frequency.",
    ),
    CommandPattern(
        CommandIntent.STATUS,
        CommandCategory.QUERY,
        r"(?:give\s+me\s+(?:a\s+)?)?(?:status\s+)?(?:update|report)",
        "Generating status report.",
    ),
    # Preset
    CommandPattern(
        CommandIntent.LOAD_PRESET,
        CommandCategory.PRESET,
        r"(?:load|use|apply)\s+(?:the\s+)?(?:preset\s+)?[\"']?(\w[\w\s-]*?)[\"']?\s*(?:preset)?$",
        "Loading preset {0}.",
        ["preset_name"],
    ),
    CommandPattern(
        CommandIntent.SAVE_PRESET,
        CommandCategory.PRESET,
        r"(?:save|store)\s+(?:as\s+)?(?:preset\s+)?[\"']?(\w[\w\s-]*?)[\"']?$",
        "Saving preset {0}.",
        ["preset_name"],
    ),
    CommandPattern(
        CommandIntent.LOAD_PRESET,
        CommandCategory.PRESET,
        r"(?:switch\s+to|activate)\s+(?:the\s+)?(\w+)\s+(?:preset|mode|profile)",
        "Switching to {0}.",
        ["preset_name"],
    ),
    # Biofeedback
    CommandPattern(
        CommandIntent.SHOW_HEART_RATE,
        CommandCategory.BIOFEEDBACK,
        r"(?:show|what(?:'s|\s+is))\s+(?:my\s+)?(?:heart\s+rate|hr|pulse)",
        "Fetching heart rate.",
    ),
    CommandPattern(
        CommandIntent.SHOW_HRV,
        CommandCategory.BIOFEEDBACK,
        r"(?:show|what(?:'s|\s+is))\s+(?:my\s+)?(?:hrv|heart\s+rate\s+variability)",
        "Fetching HRV.",
    ),
    CommandPattern(
        CommandIntent.CONNECT_DEVICE,
        CommandCategory.BIOFEEDBACK,
        r"(?:connect|pair|link)\s+(?:my\s+)?(?:device|sensor|eeg|headband|watch)",
        "Scanning for devices.",
    ),
    CommandPattern(
        CommandIntent.CONNECT_DEVICE,
        CommandCategory.BIOFEEDBACK,
        r"(?:connect|pair)\s+(?:to\s+)?(\w+)",
        "Connecting to {0}.",
        ["device_name"],
    ),
    CommandPattern(
        CommandIntent.SHOW_HEART_RATE,
        CommandCategory.BIOFEEDBACK,
        r"(?:check|read)\s+(?:my\s+)?(?:biometrics|vitals)",
        "Fetching biometrics.",
    ),
]

_COMPILED = [(cp, re.compile(cp.pattern, re.IGNORECASE)) for cp in COMMAND_PATTERNS]


def _strip_wake_word(text: str) -> str:
    lower = text.lower().strip()
    for ww in WAKE_WORDS:
        if lower.startswith(ww):
            return text[len(ww) :].strip().lstrip(",").strip()
    return text.strip()


MAX_HISTORY_COMMANDS = 500
"""Most commands one account's history keeps; the oldest are dropped."""

_LEGACY_SHARED_KEY = "global"
"""History entity earlier versions wrote for every account together; never read."""


class VoiceCommandParser(PersistentEngineMixin):
    """Voice command parser with a persistent command history per account.

    Pattern matching, wake-word detection and the intent/category catalogues are
    stateless. Each account's spoken text is its own ``history`` entity (engine
    ``"voice"``), owned by that account, persisted through
    :class:`~fluctara.db.persistent.PersistentEngineMixin` so it survives a
    restart; the ``db=None`` fallback keeps it in memory for tests and CLI use.
    The owner column also puts the text into that account's personal-data export
    and erasure.

    Earlier versions kept one shared log under :data:`_LEGACY_SHARED_KEY` with no
    owner, which served every account's command text to any caller and let any
    caller delete all of it. Those rows are never read or written now; deleting
    them is an owner decision, because the text in them cannot be attributed.
    """

    _engine_name = "voice"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind an optional SQLAlchemy session, falling back to process memory when absent."""
        self._init_persistent(db)

    def process(self, raw_text: str, owner_id: str) -> VoiceCommand:
        """Parse ``raw_text`` and append it to ``owner_id``'s own history."""
        stripped = _strip_wake_word(raw_text)
        intent, category, params, response, confidence = self._match(stripped)
        cmd = VoiceCommand(
            command_id=uuid.uuid4().hex[:12],
            raw_text=raw_text,
            intent=intent,
            category=category,
            params=params,
            response=response,
            confidence=confidence,
            timestamp=datetime.now(UTC).isoformat(),
        )

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            commands = [*data["commands"], asdict(cmd)]
            data["commands"] = commands[-MAX_HISTORY_COMMANDS:]
            return data

        self._mutate(
            "history",
            owner_id,
            _append,
            user_id=owner_id,
            create_default=lambda: {"commands": []},
        )
        return cmd

    def _match(self, text: str) -> tuple[str, str, dict[str, Any], str, float]:
        if _HAS_RUST:
            patterns = [cp.pattern for cp in COMMAND_PATTERNS]
            result = _rust_match(text, patterns)
            if result is not None:
                idx, groups = result
                cp = COMMAND_PATTERNS[idx]
                params: dict[str, Any] = {}
                for i, name in enumerate(cp.param_names):
                    if i < len(groups) and groups[i]:
                        params[name] = groups[i].strip()
                response = cp.response_template
                for i, g in enumerate(groups):
                    if g:
                        response = response.replace(f"{{{i}}}", g.strip())
                return cp.intent, cp.category, params, response, 1.0
            return CommandIntent.UNKNOWN, "", {}, "Sorry, I didn't understand that.", 0.0
        # Recompile only when COMMAND_PATTERNS is monkeypatched in tests, matching
        # the Rust branch and list_intents() which both read COMMAND_PATTERNS live.
        compiled = (
            _COMPILED
            if len(_COMPILED) == len(COMMAND_PATTERNS)
            and all(
                cached_cp is pat
                for (cached_cp, _), pat in zip(_COMPILED, COMMAND_PATTERNS, strict=True)
            )
            else [(cp, re.compile(cp.pattern, re.IGNORECASE)) for cp in COMMAND_PATTERNS]
        )
        for cp, rx in compiled:
            m = rx.search(text)
            if m:
                matched = m.groups()
                params = {}
                for i, name in enumerate(cp.param_names):
                    if i < len(matched) and matched[i]:
                        params[name] = matched[i].strip()
                response = cp.response_template
                for i, g in enumerate(matched):
                    if g:
                        response = response.replace(f"{{{i}}}", g.strip())
                return cp.intent, cp.category, params, response, 1.0
        return CommandIntent.UNKNOWN, "", {}, "Sorry, I didn't understand that.", 0.0

    def detect_wake_word(self, text: str) -> bool:
        """Return whether ``text`` begins with a recognised wake word."""
        lower = text.lower().strip()
        return any(lower.startswith(ww) for ww in WAKE_WORDS)

    def get_history(self, owner_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return ``owner_id``'s most recent commands, newest last."""
        data = self._load("history", owner_id)
        commands: list[dict[str, Any]] = data["commands"] if data else []
        return commands[-limit:]

    def clear_history(self, owner_id: str) -> int:
        """Delete ``owner_id``'s own history and return how many commands went."""
        # Atomic read-count-then-reset under the per-key lock so a concurrent
        # ``process`` append cannot slip a command between the count and the wipe.
        with self._key_lock("history", owner_id):
            existing = self._authoritative_load("history", owner_id)
            n = len(existing["commands"]) if existing else 0
            self._store("history", owner_id, {"commands": []}, user_id=owner_id)
            return n

    def list_intents(self) -> list[dict[str, Any]]:
        """Return unique supported intents with their categories and parameter names."""
        seen: dict[str, dict[str, Any]] = {}
        for cp in COMMAND_PATTERNS:
            if cp.intent not in seen:
                seen[cp.intent] = {
                    "intent": cp.intent,
                    "category": cp.category,
                    "param_names": cp.param_names,
                }
        return list(seen.values())

    def list_categories(self) -> list[str]:
        """Return all command category names in catalogue order."""
        return [c.value for c in CommandCategory]

    def suggest(self) -> list[dict[str, Any]]:
        """Return sample spoken command phrases paired with their expected intents."""
        return [
            {"text": "Start a session", "intent": CommandIntent.START_SESSION},
            {"text": "Set frequency to 10 Hz", "intent": CommandIntent.SET_FREQUENCY},
            {"text": "Volume up", "intent": CommandIntent.VOLUME_UP},
            {"text": "Show dashboard", "intent": CommandIntent.SHOW_DASHBOARD},
            {"text": "What's my heart rate?", "intent": CommandIntent.SHOW_HEART_RATE},
            {"text": "Load preset deep focus", "intent": CommandIntent.LOAD_PRESET},
            {"text": "Pause", "intent": CommandIntent.PAUSE},
            {"text": "Status", "intent": CommandIntent.STATUS},
            {"text": "Connect device", "intent": CommandIntent.CONNECT_DEVICE},
            {"text": "Set duration to 30 minutes", "intent": CommandIntent.SET_DURATION},
        ]
