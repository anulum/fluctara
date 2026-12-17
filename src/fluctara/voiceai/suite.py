# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice AI Suite
"""Voice AI suite: voice biomarkers, generative soundscapes, digital twin.

Per-user state is persistent: the suite composes
:class:`~fluctara.db.persistent.PersistentEngineMixin` (engine ``"voiceai"``).
Each user's biomarker history is stored as a single append-ordered
``biomarkers`` entity keyed by the user id (one entity, not row-per-result, so
the ``[-limit:]`` history read keeps chronological order — a
``created_at``-ordered listing would not); the digital twin is a single
``twin`` entity keyed by the user id. Both are appended/upserted through the
mixin's atomic ``_mutate`` and are inherently owner-scoped (keyed by owner).
With ``db=None`` the in-memory fallback applies (tests/CLI). Soundscape
generation and the soundscape-type catalogue are stateless.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.voiceai import acoustics

_RustVoiceDispersionFn = Callable[
    [list[float], float], tuple[float | None, float, float, float, float]
]
_rust_analyze_voice_with_dispersion: _RustVoiceDispersionFn | None = None

if TYPE_CHECKING:
    from fluctara_engine import (
        py_generate_soundscape as _rust_generate_soundscape,
    )
else:
    try:
        from fluctara_engine import (
            py_generate_soundscape as _rust_generate_soundscape,
        )
    except ImportError:
        _rust_generate_soundscape = None

# Older engine wheels lack the dispersion analysis; the voice path falls back to Python then.
try:
    from fluctara_engine import (
        py_analyze_voice_with_dispersion as _imported_rust_voice_dispersion,
    )

    _rust_analyze_voice_with_dispersion = _imported_rust_voice_dispersion
except ImportError:
    _rust_analyze_voice_with_dispersion = None

_HAS_RUST = _rust_generate_soundscape is not None


class SoundscapeType(StrEnum):
    """Supported procedural ambient soundscape presets."""

    RAIN = "rain"
    OCEAN = "ocean"
    FOREST = "forest"
    WIND = "wind"
    FIREPLACE = "fireplace"
    SINGING_BOWLS = "singing_bowls"
    DRONE = "drone"
    CUSTOM = "custom"


class BiomarkerType(StrEnum):
    """Named acoustic biomarker metrics extracted from voice buffers."""

    PITCH_MEAN = "pitch_mean"
    PITCH_VAR = "pitch_variability"
    JITTER = "jitter"
    SHIMMER = "shimmer"
    HNR = "hnr"  # harmonic-to-noise ratio
    SPEAKING_RATE = "speaking_rate"
    PAUSE_RATIO = "pause_ratio"


@dataclass
class VoiceBiomarkerResult:
    """Measured acoustic voice biomarkers and derived state indicators for one recording."""

    analysis_id: str
    pitch_mean_hz: float = 0.0
    pitch_std_hz: float = 0.0
    jitter_pct: float = 0.0
    shimmer_pct: float = 0.0
    hnr_db: float = 0.0
    speaking_rate_sps: float = 0.0  # syllables per second
    pause_ratio: float = 0.0
    stress_indicator: float = 0.0  # 0-1
    fatigue_indicator: float = 0.0  # 0-1
    mood_estimate: str = "neutral"
    analyzed_at: str = ""


@dataclass
class SoundscapeConfig:
    """Configuration for procedural soundscape synthesis previews."""

    soundscape_type: str = "rain"
    intensity: float = 0.5
    variation: float = 0.3
    binaural_hz: float | None = None
    duration_minutes: int = 30
    layers: list[str] = field(default_factory=list)


@dataclass
class DigitalTwinState:
    """Per-user digital-twin wellness state and current protocol recommendation."""

    user_id: str
    stress_level: float = 0.5
    energy_level: float = 0.5
    focus_level: float = 0.5
    sleep_quality: float = 0.5
    coherence: float = 0.5
    recommended_protocol: str = "instant_calm"
    last_updated: str = ""


class VoiceAI(PersistentEngineMixin):
    """Persistent voice biomarker analyser, soundscape previewer, and digital twin.

    Rows describe a person's body or mind and are sealed at rest when a PHI key
    is configured.
    """

    _engine_name = "voiceai"
    _seal_at_rest = True

    def __init__(self, sample_rate: int = 44100, db: Session | None = None) -> None:
        """Initialise the VoiceAI suite with a nominal sample rate and optional DB session."""
        self._init_persistent(db)
        self._sr = sample_rate

    def _record_biomarker(self, user_id: str, result: VoiceBiomarkerResult) -> VoiceBiomarkerResult:
        """Atomically append a biomarker result to the user's history."""

        def _apply(state: dict[str, Any]) -> dict[str, Any]:
            state["results"].append(asdict(result))
            return state

        self._mutate(
            "biomarkers",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: {"results": []},
        )
        return result

    def analyze_voice(
        self, audio_samples: list[float] | None = None, user_id: str = "anon"
    ) -> VoiceBiomarkerResult:
        """Analyze real voice biomarkers from a raw audio buffer.

        Pitch, voiced pitch dispersion (``pitch_std_hz`` across voiced YIN
        frames), jitter, shimmer, and HNR are measured in a single pass by the
        compiled Rust extension (``py_analyze_voice_with_dispersion``: YIN
        55–600 Hz, Boersma HNR, cycle-locked jitter/shimmer) when available.
        When the extension is absent or an older compiled wheel lacks
        ``py_analyze_voice_with_dispersion``, all five metrics fall back in a
        single pass to the matching NumPy/SciPy floor in ``acoustics`` so
        voiced pitch dispersion and algorithm parity stay genuinely measured
        rather than zeroed. Pause ratio and speaking rate are measured from
        the amplitude envelope via ``acoustics``. Input too short to contain a
        pitch period yields zeros (an honest "no measurement"), never invented
        values.
        """
        aid = uuid.uuid4().hex[:12]
        if not audio_samples or len(audio_samples) <= 100:
            result = VoiceBiomarkerResult(
                analysis_id=aid,
                mood_estimate="neutral",
                analyzed_at=datetime.now(UTC).isoformat(),
            )
            return self._record_biomarker(user_id, result)

        arr = np.asarray(audio_samples, dtype=np.float64)
        rms = float(np.sqrt(np.mean(arr**2)))
        zcr = float(np.mean(np.abs(np.diff(np.sign(arr)))) / 2)

        # Envelope-derived measures (pause ratio and speaking rate).
        pause = acoustics.pause_ratio(arr, float(self._sr))
        rate = acoustics.speaking_rate_sps(arr, float(self._sr))

        if _HAS_RUST and _rust_analyze_voice_with_dispersion is not None:
            # Single-pass compiled path: zero duplicate Python YIN / HNR / cycle work.
            pitch_hz, pitch_std_val, jitter_rel, shimmer_rel, hnr_val = (
                _rust_analyze_voice_with_dispersion(audio_samples, float(self._sr))
            )
            pitch_mean = float(pitch_hz) if pitch_hz is not None else 0.0
            pitch_std = float(pitch_std_val) if pitch_hz is not None else 0.0
            jitter_pct = round(jitter_rel * 100, 2)
            shimmer_pct = round(shimmer_rel * 100, 2)
            hnr_db = round(hnr_val, 1)
        else:
            # Single-pass NumPy/SciPy floor: used when Rust is absent or when an
            # older compiled wheel lacks py_analyze_voice_with_dispersion so
            # pitch_std_hz and YIN/Boersma parity stay genuinely measured.
            ac = acoustics.analyze(arr, float(self._sr))
            pitch_mean = ac.pitch_hz
            pitch_std = ac.pitch_std_hz
            jitter_pct = round(ac.jitter_rel * 100, 2)
            shimmer_pct = round(ac.shimmer_rel * 100, 2)
            hnr_db = round(ac.hnr_db, 1)

        # Perturbation of a non-existent fundamental is undefined: when no voiced
        # pitch is found (silence / noise / non-speech), report zero voice
        # biomarkers rather than a meaningless large jitter/shimmer.
        if pitch_mean <= 0.0:
            pitch_mean = pitch_std = jitter_pct = shimmer_pct = hnr_db = 0.0

        result = VoiceBiomarkerResult(
            analysis_id=aid,
            pitch_mean_hz=round(pitch_mean, 1),
            pitch_std_hz=round(pitch_std, 1),
            jitter_pct=jitter_pct,
            shimmer_pct=shimmer_pct,
            hnr_db=hnr_db,
            speaking_rate_sps=rate,
            pause_ratio=pause,
            stress_indicator=round(min(1.0, zcr * 2), 2),
            fatigue_indicator=round(min(1.0, max(0, 1 - rms * 5)), 2),
            mood_estimate="stressed" if zcr > 0.3 else "relaxed" if zcr < 0.15 else "neutral",
            analyzed_at=datetime.now(UTC).isoformat(),
        )
        return self._record_biomarker(user_id, result)

    def get_biomarker_history(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Return copies of ``user_id``'s most recent voice biomarker records."""
        state = self._load("biomarkers", user_id)
        results: list[dict[str, Any]] = state["results"] if state else []
        return [dict(b) for b in results[-limit:]]

    def generate_soundscape(self, config: SoundscapeConfig | None = None) -> dict[str, Any]:
        """Synthesise a 10-second preview soundscape and return summary metrics."""
        cfg = config or SoundscapeConfig()
        if _HAS_RUST:
            samples, rms = _rust_generate_soundscape(
                cfg.soundscape_type, self._sr, 10.0, cfg.intensity, 42
            )
            return {
                "soundscape_type": cfg.soundscape_type,
                "duration_minutes": cfg.duration_minutes,
                "preview_samples": len(samples),
                "rms": rms,
                "binaural_hz": cfg.binaural_hz,
            }
        n = int(self._sr * 10)  # 10-second preview
        base = np.random.randn(n) * cfg.intensity

        if cfg.soundscape_type in ("rain", "ocean"):
            fft = np.fft.rfft(base)
            freqs = np.fft.rfftfreq(n, 1.0 / self._sr)
            freqs[0] = 1.0
            fft /= np.sqrt(freqs)
            base = np.fft.irfft(fft, n)
        elif cfg.soundscape_type == "drone":
            t = np.linspace(0, 10, n)
            base = (
                cfg.intensity * np.sin(2 * np.pi * 60 * t) * (1 + 0.3 * np.sin(2 * np.pi * 0.1 * t))
            )

        base *= cfg.intensity / (np.max(np.abs(base)) + 1e-12)

        return {
            "soundscape_type": cfg.soundscape_type,
            "duration_minutes": cfg.duration_minutes,
            "preview_samples": n,
            "rms": float(np.sqrt(np.mean(base**2))),
            "binaural_hz": cfg.binaural_hz,
        }

    def get_soundscape_types(self) -> list[dict[str, Any]]:
        """Return all available soundscape presets with short descriptions."""
        descriptions = {
            "rain": "Gentle to heavy rainfall with thunder options",
            "ocean": "Waves, surf, underwater ambience",
            "forest": "Birds, wind through trees, stream",
            "wind": "Sustained wind with gusts",
            "fireplace": "Crackling fire with warmth",
            "singing_bowls": "Tibetan/crystal singing bowls",
            "drone": "Sustained harmonic drone",
            "custom": "User-defined layered soundscape",
        }
        return [
            {"type": t.value, "description": descriptions.get(t.value, "")} for t in SoundscapeType
        ]

    # --- Digital Twin ---

    def update_twin(
        self,
        user_id: str,
        stress: float | None = None,
        energy: float | None = None,
        focus: float | None = None,
        sleep_quality: float | None = None,
        coherence: float | None = None,
    ) -> DigitalTwinState:
        """Clamp and persist supplied digital-twin dimensions and refresh the recommendation."""

        def _apply(state: dict[str, Any]) -> dict[str, Any]:
            twin = DigitalTwinState(**state)
            if stress is not None:
                twin.stress_level = max(0, min(1, stress))
            if energy is not None:
                twin.energy_level = max(0, min(1, energy))
            if focus is not None:
                twin.focus_level = max(0, min(1, focus))
            if sleep_quality is not None:
                twin.sleep_quality = max(0, min(1, sleep_quality))
            if coherence is not None:
                twin.coherence = max(0, min(1, coherence))
            twin.recommended_protocol = self._recommend_from_twin(twin)
            twin.last_updated = datetime.now(UTC).isoformat()
            return asdict(twin)

        updated = self._mutate(
            "twin",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: asdict(DigitalTwinState(user_id=user_id)),
        )
        assert updated is not None  # create_default guarantees a persisted state
        return DigitalTwinState(**updated)

    def get_twin(self, user_id: str) -> dict[str, Any] | None:
        """Return a copy of ``user_id``'s stored digital-twin state, or ``None``."""
        state = self._load("twin", user_id)
        return dict(state) if state else None

    def delete_twin(self, user_id: str) -> bool:
        """Delete ``user_id``'s stored digital-twin state; returns ``True`` if removed."""
        return self._delete("twin", user_id)

    def _recommend_from_twin(self, twin: DigitalTwinState) -> str:
        if twin.stress_level > 0.7:
            return "relax-stress-001"
        if twin.sleep_quality < 0.3:
            return "sleep-deep-delta-001"
        if twin.focus_level < 0.4:
            return "focus-deep-work-001"
        if twin.energy_level < 0.3:
            return "energy-morning-001"
        return "meditation-theta-001"


def forget_voice_biomarkers(user_id: str, db: Session) -> int:
    """Delete ``user_id``'s voice biomarker history; returns 1 when there was one, else 0.

    The history holds the pitch, jitter, shimmer, harmonics-to-noise ratio, speaking rate,
    pause ratio and the stress, fatigue and mood estimates of every analysed recording. The
    ``PUR-BIOMETRIC`` withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`.
    """
    return int(VoiceAI(db=db)._delete("biomarkers", user_id))
