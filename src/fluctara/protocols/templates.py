# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Templates
"""Pre-built phase-scheduled audio protocol templates."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import RLock
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import numpy.typing as npt

from fluctara.audio.block_render import block_ranges
from fluctara.audio.lut_oscillator import lut_binaural
from fluctara.audio.pcm_stream import BLOCK_FRAMES, PcmWavStream
from fluctara.refusals import RequestRefusal


@dataclass(frozen=True)
class ProtocolPhase:
    """One phase of a template: its duration in minutes, carrier and beat in Hz, depth, volume."""

    name: str
    phase_type: str
    duration_minutes: float
    carrier_hz: float
    beat_hz: float
    modulation_depth: float
    volume: float = 0.7
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return the phase in its wire shape (fixed 0.1 Hz pan and 30 s transition)."""
        return {
            "name": self.name,
            "phase_type": self.phase_type,
            "duration_minutes": self.duration_minutes,
            "description": self.description,
            "frequencies": {
                "carrier_hz": self.carrier_hz,
                "beat_hz": self.beat_hz,
                "modulation_depth": self.modulation_depth,
                "pan_frequency": 0.1,
                "volume": self.volume,
            },
            "transition_time_seconds": 30.0,
        }


@dataclass(frozen=True)
class ProtocolTemplate:
    """A built-in phase-scheduled audio protocol: identity, category, difficulty and phases."""

    id: str
    name: str
    category: str
    difficulty: str
    total_duration_minutes: float
    popularity_score: int
    phases: tuple[ProtocolPhase, ...]

    def to_dict(self) -> dict[str, Any]:
        """Return the template in its wire shape, phases included."""
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "difficulty": self.difficulty,
            "total_duration_minutes": self.total_duration_minutes,
            "phases": [phase.to_dict() for phase in self.phases],
            "popularity_score": self.popularity_score,
        }


def _phase(
    name: str,
    phase_type: str,
    duration_minutes: float,
    carrier_hz: float,
    beat_hz: float,
    modulation_depth: float,
    description: str,
) -> ProtocolPhase:
    return ProtocolPhase(
        name=name,
        phase_type=phase_type,
        duration_minutes=duration_minutes,
        carrier_hz=carrier_hz,
        beat_hz=beat_hz,
        modulation_depth=modulation_depth,
        description=description,
    )


def _template(
    protocol_id: str,
    name: str,
    category: str,
    difficulty: str,
    total_duration_minutes: float,
    popularity_score: int,
    phases: tuple[ProtocolPhase, ...],
) -> ProtocolTemplate:
    return ProtocolTemplate(
        id=protocol_id,
        name=name,
        category=category,
        difficulty=difficulty,
        total_duration_minutes=total_duration_minutes,
        popularity_score=popularity_score,
        phases=phases,
    )


PROTOCOL_TEMPLATES: dict[str, ProtocolTemplate] = {
    item.id: item
    for item in (
        _template(
            "deep_sleep_induction",
            "Deep Sleep Induction",
            "sleep",
            "beginner",
            45,
            95,
            (
                _phase("Relaxation", "induction", 10, 432, 10.0, 0.5, "Alpha waves"),
                _phase("Theta Transition", "deepening", 10, 396, 6.0, 0.6, "Theta descent"),
                _phase("Deep Delta", "main", 25, 285, 2.5, 0.7, "Delta sleep"),
            ),
        ),
        _template(
            "power_nap",
            "20-Minute Power Nap",
            "sleep",
            "beginner",
            20,
            88,
            (
                _phase("Quick Drop", "induction", 5, 417, 8.0, 0.6, "Alpha-theta descent"),
                _phase("Light Sleep", "main", 10, 396, 5.5, 0.65, "Theta restoration"),
                _phase("Gentle Wake", "emergence", 5, 528, 12.0, 0.5, "Alpha-SMR return"),
            ),
        ),
        _template(
            "deep_focus",
            "Deep Focus & Flow State",
            "focus",
            "intermediate",
            60,
            92,
            (
                _phase("Activation", "induction", 5, 400, 10.0, 0.5, "Calm alertness"),
                _phase("Focus Block 1", "main", 25, 440, 14.0, 0.55, "SMR-low beta"),
                _phase("Micro-Reset", "transition", 3, 432, 10.0, 0.4, "Alpha reset"),
                _phase("Focus Block 2", "main", 25, 440, 15.0, 0.55, "Sustained focus"),
                _phase("Wind Down", "emergence", 2, 432, 10.0, 0.4, "Completion"),
            ),
        ),
        _template(
            "study_session",
            "Study & Learning Enhancement",
            "focus",
            "beginner",
            45,
            85,
            (
                _phase("Open Mind", "induction", 5, 528, 10.5, 0.5, "Receptivity"),
                _phase("Active Learning", "main", 20, 440, 12.0, 0.55, "SMR learning"),
                _phase("Memory Encoding", "deepening", 15, 417, 7.5, 0.6, "Encoding"),
                _phase("Integration", "emergence", 5, 432, 10.0, 0.45, "Integration"),
            ),
        ),
        _template(
            "zen_meditation",
            "Zen Meditation",
            "meditation",
            "intermediate",
            30,
            90,
            (
                _phase("Settling", "induction", 5, 136.1, 10.0, 0.4, "Om alpha"),
                _phase("Deepening", "deepening", 5, 136.1, 7.83, 0.5, "Schumann"),
                _phase("Stillness", "main", 15, 136.1, 7.0, 0.55, "Deep theta"),
                _phase("Return", "emergence", 5, 136.1, 10.0, 0.4, "Alpha return"),
            ),
        ),
        _template(
            "theta_gateway",
            "Theta Gateway - Deep Meditation",
            "meditation",
            "advanced",
            45,
            78,
            (
                _phase("Preparation", "induction", 8, 432, 10.0, 0.5, "Alpha foundation"),
                _phase("Descent", "deepening", 7, 396, 6.5, 0.6, "Theta entry"),
                _phase("Deep Theta", "main", 20, 396, 4.5, 0.7, "Theta immersion"),
                _phase("Integration", "transition", 5, 417, 7.0, 0.55, "Integration"),
                _phase("Grounded Return", "emergence", 5, 256, 10.0, 0.4, "Grounding"),
            ),
        ),
        _template(
            "instant_calm",
            "Instant Calm",
            "stress_relief",
            "beginner",
            10,
            94,
            (
                _phase("Emergency Calm", "induction", 3, 396, 8.0, 0.6, "Rapid alpha"),
                _phase("Stabilization", "main", 5, 432, 10.0, 0.55, "Sustained calm"),
                _phase("Centered Return", "emergence", 2, 528, 10.5, 0.45, "Balanced return"),
            ),
        ),
        _template(
            "deep_relaxation",
            "Deep Relaxation & Recovery",
            "stress_relief",
            "beginner",
            30,
            89,
            (
                _phase("Unwinding", "induction", 8, 432, 10.0, 0.5, "Alpha relaxation"),
                _phase("Deep Rest", "main", 15, 396, 6.0, 0.6, "Theta rest"),
                _phase("Renewal", "emergence", 7, 528, 10.0, 0.45, "Renewal"),
            ),
        ),
        _template(
            "morning_activation",
            "Morning Activation",
            "energy",
            "beginner",
            15,
            87,
            (
                _phase("Gentle Wake", "induction", 3, 528, 10.0, 0.4, "Awakening"),
                _phase("Activation", "main", 8, 528, 14.0, 0.55, "SMR-beta activation"),
                _phase("Ready State", "emergence", 4, 440, 16.0, 0.5, "Ready state"),
            ),
        ),
        _template(
            "afternoon_recharge",
            "Afternoon Energy Recharge",
            "energy",
            "beginner",
            12,
            82,
            (
                _phase("Reset", "induction", 3, 432, 10.0, 0.45, "Alpha reset"),
                _phase("Energize", "main", 6, 528, 18.0, 0.55, "Beta energising"),
                _phase("Sustain", "emergence", 3, 440, 14.0, 0.5, "SMR sustain"),
            ),
        ),
        _template(
            "creative_flow",
            "Creative Flow State",
            "creativity",
            "intermediate",
            40,
            83,
            (
                _phase("Open Mind", "induction", 8, 417, 10.0, 0.5, "Openness"),
                _phase("Alpha-Theta Gateway", "deepening", 7, 417, 7.83, 0.6, "Gateway"),
                _phase("Creative Flow", "main", 20, 432, 8.0, 0.55, "Creative state"),
                _phase("Manifestation", "emergence", 5, 528, 12.0, 0.45, "Creative action"),
            ),
        ),
        _template(
            "cellular_healing",
            "528 Hz Cellular Healing",
            "healing",
            "intermediate",
            35,
            80,
            (
                _phase("Preparation", "induction", 5, 528, 10.0, 0.5, "528 Hz alpha"),
                _phase("Healing State", "main", 25, 528, 7.0, 0.6, "Healing theta"),
                _phase("Integration", "emergence", 5, 528, 10.0, 0.45, "Integration"),
            ),
        ),
        _template(
            "pain_relief",
            "Natural Pain Relief",
            "pain_management",
            "beginner",
            25,
            75,
            (
                _phase("Relaxation", "induction", 5, 174, 10.0, 0.5, "174 Hz foundation"),
                _phase("Pain Modulation", "main", 15, 174, 4.0, 0.6, "Delta modulation"),
                _phase("Comfort", "emergence", 5, 285, 10.0, 0.45, "Comfort return"),
            ),
        ),
        _template(
            "pre_performance",
            "Pre-Performance Peak State",
            "athletic",
            "intermediate",
            20,
            77,
            (
                _phase("Center", "induction", 5, 432, 10.0, 0.5, "Alpha centring"),
                _phase("Visualisation", "main", 8, 440, 8.5, 0.55, "Visualisation"),
                _phase("Activation", "emergence", 7, 528, 14.0, 0.5, "Peak state"),
            ),
        ),
        _template(
            "sacred_connection",
            "Sacred Connection",
            "spiritual",
            "advanced",
            45,
            72,
            (
                _phase("Purification", "induction", 8, 396, 10.0, 0.5, "396 Hz liberation"),
                _phase("Heart Opening", "deepening", 10, 528, 7.0, 0.6, "528 Hz heart"),
                _phase("Crown Activation", "main", 17, 963, 4.0, 0.65, "963 Hz crown"),
                _phase("Integration", "transition", 5, 432, 7.83, 0.55, "Earth connection"),
                _phase("Grounded Return", "emergence", 5, 256, 10.0, 0.4, "Root grounding"),
            ),
        ),
    )
}

_SESSION_LOCK = RLock()
_ACTIVE_TEMPLATE_SESSIONS: dict[str, dict[str, Any]] = {}


def list_protocol_templates() -> list[dict[str, Any]]:
    """Return every built-in template in its wire shape."""
    return [template.to_dict() for template in PROTOCOL_TEMPLATES.values()]


def list_protocol_categories() -> list[dict[str, Any]]:
    """Return each template category with a title-cased name and its template count."""
    counts: dict[str, int] = {}
    for template in PROTOCOL_TEMPLATES.values():
        counts[template.category] = counts.get(template.category, 0) + 1
    return [
        {"id": category, "name": category.replace("_", " ").title(), "count": counts[category]}
        for category in sorted(counts)
    ]


def list_protocol_templates_by_category(category: str) -> list[dict[str, Any]]:
    """Return the templates of one category (exact match)."""
    return [
        template.to_dict()
        for template in PROTOCOL_TEMPLATES.values()
        if template.category == category
    ]


def list_popular_protocol_templates(limit: int = 10) -> list[dict[str, Any]]:
    """Return up to ``limit`` templates, highest popularity score first."""
    sorted_templates = sorted(
        PROTOCOL_TEMPLATES.values(),
        key=lambda template: template.popularity_score,
        reverse=True,
    )
    return [template.to_dict() for template in sorted_templates[:limit]]


def search_protocol_templates(query: str) -> list[dict[str, Any]]:
    """Return templates whose id, name, category, phase name or description contains ``query``."""
    q = query.lower()
    return [
        template.to_dict()
        for template in PROTOCOL_TEMPLATES.values()
        if q in template.id.lower()
        or q in template.name.lower()
        or q in template.category.lower()
        or any(
            q in phase.name.lower() or q in phase.description.lower() for phase in template.phases
        )
    ]


def get_protocol_template(protocol_id: str) -> dict[str, Any] | None:
    """Return one template in its wire shape, or ``None`` when the id is unknown."""
    template = PROTOCOL_TEMPLATES.get(protocol_id)
    return template.to_dict() if template else None


def protocol_template_sha256(protocol_id: str) -> str:
    """Return the canonical digest of one built-in playback template.

    The digest authenticates exactly the JSON shape returned by
    :func:`get_protocol_template`. It can therefore be carried by a protocol
    package asset before browser playback is allowed to represent compiled
    delivery.

    Parameters
    ----------
    protocol_id : str
        Protocol template whose content is hashed.

    Returns
    -------
    str
        Hexadecimal digest of the selected template.

    Raises
    ------
    KeyError
        If ``protocol_id`` is not in the built-in catalogue.
    """
    template = get_protocol_template(protocol_id)
    if template is None:
        raise KeyError(protocol_id)
    payload = json.dumps(
        template,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _copy_session(session: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(session)


def start_protocol_template_session(protocol_id: str, user_id: str = "default") -> dict[str, Any]:
    """Start an in-memory session at the template's first phase; ``KeyError`` for an unknown id."""
    template = PROTOCOL_TEMPLATES.get(protocol_id)
    if template is None:
        raise KeyError(protocol_id)
    session_id = str(uuid4())
    now = datetime.now(UTC).isoformat()
    session = {
        "session_id": session_id,
        "protocol_id": template.id,
        "protocol_name": template.name,
        "user_id": user_id,
        "status": "active",
        "current_phase_index": 0,
        "phase_started_at": now,
        "session_started_at": now,
        "total_phases": len(template.phases),
        "total_duration_minutes": template.total_duration_minutes,
        "current_phase": template.phases[0].to_dict(),
    }
    with _SESSION_LOCK:
        _ACTIVE_TEMPLATE_SESSIONS[session_id] = session
        return _copy_session(session)


def _owned_session(session_id: str, owner: str | None) -> dict[str, Any]:
    """Fetch a live template session, scoped to its owner when one is supplied.

    A foreign ``owner`` folds into the same ``KeyError`` a missing session raises,
    so a caller cannot read, drive, or probe another user's session by id (no
    existence oracle). ``owner=None`` is the unscoped legacy/unit path.
    """
    session = _ACTIVE_TEMPLATE_SESSIONS.get(session_id)
    if session is None or (owner is not None and session.get("user_id") != owner):
        raise KeyError(session_id)
    return session


def get_protocol_template_session(session_id: str, owner: str | None = None) -> dict[str, Any]:
    """Return a copy of a live session; ``KeyError`` when it is unknown or not ``owner``'s."""
    with _SESSION_LOCK:
        return _copy_session(_owned_session(session_id, owner))


def advance_protocol_template_session(session_id: str, owner: str | None = None) -> dict[str, Any]:
    """Move an active session to its next phase, or mark it completed after the last one."""
    with _SESSION_LOCK:
        session = _owned_session(session_id, owner)
        template = PROTOCOL_TEMPLATES.get(session["protocol_id"])
        if template is None:
            raise KeyError(session["protocol_id"])

        if session["status"] == "active":
            next_index = session["current_phase_index"] + 1
            if next_index >= len(template.phases):
                session["status"] = "completed"
                session["completed_at"] = datetime.now(UTC).isoformat()
            else:
                session["current_phase_index"] = next_index
                session["current_phase"] = template.phases[next_index].to_dict()
                session["phase_started_at"] = datetime.now(UTC).isoformat()
        return _copy_session(session)


def stop_protocol_template_session(session_id: str, owner: str | None = None) -> dict[str, Any]:
    """Mark a live session stopped and return a copy; ``KeyError`` when unknown or foreign."""
    with _SESSION_LOCK:
        session = _owned_session(session_id, owner)
        session["status"] = "stopped"
        session["stopped_at"] = datetime.now(UTC).isoformat()
        return _copy_session(session)


def has_template_session(session_id: str) -> bool:
    """Whether a session with this id is live in the in-memory working set."""
    with _SESSION_LOCK:
        return session_id in _ACTIVE_TEMPLATE_SESSIONS


def restore_template_session(session: dict[str, Any]) -> None:
    """Re-seat a persisted session in the in-memory working set if not present.

    Used by :class:`~fluctara.protocols.template_persistence.PersistedTemplateSessions`
    to hydrate a session after a restart. Session ids are UUIDs, so an id already
    live has been re-created this process and is left untouched.
    """
    with _SESSION_LOCK:
        _ACTIVE_TEMPLATE_SESSIONS.setdefault(session["session_id"], _copy_session(session))


def _phase_sample_counts(template: ProtocolTemplate, n_samples: int) -> list[int]:
    total_minutes = sum(phase.duration_minutes for phase in template.phases)
    counts = [
        int(np.floor(n_samples * phase.duration_minutes / total_minutes))
        for phase in template.phases
    ]
    remainder = n_samples - sum(counts)
    for index in range(remainder):
        counts[index % len(counts)] += 1
    return counts


@dataclass(frozen=True)
class TemplateSegment:
    """One rendered phase: where it starts, how many samples it has and its tone."""

    start: int
    length: int
    carrier_hz: float
    beat_hz: float
    amplitude: float


def template_segments(
    protocol_id: str, *, duration_s: float | None, sample_rate: int, amplitude_scale: float
) -> tuple[TemplateSegment, ...]:
    """Return the phases of a template render in order.

    Each phase is allotted ``floor(n · minutes / total)`` samples plus a share of the
    remainder, and renders ``int(allotted / sample_rate · sample_rate)`` samples, which
    floating-point division can make one fewer: the delivered files were rendered that
    way, and their digests address them, so the length rule is kept.

    Parameters
    ----------
    protocol_id : str
        Protocol template whose content is hashed.
    duration_s : float | None
        Length of the rendered signal in seconds.
    sample_rate : int
        Sampling frequency in hertz.
    amplitude_scale : float
        Gain applied to the template levels.

    Returns
    -------
    tuple[TemplateSegment, ...]
        Ordered segments with the requested amplitude scaling.

    Raises
    ------
    KeyError
        If ``protocol_id`` is not in the built-in catalogue.
    RequestRefusal
        If the duration or a phase's length is not positive.
    """
    template = PROTOCOL_TEMPLATES.get(protocol_id)
    if template is None:
        raise KeyError(protocol_id)
    if duration_s is None:
        duration_s = template.total_duration_minutes * 60.0
    if not duration_s > 0.0:
        raise RequestRefusal("duration_s must be positive")
    n_samples = max(1, int(duration_s * sample_rate))
    segments: list[TemplateSegment] = []
    start = 0
    for phase, count in zip(
        template.phases, _phase_sample_counts(template, n_samples), strict=True
    ):
        length = int(count / sample_rate * sample_rate)
        if length <= 0:
            raise RequestRefusal(f"duration_s is too short for phase {phase.name!r}")
        amplitude = float(np.clip(phase.volume * phase.modulation_depth * amplitude_scale, 0, 1))
        segments.append(TemplateSegment(start, length, phase.carrier_hz, phase.beat_hz, amplitude))
        start += length
    return tuple(segments)


#: Largest RIFF ``data`` size a 32-bit WAV header can describe with its 36-byte preamble.
MAX_WAV_DATA_BYTES = 0xFFFF_FFFF - 36


def protocol_template_wav_bytes(
    protocol_id: str,
    *,
    duration_s: float | None,
    sample_rate: int,
    bit_depth: Literal[16, 24, 32],
    amplitude_scale: float = 1.0,
) -> int:
    """Return the exact size of a template WAV without an info chunk.

    Parameters
    ----------
    protocol_id : str
        Protocol template whose content is hashed.
    duration_s : float | None
        Length of the rendered signal in seconds.
    sample_rate : int
        Sampling frequency in hertz.
    bit_depth : Literal[16, 24, 32]
        Sample precision used to encode the output.
    amplitude_scale : float
        Gain applied to the template levels.

    Returns
    -------
    int
        Byte count of the encoded WAV including its header.

    Raises
    ------
    RequestRefusal
        If the duration is not positive, a phase would be empty, or the file would
        exceed the 4 GiB size a WAV header can describe.

    Notes
    -----
    ``KeyError`` — If ``protocol_id`` is not in the built-in catalogue.
    """
    segments = template_segments(
        protocol_id, duration_s=duration_s, sample_rate=sample_rate, amplitude_scale=amplitude_scale
    )
    data = (segments[-1].start + segments[-1].length) * 2 * (bit_depth // 8)
    if data > MAX_WAV_DATA_BYTES:
        raise RequestRefusal("the render would exceed the 4 GiB WAV size limit")
    return 44 + data


def _edge_fade_gain(
    local: npt.NDArray[np.int64], length: int, sample_rate: int
) -> npt.NDArray[np.float64] | None:
    """Return the 5 ms raised-cosine fade at each end of a phase, or ``None`` when too short."""
    fade_n = min(max(1, int(0.005 * sample_rate)), length // 2)
    if fade_n <= 1:
        return None
    fade = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, fade_n, endpoint=True)))
    gain = np.ones(local.size)
    head = local < fade_n
    gain[head] = fade[local[head]]
    tail = local >= length - fade_n
    gain[tail] = fade[::-1][local[tail] - (length - fade_n)]
    return gain


def protocol_template_stream(
    protocol_id: str,
    *,
    duration_s: float | None = None,
    sample_rate: int = 44100,
    bit_depth: Literal[16, 24, 32] = 16,
    amplitude_scale: float = 1.0,
    info_chunk: bytes = b"",
) -> PcmWavStream:
    """Measure a template render that is encoded block by block.

    Each phase is the compiled engine's wavetable binaural beat
    (:func:`fluctara.audio.lut_oscillator.lut_binaural`) starting from phase zero at
    ``volume × modulation depth × amplitude_scale`` (clamped to 0–1), with a 5 ms
    raised-cosine fade at each end. Samples are written at their rendered level, so the
    file equals the one-shot render byte for byte.

    ``info_chunk`` is a complete RIFF ``LIST``/``INFO`` chunk, built with
    :func:`fluctara.audio.tagging.riff_info_chunk`. It exists so a file that is
    sold and a file that is streamed come out of the *same* renderer: a delivered
    session has to carry its description, and the alternative — a second render
    path in the build tool — is how the thing people pay for quietly stops being
    the thing that was tested.
    """
    segments = template_segments(
        protocol_id, duration_s=duration_s, sample_rate=sample_rate, amplitude_scale=amplitude_scale
    )
    frames = segments[-1].start + segments[-1].length

    def blocks() -> Iterator[npt.NDArray[np.float64]]:
        """Yield both ears of every phase that overlaps each block."""
        for start, stop in block_ranges(frames, BLOCK_FRAMES):
            block = np.empty((2, stop - start))
            for segment in segments:
                low = max(start, segment.start)
                high = min(stop, segment.start + segment.length)
                if low >= high:
                    continue
                left, right = lut_binaural(
                    carrier_hz=segment.carrier_hz,
                    beat_hz=segment.beat_hz,
                    amplitude=segment.amplitude,
                    phase_offset=0.0,
                    sample_rate=sample_rate,
                    start=low - segment.start,
                    stop=high - segment.start,
                )
                gain = _edge_fade_gain(
                    np.arange(low - segment.start, high - segment.start, dtype=np.int64),
                    segment.length,
                    sample_rate,
                )
                if gain is not None:
                    left = (left.astype(np.float64) * gain).astype(np.float32)
                    right = (right.astype(np.float64) * gain).astype(np.float32)
                block[0, low - start : high - start] = left
                block[1, low - start : high - start] = right
            yield block

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=2,
        peak=None,
        blocks=blocks,
        bit_depth=bit_depth,
        info_chunk=info_chunk,
    )


def render_protocol_template_wav(
    protocol_id: str,
    *,
    duration_s: float | None = None,
    sample_rate: int = 44100,
    bit_depth: Literal[16, 24, 32] = 16,
    amplitude_scale: float = 1.0,
    info_chunk: bytes = b"",
) -> bytes:
    """Render a whole template to WAV bytes (see :func:`protocol_template_stream`)."""
    stream = protocol_template_stream(
        protocol_id,
        duration_s=duration_s,
        sample_rate=sample_rate,
        bit_depth=bit_depth,
        amplitude_scale=amplitude_scale,
        info_chunk=info_chunk,
    )
    return b"".join(stream.iter_bytes())
