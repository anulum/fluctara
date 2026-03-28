# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Clinical protocol engines: 40Hz Gamma, Vagus Nerve, HRV Coherence, Tinnitus."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import numpy as np


class GammaProtocolType(StrEnum):
    AUDIO_ONLY = "audio_only"
    AUDIO_VISUAL = "audio_visual"
    MULTIMODAL = "multimodal"


class VagusMode(StrEnum):
    SSP_INSPIRED = "ssp_inspired"
    LOW_FREQUENCY = "low_frequency"
    ANTI_STRESS = "anti_stress"
    ANTI_INFLAMMATORY = "anti_inflammatory"


class TinnitusProtocol(StrEnum):
    NOTCHED_MUSIC = "notched_music"
    RESIDUAL_INHIBITION = "residual_inhibition"
    MASKING = "masking"
    NEUROMODULATION = "neuromodulation"


class CoherenceLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class GammaConfig:
    frequency: float = 40.0  # Hz — Iaccarino et al., Nature 2016
    carrier_frequency: float = 250.0
    modulation_depth: float = 0.8
    include_binaural: bool = True
    include_isochronic: bool = True
    session_duration_minutes: int = 60  # MIT protocol
    ramp_seconds: float = 30.0


@dataclass
class VagusConfig:
    mode: VagusMode = VagusMode.SSP_INSPIRED
    base_frequency: float = 20.0
    frequency_range: tuple[float, float] = (250.0, 1000.0)
    modulation_rate: float = 0.1
    session_duration_minutes: int = 30
    intensity: float = 0.7


@dataclass
class HRVConfig:
    target_frequency: float = 0.1  # Hz — optimal coherence
    breathing_rate: float = 6.0  # breaths/min
    adaptive_difficulty: bool = True
    session_duration_minutes: int = 20


@dataclass
class TinnitusConfig:
    protocol: TinnitusProtocol = TinnitusProtocol.NOTCHED_MUSIC
    tinnitus_frequency: float = 4000.0
    notch_width: float = 500.0
    masking_level: float = 0.3
    session_duration_minutes: int = 30


@dataclass
class ProtocolSession:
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


class ClinicalProtocolEngine:
    def __init__(self, sample_rate: int = 44100):
        self._sr = sample_rate
        self._sessions: dict[str, ProtocolSession] = {}

    def generate_gamma(
        self, duration_s: float, config: GammaConfig | None = None
    ) -> dict[str, Any]:
        cfg = config or GammaConfig()
        t = np.linspace(0, duration_s, int(self._sr * duration_s))
        carrier = np.sin(2 * np.pi * cfg.carrier_frequency * t)
        modulation = 0.5 * (1 + cfg.modulation_depth * np.sin(2 * np.pi * GAMMA_FREQ * t))
        audio = carrier * modulation
        envelope = self._envelope(len(t), cfg.ramp_seconds)

        result = {"samples": int(len(t)), "duration_s": duration_s, "channels": 1}

        if cfg.include_binaural:
            left = 0.5 * audio + 0.3 * np.sin(2 * np.pi * cfg.carrier_frequency * t)
            right = 0.5 * audio + 0.3 * np.sin(2 * np.pi * (cfg.carrier_frequency + GAMMA_FREQ) * t)
            result["channels"] = 2
            result["peak_l"] = float(np.max(np.abs(left * envelope)))
            result["peak_r"] = float(np.max(np.abs(right * envelope)))
        else:
            result["peak"] = float(np.max(np.abs(audio * envelope)))

        return result

    def generate_vagus(
        self, duration_s: float, config: VagusConfig | None = None
    ) -> dict[str, Any]:
        cfg = config or VagusConfig()
        t = np.linspace(0, duration_s, int(self._sr * duration_s))
        low, high = cfg.frequency_range
        center = (low + high) / 2
        carrier = np.sin(2 * np.pi * center * t)
        mod = cfg.intensity * (0.5 + 0.5 * np.sin(2 * np.pi * cfg.modulation_rate * t))
        audio = carrier * mod
        return {
            "samples": int(len(t)),
            "duration_s": duration_s,
            "mode": cfg.mode.value,
            "peak": float(np.max(np.abs(audio))),
        }

    def generate_hrv_guide(
        self, duration_s: float, config: HRVConfig | None = None
    ) -> dict[str, Any]:
        cfg = config or HRVConfig()
        t = np.linspace(0, duration_s, int(self._sr * duration_s))
        breath_hz = cfg.breathing_rate / 60.0
        guide = 0.5 * (1 + np.sin(2 * np.pi * breath_hz * t))
        return {
            "samples": int(len(t)),
            "duration_s": duration_s,
            "breathing_rate": cfg.breathing_rate,
            "target_coherence_hz": cfg.target_frequency,
            "peak": float(np.max(guide)),
        }

    def generate_tinnitus(
        self, duration_s: float, config: TinnitusConfig | None = None
    ) -> dict[str, Any]:
        cfg = config or TinnitusConfig()
        t = np.linspace(0, duration_s, int(self._sr * duration_s))
        if cfg.protocol == TinnitusProtocol.NOTCHED_MUSIC:
            notch_low = cfg.tinnitus_frequency - cfg.notch_width / 2
            notch_high = cfg.tinnitus_frequency + cfg.notch_width / 2
            info = {"notch_hz": [notch_low, notch_high]}
        elif cfg.protocol == TinnitusProtocol.MASKING:
            info = {"masking_level": cfg.masking_level}
        else:
            info = {}

        return {
            "samples": int(len(t)),
            "duration_s": duration_s,
            "protocol": cfg.protocol.value,
            "tinnitus_hz": cfg.tinnitus_frequency,
            **info,
        }

    def start_session(
        self, protocol_type: str, config: dict[str, Any] | None = None
    ) -> ProtocolSession:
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
        s = self._sessions.get(session_id)
        if s:
            s.ended_at = datetime.now(UTC).isoformat()
        return s

    def get_session(self, session_id: str) -> ProtocolSession | None:
        return self._sessions.get(session_id)

    def list_sessions(self, limit: int = 20) -> list[ProtocolSession]:
        return sorted(self._sessions.values(), key=lambda s: s.started_at, reverse=True)[:limit]

    def get_protocol_info(self, protocol_type: str) -> dict[str, Any]:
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

    def _envelope(self, n: int, ramp_s: float) -> np.ndarray:
        env = np.ones(n)
        ramp = int(ramp_s * self._sr)
        if ramp > 0 and ramp < n // 2:
            env[:ramp] = np.linspace(0, 1, ramp)
            env[-ramp:] = np.linspace(1, 0, ramp)
        return env
