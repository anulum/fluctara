# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sacred Geometry Visualizer
"""Sacred geometry visualizer — patterns, modes, entrainment bridge.

Maps entrainment frequency + biometrics -> visual geometry parameters
with ITU-R BT.1702-3 sub-3 Hz octave-subharmonic gating when no
instrument-calibrated harmonic display is bound.

This subsystem is marketed as **VIBRANA**: the public HTTP surface
(`/api/v1/vibrana`, `/api/v2/vibrana-entrainment`), the `/ws/vibrana`
stream and payload keys (e.g. the orchestrator's `vibrana` event key,
lazarus' `vibrana_strength`) keep that brand as a frozen external
contract. Internally the code is named by content (P2 rename,
2026-07-13): package `sacredgeometry`, class `SacredGeometryVisualizer`.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace
from enum import StrEnum
from threading import Lock
from typing import TYPE_CHECKING, Any

from fluctara.visualization.isoluminant import (
    ISOLUMINANT_TARGET_Y,
    MAX_SAFE_RED_RATIO,
    project_isoluminant_srgb,
)
from fluctara.visualization.photosensitivity import (
    MAXIMUM_GENERAL_FLASH_HZ,
    safe_subharmonic_hz,
)

if TYPE_CHECKING:
    from fluctara_engine import py_flower_of_life as _rust_flower_of_life
    from fluctara_engine import py_metatron_cube as _rust_metatron_cube
    from fluctara_engine import py_thirteen_fold as _rust_thirteen_fold
    from fluctara_engine import py_torus as _rust_torus
    from fluctara_engine import py_visual_sync as _rust_visual_sync
else:
    try:
        from fluctara_engine import py_flower_of_life as _rust_flower_of_life
        from fluctara_engine import py_metatron_cube as _rust_metatron_cube
        from fluctara_engine import py_thirteen_fold as _rust_thirteen_fold
        from fluctara_engine import py_torus as _rust_torus
        from fluctara_engine import py_visual_sync as _rust_visual_sync
    except ImportError:
        _rust_flower_of_life = None
        _rust_metatron_cube = None
        _rust_thirteen_fold = None
        _rust_torus = None
        _rust_visual_sync = None

_HAS_RUST = _rust_flower_of_life is not None

PHI = 1.6180339887498949
THIRTEEN_FOLD_ANGLE = 2 * math.pi / 13
MAX_VISUAL_FREQ = MAXIMUM_GENERAL_FLASH_HZ  # 3.0 Hz ITU-R BT.1702-3 Guideline 1 ceiling


class SacredGeometryMode(StrEnum):
    """Choose a visual palette and its pair of catalogue frequencies."""

    THEURGIC = "theurgic"
    HEALING = "healing"
    MEDITATION = "meditation"
    COSMIC = "cosmic"
    FOCUS = "focus"
    CREATIVITY = "creativity"


class GeometryPattern(StrEnum):
    """Select one of the six public shape identifiers."""

    THIRTEEN_FOLD = "thirteen_fold"
    FLOWER_OF_LIFE = "flower_of_life"
    METATRON_CUBE = "metatron_cube"
    TORUS = "torus"
    MERKABA = "merkaba"
    SRI_YANTRA = "sri_yantra"


MODE_FREQUENCIES: dict[SacredGeometryMode, dict[str, float]] = {
    SacredGeometryMode.THEURGIC: {"base": 7.83, "harmonic": 14.3},
    SacredGeometryMode.HEALING: {"base": 528.0, "harmonic": 432.0},
    SacredGeometryMode.MEDITATION: {"base": 4.0, "harmonic": 7.83},
    SacredGeometryMode.COSMIC: {"base": 136.1, "harmonic": 272.2},
    SacredGeometryMode.FOCUS: {"base": 14.0, "harmonic": 18.0},
    SacredGeometryMode.CREATIVITY: {"base": 10.0, "harmonic": 12.0},
}

CARRIER_BAND_HZ = (100.0, 1000.0)
"""Octave band every mode's carriers are transposed into.

It is the cosmic-octave band of :func:`fluctara.cosmic.cgp.planetary_frequency_hz`: a frequency is
doubled or halved by whole octaves until it lies in [100 Hz, 1000 Hz], the convention of Hans
Cousto (*The Cosmic Octave*, 1978) the modes' tones come from (for example, 136.1 Hz). The band
also lies where binaural beats are heard (carriers below about 1 kHz; Licklider et al., 1950;
Perrott & Nelson, 1969).
"""

BEAT_CEILING_HZ = 20.0
"""A base below this is an entrainment rate, delivered as a binaural beat, not as a tone."""

AUDIBLE_RANGE_HZ = (20.0, 20_000.0)
"""Band the mixer and binaural generator accept as audible carriers."""


@dataclass(frozen=True)
class ModeSignal:
    """What a mode sounds like: audible carriers and, for a sub-audio base, its binaural beat."""

    carriers_hz: tuple[float, ...]
    beat_hz: float | None

    def __post_init__(self) -> None:
        """Reject an inaudible carrier before either audio renderer uses the signal."""
        low, high = AUDIBLE_RANGE_HZ
        for carrier in self.carriers_hz:
            if not low <= carrier <= high:
                raise ValueError(f"Signal carrier {carrier} Hz is outside {low}-{high} Hz")


def octave_carrier_hz(frequency_hz: float) -> float:
    """Transpose ``frequency_hz`` by whole octaves into :data:`CARRIER_BAND_HZ`.

    Parameters
    ----------
    frequency_hz : float
        Source frequency to shift by octaves into the audible range.

    Returns
    -------
    float
        Octave-shifted frequency in hertz.

    Raises
    ------
    ValueError
        If ``frequency_hz`` is not a positive finite number.
    """
    if not (math.isfinite(frequency_hz) and frequency_hz > 0.0):
        raise ValueError("frequency_hz must be a positive finite number")
    low, high = CARRIER_BAND_HZ
    carrier = frequency_hz
    while carrier < low:
        carrier *= 2.0
    while carrier > high:
        carrier /= 2.0
    return carrier


def mode_signal(mode: SacredGeometryMode) -> ModeSignal:
    """Return the one carrier rule for every mode.

    A base below :data:`BEAT_CEILING_HZ` stays the beat, on a carrier that is the base raised by
    octaves into :data:`CARRIER_BAND_HZ`. A base that is already a tone is mixed with its harmonic,
    each transposed by octaves into the same band (both in-band tones keep their frequency). Every
    carrier is checked against :data:`AUDIBLE_RANGE_HZ`.

    Parameters
    ----------
    mode : SacredGeometryMode
        Operating mode that selects the signal pattern.

    Returns
    -------
    ModeSignal
        Signal pattern associated with the selected operating mode.

    Notes
    -----
    ``ValueError`` — If a carrier falls outside the audible range (a broken
    frequency table).
    """
    frequencies = MODE_FREQUENCIES[mode]
    base = frequencies["base"]
    if base < BEAT_CEILING_HZ:
        signal = ModeSignal((octave_carrier_hz(base),), base)
    else:
        signal = ModeSignal(
            (octave_carrier_hz(base), octave_carrier_hz(frequencies["harmonic"])), None
        )
    return signal


#: Every colour stays below the ITU-R BT.1702-3 saturated-red ratio (linear
#: ``R / (R + G + B) <= MAX_SAFE_RED_RATIO``); the former reds were moved there at
#: their own luminance.
MODE_COLORS: dict[SacredGeometryMode, dict[str, str]] = {
    SacredGeometryMode.THEURGIC: {
        "primary": "#FFD700",
        "secondary": "#E77B61",
        "accent": "#FFFFFF",
    },
    SacredGeometryMode.HEALING: {"primary": "#00FF88", "secondary": "#00BFFF", "accent": "#88FF00"},
    SacredGeometryMode.MEDITATION: {
        "primary": "#7B68EE",
        "secondary": "#9370DB",
        "accent": "#E6E6FA",
    },
    SacredGeometryMode.COSMIC: {"primary": "#191970", "secondary": "#4B0082", "accent": "#FFD700"},
    SacredGeometryMode.FOCUS: {"primary": "#D56B60", "secondary": "#E67567", "accent": "#FFD700"},
    SacredGeometryMode.CREATIVITY: {
        "primary": "#FF69B4",
        "secondary": "#DA70D6",
        "accent": "#FFB6C1",
    },
}


#: Default visual rates, folded by octaves to the 3 Hz ITU-R BT.1702-3 ceiling
#: (6 Hz pulse → 3 Hz, 10 Hz sync → 2.5 Hz), like every rate set later.
_DEFAULT_PULSE_RATE_HZ = safe_subharmonic_hz(6.0, MAX_VISUAL_FREQ)[0]
_DEFAULT_SYNC_FREQUENCY_HZ = safe_subharmonic_hz(10.0, MAX_VISUAL_FREQ)[0]


#: Epistemic class assigned to sacred-geometry patterns and symbolic modes.
SACRED_GEOMETRY_EVIDENCE_CLASS = "esoteric_tradition"

#: Fixed non-clinical disclosure attached to sacred-geometry colour and mode metadata.
SACRED_GEOMETRY_NON_CLINICAL_BOUNDARY = (
    "Symbolic sacred-geometry visual and acoustic presets for contemplative practice only. "
    "The visual target is Y = 0.18 with red ratio at most 0.72."
)


def _hex_to_u8(colour_hex: str) -> tuple[int, int, int]:
    """Parse a six-digit ``#RRGGBB`` hex string into an 8-bit sRGB tuple."""
    stripped = colour_hex.lstrip("#")
    return (int(stripped[0:2], 16), int(stripped[2:4], 16), int(stripped[4:6], 16))


def isoluminant_mode_palette(mode: SacredGeometryMode) -> dict[str, str]:
    """Project ``MODE_COLORS[mode]`` onto ITU-R BT.1702-3 isoluminant bounds.

    Every channel stop is projected onto Rec.709 relative luminance
    ``Y == ISOLUMINANT_TARGET_Y`` (``0.18``) with linear red ratio
    ``R / (R + G + B) <= MAX_SAFE_RED_RATIO`` (``0.72``).

    Parameters
    ----------
    mode : SacredGeometryMode
        Target sacred-geometry mode whose palette is projected.

    Returns
    -------
    dict[str, str]
        Mapping of ``primary``, ``secondary``, and ``accent`` to ``#RRGGBB`` strings.
    """
    projected: dict[str, str] = {}
    for role, raw_hex in MODE_COLORS[mode].items():
        r, g, b = project_isoluminant_srgb(
            _hex_to_u8(raw_hex),
            target_y=ISOLUMINANT_TARGET_Y,
            # Allow for the last half-channel step when encoding 8-bit sRGB.
            max_red_ratio=MAX_SAFE_RED_RATIO - 0.005,
        )
        projected[role] = f"#{r:02X}{g:02X}{b:02X}"
    return projected


@dataclass
class SacredGeometryState:
    """Current display parameters and the monotonic clock of an active session."""

    mode: SacredGeometryMode = SacredGeometryMode.MEDITATION
    pattern: GeometryPattern = GeometryPattern.THIRTEEN_FOLD
    coherence: float = 0.0
    field_strength: float = 0.5
    rotation_speed: float = 1.0
    pulse_rate: float = _DEFAULT_PULSE_RATE_HZ
    particle_density: float = 0.5
    active_petals: list[int] = field(default_factory=lambda: list(range(13)))
    sync_frequency: float = _DEFAULT_SYNC_FREQUENCY_HZ
    is_active: bool = False
    session_start: float = 0.0


class SacredGeometryVisualizer:
    """Maintain one account's visual parameters and session statistics."""

    def __init__(self) -> None:
        """Start with an inactive display and no readings."""
        self._lock = Lock()
        self._state = SacredGeometryState()
        self._peak_coherence = 0.0

    def reset(self) -> None:
        """Discard the active session, its peak and all display parameters."""
        with self._lock:
            self._state = SacredGeometryState()
            self._peak_coherence = 0.0

    @property
    def state(self) -> SacredGeometryState:
        """Return the latest published display state."""
        return self._state

    def configure(self, mode: str | None = None, pattern: str | None = None) -> SacredGeometryState:
        """Validate both selections before publishing either change."""
        with self._lock:
            state = self._state
            if mode is not None:
                selected = SacredGeometryMode(mode)
                rate = safe_subharmonic_hz(MODE_FREQUENCIES[selected]["base"], MAX_VISUAL_FREQ)[0]
                state = replace(state, mode=selected, sync_frequency=rate)
            if pattern is not None:
                state = replace(state, pattern=GeometryPattern(pattern))
            self._state = state
            return state

    def start_session(self) -> SacredGeometryState:
        """Start a new measurement window, discarding any previous peak."""
        with self._lock:
            self._peak_coherence = 0.0
            self._state = replace(self._state, is_active=True, session_start=time.monotonic())
            return self._state

    def stop_session(self) -> dict[str, Any]:
        """Report elapsed seconds and the highest coherence observed since start."""
        with self._lock:
            state = self._state
            elapsed = time.monotonic() - state.session_start if state.is_active else 0.0
            peak = self._peak_coherence
            self._peak_coherence = 0.0
            self._state = replace(state, is_active=False, session_start=0.0)
        return {
            "mode": state.mode.value,
            "pattern": state.pattern.value,
            "duration_s": round(elapsed, 1),
            "peak_coherence": peak,
        }

    def sync_with_entrainment(self, audio_freq: float, coherence: float = 0.0) -> dict[str, Any]:
        """Map audio entrainment frequency to sub-3 Hz visual parameters.

        Parameters
        ----------
        audio_freq : float
            Requested entrainment or carrier frequency in hertz.
        coherence : float
            Biometric or phase coherence scalar in ``[0, 1]``.

        Returns
        -------
        dict[str, Any]
            Visual sync dictionary containing ``visual_frequency``, ``clamped``,
            ``field_strength``, ``rotation_speed``, ``pulse_rate``, and
            ``particle_density``.

        Raises
        ------
        ValueError
            Coherence is outside the interval from zero to one.
        """
        if not 0.0 <= coherence <= 1.0:
            raise ValueError("Coherence must be between zero and one.")
        if _HAS_RUST:
            result: dict[str, Any] = dict(_rust_visual_sync(audio_freq, coherence))
        else:
            visual_freq, _divisor, clamped = safe_subharmonic_hz(audio_freq, MAX_VISUAL_FREQ)
            result = {
                "visual_frequency": visual_freq,
                "clamped": clamped,
                "field_strength": 0.3 + 0.7 * coherence,
                "rotation_speed": 0.5 + visual_freq / 30.0,
                "pulse_rate": visual_freq,
                "particle_density": 0.2 + 0.8 * coherence,
            }
        with self._lock:
            if self._state.is_active:
                self._peak_coherence = max(self._peak_coherence, coherence)
            self._state = replace(
                self._state,
                coherence=coherence,
                sync_frequency=result["visual_frequency"],
                field_strength=result["field_strength"],
                rotation_speed=result["rotation_speed"],
                pulse_rate=result["pulse_rate"],
                particle_density=result["particle_density"],
            )
        return result

    def activate_petals(self, indices: list[int]) -> list[int]:
        """Select valid petal indices in input order."""
        valid = [i for i in indices if 0 <= i < 13]
        with self._lock:
            self._state = replace(self._state, active_petals=valid.copy())
        return valid

    def generate_audio(self, duration_s: float, sample_rate: int = 44100) -> tuple[Any, Any]:
        """Generate the current mode's audio by :func:`mode_signal`.

        A sub-audio base is a binaural beat at the base on its octave carrier; a tone base is the
        mix of its base (0.5) and harmonic (0.3) carriers in both ears.
        """
        from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, MixerParams

        engine = AudioSynthesizer(sample_rate)
        signal = mode_signal(self._state.mode)
        if signal.beat_hz is not None:
            params = BinauralParams(carrier_hz=signal.carriers_hz[0], beat_hz=signal.beat_hz)
            return engine.binaural(params, duration_s)
        carriers = [
            {"type": "binaural", "carrier_hz": carrier, "beat_hz": 0.0, "amplitude": amplitude}
            for carrier, amplitude in zip(signal.carriers_hz, (0.5, 0.3), strict=True)
        ]
        mix = MixerParams(carriers=carriers, master_amplitude=self._state.field_strength)
        return engine.mix(mix, duration_s)

    def calculate_geometry(self, pattern: str | None = None) -> dict[str, Any]:
        """Return the requested shape or use the configured pattern."""
        p = GeometryPattern(pattern) if pattern is not None else self._state.pattern
        if p == GeometryPattern.THIRTEEN_FOLD:
            return self._calc_thirteen_fold()
        if p == GeometryPattern.FLOWER_OF_LIFE:
            return self._calc_flower_of_life()
        if p == GeometryPattern.TORUS:
            return self._calc_torus()
        if p == GeometryPattern.METATRON_CUBE:
            return self._calc_metatron_cube()
        if p == GeometryPattern.MERKABA:
            return self._calc_merkaba()
        return self._calc_sri_yantra()

    def _calc_thirteen_fold(self) -> dict[str, Any]:
        """Place thirteen evenly spaced points on a unit circle."""
        if _HAS_RUST:
            pts = _rust_thirteen_fold()
            points = [{"x": x, "y": y, "petal": i} for i, (x, y) in enumerate(pts)]
            return {"pattern": "thirteen_fold", "points": points, "symmetry": 13}
        points = []
        for i in range(13):
            angle = i * THIRTEEN_FOLD_ANGLE
            points.append({"x": math.cos(angle), "y": math.sin(angle), "petal": i})
        return {"pattern": "thirteen_fold", "points": points, "symmetry": 13}

    def _calc_flower_of_life(self) -> dict[str, Any]:
        """Surround one unit circle with six neighbours."""
        if _HAS_RUST:
            pts = _rust_flower_of_life()  # Vec<(cx, cy, r)>
            circles = [{"cx": cx, "cy": cy, "r": r} for cx, cy, r in pts]
            return {"pattern": "flower_of_life", "circles": circles, "symmetry": 6}
        circles = [{"cx": 0.0, "cy": 0.0, "r": 1.0}]
        for i in range(6):
            angle = i * math.pi / 3
            circles.append({"cx": math.cos(angle), "cy": math.sin(angle), "r": 1.0})
        return {"pattern": "flower_of_life", "circles": circles, "symmetry": 6}

    def _calc_torus(self) -> dict[str, Any]:
        """Sample the torus on a 36 by 18 grid."""
        if _HAS_RUST:
            pts = _rust_torus(36, 18)  # (n_major, n_minor)
            points = [{"x": x, "y": y, "z": z} for x, y, z in pts]
            return {"pattern": "torus", "points": points, "major_r": 2.0, "minor_r": 1.0}
        points = []
        for i in range(36):
            theta = i * math.pi / 18
            for j in range(18):
                phi_angle = j * math.pi / 9
                r = 2.0 + math.cos(phi_angle)
                points.append(
                    {
                        "x": r * math.cos(theta),
                        "y": r * math.sin(theta),
                        "z": math.sin(phi_angle),
                    }
                )
        return {"pattern": "torus", "points": points, "major_r": 2.0, "minor_r": 1.0}

    def _calc_metatron_cube(self) -> dict[str, Any]:
        """Build two concentric hexagons around a central vertex."""
        if _HAS_RUST:
            pts = _rust_metatron_cube()
            verts = [{"x": x, "y": y} for x, y in pts]
            return {"pattern": "metatron_cube", "vertices": verts, "symmetry": 6}
        verts = [{"x": 0.0, "y": 0.0}]
        for ring, r in [(6, 1.0), (6, 2.0)]:
            for i in range(ring):
                angle = i * 2 * math.pi / ring
                verts.append({"x": r * math.cos(angle), "y": r * math.sin(angle)})
        return {"pattern": "metatron_cube", "vertices": verts, "symmetry": 6}

    def _calc_merkaba(self) -> dict[str, Any]:
        """Return opposed unit triangles in the display plane."""
        s = 1.0
        up_tri = [
            {"x": 0, "y": s, "z": 0},
            {"x": s * 0.866, "y": -s * 0.5, "z": 0},
            {"x": -s * 0.866, "y": -s * 0.5, "z": 0},
        ]
        down_tri = [{"x": -v["x"], "y": -v["y"], "z": v["z"]} for v in up_tri]
        return {"pattern": "merkaba", "up_triangle": up_tri, "down_triangle": down_tri}

    def _calc_sri_yantra(self) -> dict[str, Any]:
        """Alternate the direction of nine shrinking triangles."""
        triangles = []
        for i in range(9):
            angle = i * 2 * math.pi / 9
            r = 1.0 - i * 0.08
            direction = "up" if i % 2 == 0 else "down"
            triangles.append({"center_angle": angle, "radius": r, "direction": direction})
        return {"pattern": "sri_yantra", "triangles": triangles, "symmetry": 9}
