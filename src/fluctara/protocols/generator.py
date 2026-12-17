# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocol Generator
"""Clinical protocol generator: 40Hz Gamma, Vagus Nerve, HRV Coherence, Tinnitus audio."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from fluctara_engine import RustBinauralGenerator, RustIsochronicGenerator
else:
    try:
        from fluctara_engine import RustBinauralGenerator, RustIsochronicGenerator
    except ImportError:
        RustBinauralGenerator = None
        RustIsochronicGenerator = None

_HAS_RUST = RustBinauralGenerator is not None


class GammaProtocolType(StrEnum):
    """Delivery of a 40 Hz gamma protocol: audio only, audio with visual, or multimodal."""

    AUDIO_ONLY = "audio_only"
    AUDIO_VISUAL = "audio_visual"
    MULTIMODAL = "multimodal"


class VagusMode(StrEnum):
    """Named modes of the vagus audio protocol; the mode is reported, not used in synthesis."""

    SSP_INSPIRED = "ssp_inspired"
    LOW_FREQUENCY = "low_frequency"
    ANTI_STRESS = "anti_stress"
    ANTI_INFLAMMATORY = "anti_inflammatory"


class TinnitusProtocol(StrEnum):
    """Tinnitus protocols; notched music and masking add their parameters to the metadata.

    ``neuromodulation`` is not offered (:mod:`fluctara.protocols.tinnitus_modes`), so the
    catalogue does not list it.
    """

    NOTCHED_MUSIC = "notched_music"
    RESIDUAL_INHIBITION = "residual_inhibition"
    MASKING = "masking"


class CoherenceLevel(StrEnum):
    """Coarse coherence levels."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class GammaConfig:
    """Settings of a gamma stimulus.

    ``generate_gamma`` reads the frequency, the carrier, the modulation depth,
    ``include_binaural`` and the ramp (the ramp and depth only on the NumPy path);
    ``include_isochronic`` and the session duration are not read.
    """

    frequency: float = 40.0  # Hz — Iaccarino et al., Nature 2016
    carrier_frequency: float = 250.0
    modulation_depth: float = 0.8
    include_binaural: bool = True
    include_isochronic: bool = True
    session_duration_minutes: int = 60  # MIT protocol
    ramp_seconds: float = 30.0


@dataclass
class VagusConfig:
    """Settings of the vagus audio stimulus.

    ``generate_vagus`` uses the centre of ``frequency_range`` as the carrier, ``modulation_rate``
    and ``intensity``; ``base_frequency`` and the session duration are not read.
    """

    mode: VagusMode = VagusMode.SSP_INSPIRED
    base_frequency: float = 20.0
    frequency_range: tuple[float, float] = (250.0, 1000.0)
    modulation_rate: float = 0.1
    session_duration_minutes: int = 30
    intensity: float = 0.7


@dataclass
class HRVConfig:
    """Settings of the HRV breathing guide: the breathing rate paces it, the target is reported."""

    target_frequency: float = 0.1  # Hz — optimal coherence
    breathing_rate: float = 6.0  # breaths/min
    adaptive_difficulty: bool = True
    session_duration_minutes: int = 20


@dataclass
class TinnitusConfig:
    """Settings of a tinnitus protocol: its frequency and, by protocol, notch or masking."""

    protocol: TinnitusProtocol = TinnitusProtocol.NOTCHED_MUSIC
    tinnitus_frequency: float = 4000.0
    notch_width: float = 500.0
    masking_level: float = 0.3
    session_duration_minutes: int = 30


@dataclass
class ProtocolSession:
    """A protocol session kept in memory: identity, configuration, ISO timestamps and scores."""

    session_id: str
    protocol_type: str
    config: dict[str, Any]
    started_at: str
    ended_at: str | None = None
    entrainment_strength: float = 0.0
    compliance_score: float = 0.0
    coherence_avg: float = 0.0
    coherence_peak: float = 0.0
    notes: str = ""


GAMMA_FREQ = 40.0  # Hz — critical frequency, MIT Picower Institute


class ClinicalProtocolGenerator:
    """Computes clinical protocol stimuli and keeps protocol sessions in memory.

    The gamma, vagus and HRV methods synthesise through the native generators when the Rust
    engine is built, otherwise through NumPy, and return metadata of the result (sample count,
    channels, peaks), not the audio; the tinnitus method returns the protocol's parameters.
    """

    def __init__(self, sample_rate: int = 44100):
        """Prepare a generator at ``sample_rate`` Hz, with native generators when available."""
        self._sr = sample_rate
        self._sessions: dict[str, ProtocolSession] = {}
        self._rust_binaural = RustBinauralGenerator(sample_rate) if _HAS_RUST else None
        self._rust_isochronic = RustIsochronicGenerator(sample_rate) if _HAS_RUST else None

    def generate_gamma(
        self, duration_s: float, config: GammaConfig | None = None
    ) -> dict[str, Any]:
        """Synthesise ``duration_s`` seconds of the gamma stimulus and return its metadata.

        The stimulus is modulated at ``config.frequency`` (40 Hz by default), which the result
        names as ``frequency_hz``. Raises ``ValueError`` when that frequency is not a finite
        positive number.
        """
        cfg = config or GammaConfig()
        frequency = float(cfg.frequency)
        if not math.isfinite(frequency) or frequency <= 0.0:
            raise ValueError(f"gamma frequency must be finite and positive, got {cfg.frequency!r}")
        n_samples = int(self._sr * duration_s)
        result: dict[str, Any] = {
            "samples": n_samples,
            "duration_s": duration_s,
            "frequency_hz": frequency,
            "channels": 1,
            "rust_accelerated": self._rust_binaural is not None,
        }

        if self._rust_binaural is not None and cfg.include_binaural:
            # Rust path: binaural carrier at carrier_freq with gamma beat
            left, right = self._rust_binaural.generate(
                cfg.carrier_frequency,
                frequency,
                0.8,
                0.0,
                n_samples,
            )
            peak_l = max(abs(v) for v in left) if left else 0.0
            peak_r = max(abs(v) for v in right) if right else 0.0
            result["channels"] = 2
            result["peak_l"] = float(peak_l)
            result["peak_r"] = float(peak_r)
        elif self._rust_isochronic is not None:
            # Rust isochronic path for mono
            samples = self._rust_isochronic.generate(
                cfg.carrier_frequency,
                frequency,
                0.8,
                0.5,
                64,
                n_samples,
            )
            result["peak"] = float(max(abs(v) for v in samples)) if samples else 0.0
        else:
            # NumPy fallback
            t = np.linspace(0, duration_s, n_samples)
            carrier = np.sin(2 * np.pi * cfg.carrier_frequency * t)
            modulation = 0.5 * (1 + cfg.modulation_depth * np.sin(2 * np.pi * frequency * t))
            audio = carrier * modulation
            envelope = self._envelope(n_samples, cfg.ramp_seconds)
            if cfg.include_binaural:
                left_np = 0.5 * audio + 0.3 * np.sin(2 * np.pi * cfg.carrier_frequency * t)
                right_np = 0.5 * audio + 0.3 * np.sin(
                    2 * np.pi * (cfg.carrier_frequency + frequency) * t
                )
                result["channels"] = 2
                result["peak_l"] = float(np.max(np.abs(left_np * envelope)))
                result["peak_r"] = float(np.max(np.abs(right_np * envelope)))
            else:
                result["peak"] = float(np.max(np.abs(audio * envelope)))

        return result

    def generate_vagus(
        self, duration_s: float, config: VagusConfig | None = None
    ) -> dict[str, Any]:
        """Synthesise ``duration_s`` seconds of the vagus stimulus and return its metadata."""
        cfg = config or VagusConfig()
        n_samples = int(self._sr * duration_s)
        low, high = cfg.frequency_range
        center = (low + high) / 2

        if self._rust_binaural is not None:
            # Rust path: use binaural generator with vagus modulation rate
            left, right = self._rust_binaural.generate(
                center,
                cfg.modulation_rate,
                float(cfg.intensity),
                0.0,
                n_samples,
            )
            peak = max(abs(v) for v in left) if left else 0.0
        else:
            # NumPy fallback
            t = np.linspace(0, duration_s, n_samples)
            carrier = np.sin(2 * np.pi * center * t)
            mod = cfg.intensity * (0.5 + 0.5 * np.sin(2 * np.pi * cfg.modulation_rate * t))
            peak = float(np.max(np.abs(carrier * mod)))

        return {
            "samples": n_samples,
            "duration_s": duration_s,
            "mode": cfg.mode.value,
            "peak": float(peak),
            "rust_accelerated": self._rust_binaural is not None,
        }

    def generate_hrv_guide(
        self, duration_s: float, config: HRVConfig | None = None
    ) -> dict[str, Any]:
        """Synthesise ``duration_s`` s of a tone pulsing at the breathing rate; return metadata."""
        cfg = config or HRVConfig()
        n_samples = int(self._sr * duration_s)
        breath_hz = cfg.breathing_rate / 60.0

        if self._rust_isochronic is not None:
            # Rust path: isochronic tone at breathing rate
            samples = self._rust_isochronic.generate(
                440.0,
                breath_hz,
                0.5,
                0.5,
                128,
                n_samples,
            )
            peak = max(abs(v) for v in samples) if samples else 0.0
        else:
            # NumPy fallback
            t = np.linspace(0, duration_s, n_samples)
            guide = 0.5 * (1 + np.sin(2 * np.pi * breath_hz * t))
            peak = float(np.max(guide))

        return {
            "samples": n_samples,
            "duration_s": duration_s,
            "breathing_rate": cfg.breathing_rate,
            "target_coherence_hz": cfg.target_frequency,
            "peak": float(peak),
            "rust_accelerated": self._rust_isochronic is not None,
        }

    def generate_tinnitus(
        self, duration_s: float, config: TinnitusConfig | None = None
    ) -> dict[str, Any]:
        """Return the metadata of a tinnitus protocol (notch band or masking level by protocol)."""
        cfg = config or TinnitusConfig()
        n_samples = int(self._sr * duration_s)
        info: dict[str, Any] = {}
        if cfg.protocol == TinnitusProtocol.NOTCHED_MUSIC:
            notch_low = cfg.tinnitus_frequency - cfg.notch_width / 2
            notch_high = cfg.tinnitus_frequency + cfg.notch_width / 2
            info = {"notch_hz": [notch_low, notch_high]}
        elif cfg.protocol == TinnitusProtocol.MASKING:
            info = {"masking_level": cfg.masking_level}

        # Tinnitus: notch computation is metadata-only, actual audio uses
        # the carrier synthesis path which delegates to Rust when available
        if self._rust_binaural is not None:
            left, right = self._rust_binaural.generate(
                cfg.tinnitus_frequency,
                0.0,
                0.3,
                0.0,
                n_samples,
            )
            info["rust_accelerated"] = True

        return {
            "samples": n_samples,
            "duration_s": duration_s,
            "protocol": cfg.protocol.value,
            "tinnitus_hz": cfg.tinnitus_frequency,
            "rust_accelerated": self._rust_binaural is not None,
            **info,
        }

    def start_session(
        self, protocol_type: str, config: dict[str, Any] | None = None
    ) -> ProtocolSession:
        """Start and keep a new session of ``protocol_type`` with an optional configuration."""
        sid = uuid.uuid4().hex[:16]
        session = ProtocolSession(
            session_id=sid,
            protocol_type=protocol_type,
            config=config or {},
            started_at=datetime.now(UTC).isoformat(),
        )
        self._sessions[sid] = session
        return session

    def stop_session(self, session_id: str) -> ProtocolSession | None:
        """Stamp the session's end time; ``None`` when the session is unknown."""
        s = self._sessions.get(session_id)
        if s:
            s.ended_at = datetime.now(UTC).isoformat()
        return s

    def get_session(self, session_id: str) -> ProtocolSession | None:
        """Return the session, or ``None`` when it is unknown."""
        return self._sessions.get(session_id)

    def list_sessions(self, limit: int = 20) -> list[ProtocolSession]:
        """Return up to ``limit`` sessions, newest start first."""
        return sorted(self._sessions.values(), key=lambda s: s.started_at, reverse=True)[:limit]

    def get_protocol_info(self, protocol_type: str) -> dict[str, Any]:
        """Return the reference card of a protocol, or ``{"error": "unknown protocol"}``."""
        protocols = {
            "gamma": {
                "name": "40Hz Gamma Stimulation",
                "duration_minutes": 60,
                "frequency": "daily",
                "references": ["Iaccarino et al., Nature 2016", "Martorell et al., Cell 2019"],
                "contraindications": ["Photosensitive epilepsy", "Severe hearing impairment"],
            },
            "vagus": {
                "name": "Vagus Nerve Audio Stimulation",
                "duration_minutes": 30,
                "references": ["Porges, Polyvagal Theory 2011"],
                "modes": [m.value for m in VagusMode],
            },
            "hrv": {
                "name": "HRV Coherence Training",
                "duration_minutes": 20,
                "references": ["McCraty et al., HeartMath Institute"],
                "target_coherence_hz": 0.1,
            },
            "tinnitus": {
                "name": "Tinnitus Management Suite",
                "duration_minutes": 30,
                "protocols": [p.value for p in TinnitusProtocol],
                "references": ["Okamoto et al., PNAS 2010"],
            },
        }
        return protocols.get(protocol_type, {"error": "unknown protocol"})

    def _envelope(self, n: int, ramp_s: float) -> npt.NDArray[np.float64]:
        env = np.ones(n)
        ramp = int(ramp_s * self._sr)
        if ramp > 0 and ramp < n // 2:
            env[:ramp] = np.linspace(0, 1, ramp)
            env[-ramp:] = np.linspace(1, 0, ramp)
        return env
