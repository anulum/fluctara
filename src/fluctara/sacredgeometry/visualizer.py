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
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fluctara.visualization.photosensitivity import (
    MAXIMUM_GENERAL_FLASH_HZ,
    safe_subharmonic_hz,
)

try:
    from fluctara_engine import py_flower_of_life as _rust_flower_of_life
    from fluctara_engine import py_metatron_cube as _rust_metatron_cube
    from fluctara_engine import py_thirteen_fold as _rust_thirteen_fold
    from fluctara_engine import py_torus as _rust_torus
    from fluctara_engine import py_visual_sync as _rust_visual_sync

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

PHI = 1.6180339887498949
THIRTEEN_FOLD_ANGLE = 2 * math.pi / 13
MAX_VISUAL_FREQ = MAXIMUM_GENERAL_FLASH_HZ  # 3.0 Hz ITU-R BT.1702-3 Guideline 1 ceiling


class SacredGeometryMode(StrEnum):
    THEURGIC = "theurgic"
    HEALING = "healing"
    MEDITATION = "meditation"
    COSMIC = "cosmic"
    FOCUS = "focus"
    CREATIVITY = "creativity"


class GeometryPattern(StrEnum):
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

MODE_COLORS: dict[SacredGeometryMode, dict[str, str]] = {
    SacredGeometryMode.THEURGIC: {
        "primary": "#FFD700",
        "secondary": "#FF6B35",
        "accent": "#FFFFFF",
    },
    SacredGeometryMode.HEALING: {"primary": "#00FF88", "secondary": "#00BFFF", "accent": "#88FF00"},
    SacredGeometryMode.MEDITATION: {
        "primary": "#7B68EE",
        "secondary": "#9370DB",
        "accent": "#E6E6FA",
    },
    SacredGeometryMode.COSMIC: {"primary": "#191970", "secondary": "#4B0082", "accent": "#FFD700"},
    SacredGeometryMode.FOCUS: {"primary": "#FF4500", "secondary": "#FF6347", "accent": "#FFD700"},
    SacredGeometryMode.CREATIVITY: {
        "primary": "#FF69B4",
        "secondary": "#DA70D6",
        "accent": "#FFB6C1",
    },
}


@dataclass
class SacredGeometryState:
    mode: SacredGeometryMode = SacredGeometryMode.MEDITATION
    pattern: GeometryPattern = GeometryPattern.THIRTEEN_FOLD
    coherence: float = 0.0
    field_strength: float = 0.5
    rotation_speed: float = 1.0
    pulse_rate: float = 6.0
    particle_density: float = 0.5
    active_petals: list[int] = field(default_factory=lambda: list(range(13)))
    sync_frequency: float = 10.0
    is_active: bool = False
    session_start: float = 0.0


class SacredGeometryVisualizer:
    def __init__(self) -> None:
        self._state = SacredGeometryState()

    @property
    def state(self) -> SacredGeometryState:
        return self._state

    def configure(self, mode: str | None = None, pattern: str | None = None) -> SacredGeometryState:
        if mode is not None:
            self._state.mode = SacredGeometryMode(mode)
            freqs = MODE_FREQUENCIES[self._state.mode]
            self._state.sync_frequency = freqs["base"]
        if pattern is not None:
            self._state.pattern = GeometryPattern(pattern)
        return self._state

    def start_session(self) -> SacredGeometryState:
        self._state.is_active = True
        self._state.session_start = time.monotonic()
        return self._state

    def stop_session(self) -> dict[str, Any]:
        elapsed = time.monotonic() - self._state.session_start if self._state.session_start else 0
        summary = {
            "mode": self._state.mode.value,
            "pattern": self._state.pattern.value,
            "duration_s": round(elapsed, 1),
            "peak_coherence": self._state.coherence,
        }
        self._state.is_active = False
        self._state.session_start = 0.0
        return summary

    def sync_with_entrainment(self, audio_freq: float, coherence: float = 0.0) -> dict[str, Any]:
        """Map audio entrainment frequency to sub-3 Hz visual parameters.

        Parameters
        ----------
        audio_freq
            Requested entrainment or carrier frequency in hertz.
        coherence
            Biometric or phase coherence scalar in ``[0, 1]``.

        Returns
        -------
        dict[str, Any]
            Visual sync dictionary containing ``visual_frequency``, ``clamped``,
            ``field_strength``, ``rotation_speed``, ``pulse_rate``, and
            ``particle_density``.
        """
        if _HAS_RUST:
            result = _rust_visual_sync(audio_freq, coherence)
            self._state.sync_frequency = result["visual_frequency"]
            self._state.coherence = coherence
            self._state.field_strength = result["field_strength"]
            self._state.rotation_speed = result["rotation_speed"]
            self._state.pulse_rate = result["pulse_rate"]
            self._state.particle_density = result["particle_density"]
            return dict(result)
        visual_freq, _divisor, clamped = safe_subharmonic_hz(audio_freq, MAX_VISUAL_FREQ)
        self._state.sync_frequency = visual_freq
        self._state.coherence = coherence
        self._state.field_strength = 0.3 + 0.7 * coherence
        self._state.rotation_speed = 0.5 + visual_freq / 30.0
        self._state.pulse_rate = visual_freq
        self._state.particle_density = 0.2 + 0.8 * coherence
        return {
            "visual_frequency": visual_freq,
            "clamped": clamped,
            "field_strength": self._state.field_strength,
            "rotation_speed": self._state.rotation_speed,
            "pulse_rate": self._state.pulse_rate,
            "particle_density": self._state.particle_density,
        }

    def activate_petals(self, indices: list[int]) -> list[int]:
        valid = [i for i in indices if 0 <= i < 13]
        self._state.active_petals = valid
        return valid

    def generate_audio(self, duration_s: float, sample_rate: int = 44100) -> tuple[Any, Any]:
        """Generate mode-specific sacred geometry audio."""
        from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, MixerParams

        engine = AudioSynthesizer(sample_rate)
        mode = self._state.mode
        freqs = MODE_FREQUENCIES[mode]
        base = freqs["base"]
        harmonic = freqs["harmonic"]

        if mode in [
            SacredGeometryMode.THEURGIC,
            SacredGeometryMode.MEDITATION,
            SacredGeometryMode.CREATIVITY,
        ]:
            # Use binaural for these
            p = BinauralParams(
                carrier_hz=base * 20 if base < 20 else base, beat_hz=base if base < 20 else 10.0
            )
            return engine.binaural(p, duration_s)
        else:
            # Use multi-carrier for others
            carriers = [
                {
                    "type": "binaural",
                    "carrier_hz": base,
                    "beat_hz": 0.0,
                    "amplitude": 0.5,
                },
                {
                    "type": "binaural",
                    "carrier_hz": harmonic,
                    "beat_hz": 0.0,
                    "amplitude": 0.3,
                },
            ]
            params = MixerParams(carriers=carriers, master_amplitude=self._state.field_strength)
            return engine.mix(params, duration_s)

    def calculate_geometry(self, pattern: str | None = None) -> dict[str, Any]:
        p = GeometryPattern(pattern) if pattern else self._state.pattern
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
        s = 1.0
        up_tri = [
            {"x": 0, "y": s, "z": 0},
            {"x": s * 0.866, "y": -s * 0.5, "z": 0},
            {"x": -s * 0.866, "y": -s * 0.5, "z": 0},
        ]
        down_tri = [{"x": -v["x"], "y": -v["y"], "z": v["z"]} for v in up_tri]
        return {"pattern": "merkaba", "up_triangle": up_tri, "down_triangle": down_tri}

    def _calc_sri_yantra(self) -> dict[str, Any]:
        triangles = []
        for i in range(9):
            angle = i * 2 * math.pi / 9
            r = 1.0 - i * 0.08
            direction = "up" if i % 2 == 0 else "down"
            triangles.append({"center_angle": angle, "radius": r, "direction": direction})
        return {"pattern": "sri_yantra", "triangles": triangles, "symmetry": 9}
