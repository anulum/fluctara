# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice AI Compatibility
"""Standalone-compatible Phase 37 AI voice service.

The service analyses voice recordings for mood and stress markers and keeps an
owner-scoped digital twin per caller for protocol recommendations. Generative
soundscapes are rendered by :mod:`fluctara.voiceai.soundscape_audio`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

import numpy as np
import numpy.typing as npt

from fluctara.voiceai.suite import VoiceAI


class AnalysisType(StrEnum):
    """Biomarker a voice analysis is asked to focus on."""

    MOOD = "mood"
    STRESS = "stress"
    FATIGUE = "fatigue"
    DEPRESSION_INDICATORS = "depression_indicators"
    ANXIETY_INDICATORS = "anxiety_indicators"


@dataclass
class TwinProfile:
    """Stored preferences and learned protocol effectiveness of one digital twin."""

    twin_id: str
    created_at: str
    updated_at: str
    profile_type: str = "general"
    stated_goal: str = "balance"
    preferences: dict[str, Any] = field(default_factory=dict)
    protocol_effectiveness: dict[str, float] = field(default_factory=dict)
    owner: str | None = None


class AIVoiceCompatService:
    """Voice biomarker analysis and digital-twin recommendations."""

    def __init__(self) -> None:
        """Create the voice analysis engine and an empty twin store."""
        self._lock = RLock()
        self._engine = VoiceAI(sample_rate=16_000)
        self._profiles: dict[str, TwinProfile] = {}

    def erase_user(self, user_id: str) -> int:
        """Erase ``user_id``'s digital-twin profiles and in-memory twin states.

        Every engine twin is created with its profile (:meth:`create_twin`), so deleting the
        matching profiles' twins removes all of them.
        """
        removed = 0
        prefix = f"{user_id}\x1f"
        with self._lock:
            keys = [
                key
                for key, profile in self._profiles.items()
                if profile.owner == user_id or key == user_id or key.startswith(prefix)
            ]
            for key in keys:
                del self._profiles[key]
                self._engine.delete_twin(key)
                removed += 1
        return removed

    def get_status(self) -> dict[str, Any]:
        """Return the service's phase, name, version and features."""
        return {
            "phase": 37,
            "name": "AI & Voice",
            "version": "1.0.0",
            "components": {
                "voice_biomarkers": True,
                "generative_soundscapes": True,
                "digital_twin": True,
            },
            "features": [
                "mood_detection",
                "stress_analysis",
                "depression_indicators",
                "anxiety_indicators",
                "infinite_composition",
                "personalized_modeling",
            ],
        }

    def analyze_voice(self, audio_data: bytes, analysis_type: str) -> dict[str, Any]:
        """Return mood, indicators, features and recommendations for a raw recording."""
        samples = self._decode_audio(audio_data)
        result = self._engine.analyze_voice(
            samples.tolist() if samples.size else None,
            user_id="phase37_ai_voice",
        )

        stress = float(result.stress_indicator)
        energy = float(max(0.0, min(1.0, 1.0 - result.fatigue_indicator * 0.9)))
        depression = float(
            max(
                0.0,
                min(
                    1.0,
                    0.55 * result.fatigue_indicator
                    + 0.25 * max(0.0, (150.0 - result.pitch_mean_hz) / 150.0)
                    + 0.20 * (1.0 - energy),
                ),
            )
        )
        anxiety = float(
            max(
                0.0,
                min(
                    1.0,
                    0.65 * stress
                    + 0.20 * min(result.jitter_pct / 4.0, 1.0)
                    + 0.15 * min(result.shimmer_pct / 6.0, 1.0),
                ),
            )
        )
        mood = self._detect_mood(result.mood_estimate, stress, energy, anxiety, depression)
        confidence = self._estimate_confidence(analysis_type, stress, energy, anxiety, depression)

        return {
            "timestamp": result.analyzed_at,
            "duration_seconds": round(samples.size / 16_000.0, 3),
            "detected_mood": mood,
            "confidence": confidence,
            "features": {
                "pitch_mean": round(result.pitch_mean_hz, 2),
                "pitch_variability": round(result.pitch_std_hz, 2),
                "speech_rate": round(result.speaking_rate_sps, 2),
                "pause_frequency": round(result.pause_ratio * 4.0, 3),
                "pause_duration": round(result.pause_ratio, 3),
                "energy": round(energy, 3),
                "jitter": round(result.jitter_pct / 100.0, 4),
                "shimmer": round(result.shimmer_pct / 100.0, 4),
                "harmonics_to_noise_ratio": round(result.hnr_db, 2),
            },
            "depression_indicator": round(depression, 3),
            "anxiety_indicator": round(anxiety, 3),
            "stress_indicator": round(stress, 3),
            "energy_level": round(energy, 3),
            "recommendations": self._recommendations(
                analysis_type,
                mood,
                stress,
                energy,
                depression,
                anxiety,
            ),
        }

    @staticmethod
    def _scoped(twin_id: str, owner: str | None) -> str:
        """Owner-scope the internal twin key so one caller can never address another's twin.

        ``owner=None`` keeps the legacy plain key for direct
        callers; a route always supplies the authenticated owner, so a
        client-chosen ``twin_id`` is resolved only within the caller's namespace.
        """
        return twin_id if owner is None else f"{owner}\x1f{twin_id}"

    def create_twin(self, user_profile: dict[str, Any], owner: str | None = None) -> str:
        """Store a twin for ``user_profile`` within ``owner``'s namespace and return its id."""
        twin_id = str(user_profile.get("user_id") or f"twin_{uuid.uuid4().hex[:12]}")
        key = self._scoped(twin_id, owner)
        now = datetime.now(UTC).isoformat()
        profile = TwinProfile(
            twin_id=twin_id,
            created_at=now,
            updated_at=now,
            profile_type=str(user_profile.get("profile_type", "general")),
            stated_goal=str(user_profile.get("goal", user_profile.get("profile_type", "balance"))),
            preferences=dict(user_profile),
            owner=owner,
        )
        with self._lock:
            self._profiles[key] = profile
            self._engine.update_twin(
                key,
                stress=self._coerce_level(user_profile.get("stress"), default=0.5),
                energy=self._coerce_level(user_profile.get("energy"), default=0.5),
                focus=self._coerce_level(user_profile.get("focus"), default=0.5),
                sleep_quality=self._coerce_level(user_profile.get("sleep_quality"), default=0.5),
                coherence=self._coerce_level(user_profile.get("coherence"), default=0.5),
            )
        return twin_id

    def recommend(
        self, twin_id: str, context: dict[str, Any], owner: str | None = None
    ) -> dict[str, Any]:
        """Recommend the best-scoring protocol for a twin, creating the twin if it is new."""
        key = self._scoped(twin_id, owner)
        with self._lock:
            profile = self._profiles.get(key)
            if profile is None:
                self.create_twin({"user_id": twin_id}, owner=owner)
                profile = self._profiles[key]

            state = self._engine.get_twin(key) or {}
            current_state = self._normalise_current_state(context)
            goal = str(context.get("goal", current_state.get("goal", profile.stated_goal))).lower()
            available_protocols = context.get(
                "available_protocols",
                [
                    "binaural_focus",
                    "binaural_relaxation",
                    "gamma_40hz",
                    "theta_meditation",
                ],
            )

            scored: list[tuple[str, float]] = []
            for protocol in available_protocols:
                score = 0.5 + profile.protocol_effectiveness.get(protocol, 0.0) * 0.35
                score += self._score_protocol(protocol, goal, current_state, state)
                scored.append((protocol, score))

            scored.sort(key=lambda item: item[1], reverse=True)
            best_protocol, raw_confidence = scored[0]

            profile.protocol_effectiveness[best_protocol] = min(
                1.0,
                profile.protocol_effectiveness.get(best_protocol, 0.5) + 0.05,
            )
            profile.updated_at = datetime.now(UTC).isoformat()

            parameters = {
                "carrier_frequency": round(
                    float(self._carrier_for_protocol(best_protocol, current_state)),
                    1,
                ),
                "beat_frequency": round(
                    float(self._beat_for_protocol(best_protocol, goal, state)), 1
                ),
            }

            return {
                "protocol": best_protocol,
                "confidence": round(min(raw_confidence, 0.99), 3),
                "parameters": parameters,
                "reasoning": self._reasoning(best_protocol, goal, current_state, state),
            }

    def _decode_audio(self, audio_data: bytes) -> npt.NDArray[np.float32]:
        """Decode float32 samples, or 16-bit PCM when the length is not a multiple of four."""
        if not audio_data:
            return np.array([], dtype=np.float32)
        if len(audio_data) % 4 == 0:
            return np.frombuffer(audio_data, dtype=np.float32).astype(np.float32)
        usable = len(audio_data) - (len(audio_data) % 2)
        if usable == 0:
            return np.array([], dtype=np.float32)
        pcm = np.frombuffer(audio_data[:usable], dtype=np.int16).astype(np.float32)
        return pcm / 32768.0

    def _detect_mood(
        self,
        raw_mood: str,
        stress: float,
        energy: float,
        anxiety: float,
        depression: float,
    ) -> str:
        """Classify mood from the indicators, falling back to the engine's estimate."""
        if depression > 0.7 and energy < 0.35:
            return "depressed"
        if anxiety > 0.7:
            return "anxious"
        if stress > 0.68:
            return "stressed"
        if energy < 0.28:
            return "fatigued"
        if energy > 0.72 and stress < 0.35:
            return "energized"
        if stress < 0.22 and anxiety < 0.3:
            return "calm"
        mapping = {"relaxed": "calm", "neutral": "neutral", "stressed": "stressed"}
        return mapping.get(raw_mood, "neutral")

    def _estimate_confidence(
        self,
        analysis_type: str,
        stress: float,
        energy: float,
        anxiety: float,
        depression: float,
    ) -> float:
        """Return a confidence in [0.52, 0.97] from the indicator the analysis focuses on."""
        focus_value = {
            AnalysisType.MOOD.value: max(stress, anxiety, depression, abs(energy - 0.5) * 1.6),
            AnalysisType.STRESS.value: stress,
            AnalysisType.FATIGUE.value: 1.0 - energy,
            AnalysisType.DEPRESSION_INDICATORS.value: depression,
            AnalysisType.ANXIETY_INDICATORS.value: anxiety,
        }.get(analysis_type, max(stress, anxiety, depression))
        return round(max(0.52, min(0.97, 0.55 + focus_value * 0.4)), 3)

    def _recommendations(
        self,
        analysis_type: str,
        mood: str,
        stress: float,
        energy: float,
        depression: float,
        anxiety: float,
    ) -> list[str]:
        """Return up to three recommendations for the mood and indicators."""
        recs: list[str] = []
        if mood in {"stressed", "anxious"} or analysis_type == AnalysisType.STRESS.value:
            recs.append("Shift toward alpha-theta relaxation soundscapes.")
        if mood == "fatigued" or analysis_type == AnalysisType.FATIGUE.value:
            recs.append("Use shorter energising sessions with higher carrier frequencies.")
        if mood == "depressed" or analysis_type == AnalysisType.DEPRESSION_INDICATORS.value:
            recs.append("Prioritise daylight-timed energising protocols and check-ins.")
        if stress > 0.7:
            recs.append("Reduce stimulation complexity and favour slow-evolving textures.")
        if energy < 0.35:
            recs.append("Increase rhythmic definition and brighten the harmonic bed.")
        if anxiety > 0.65:
            recs.append("Prefer predictable cadence over highly chaotic generative motion.")
        if not recs:
            recs.append("Current biomarkers are balanced; maintain a neutral adaptive profile.")
        return recs[:3]

    def _coerce_level(self, value: Any, default: float) -> float:
        """Clamp ``value`` to [0, 1], or return ``default`` when it is missing or not numeric."""
        if value is None:
            return default
        try:
            return max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return default

    def _normalise_current_state(self, context: dict[str, Any]) -> dict[str, Any]:
        """Return the context's current state as a dictionary with a lower-case mood."""
        current_state = context.get("current_state", {})
        if isinstance(current_state, str):
            return {"mood": current_state.lower(), "goal": context.get("goal", "")}
        if isinstance(current_state, dict):
            normalised = {str(k): v for k, v in current_state.items()}
            if "mood" in normalised:
                normalised["mood"] = str(normalised["mood"]).lower()
            return normalised
        return {"goal": context.get("goal", "")}

    def _score_protocol(
        self,
        protocol: str,
        goal: str,
        current_state: dict[str, Any],
        state: dict[str, Any],
    ) -> float:
        """Score how well ``protocol`` suits the goal, mood and twin state."""
        protocol_l = protocol.lower()
        mood = str(current_state.get("mood", "")).lower()
        stress = float(state.get("stress_level", 0.5))
        energy = float(state.get("energy_level", 0.5))
        focus = float(state.get("focus_level", 0.5))

        score = 0.0
        if any(term in goal for term in ("relax", "calm", "sleep")) and any(
            term in protocol_l for term in ("relax", "theta", "sleep", "meditation")
        ):
            score += 0.28
            if "relax" in goal and "relax" in protocol_l:
                score += 0.04
            if "sleep" in goal and "sleep" in protocol_l:
                score += 0.04
        if any(term in goal for term in ("focus", "clarity", "work")) and any(
            term in protocol_l for term in ("focus", "gamma", "beta")
        ):
            score += 0.28
            if "focus" in protocol_l:
                score += 0.04
        if any(term in goal for term in ("energ", "motivation", "activation")) and any(
            term in protocol_l for term in ("gamma", "focus", "beta", "energy")
        ):
            score += 0.24
            if any(term in protocol_l for term in ("energy", "gamma")):
                score += 0.03

        if mood in {"stressed", "anxious"} and any(
            term in protocol_l for term in ("relax", "theta", "meditation")
        ):
            score += 0.22
        if mood in {"fatigued", "depressed"} and any(
            term in protocol_l for term in ("gamma", "focus", "beta")
        ):
            score += 0.18

        if stress > 0.7 and any(term in protocol_l for term in ("relax", "theta", "sleep")):
            score += 0.18
        if energy < 0.35 and any(term in protocol_l for term in ("focus", "gamma", "beta")):
            score += 0.15
        if focus < 0.4 and "focus" in protocol_l:
            score += 0.12
        return score

    def _carrier_for_protocol(self, protocol: str, current_state: dict[str, Any]) -> float:
        """Return the carrier in hertz recommended with ``protocol``."""
        protocol_l = protocol.lower()
        if "gamma" in protocol_l:
            return 220.0
        if "focus" in protocol_l:
            return 180.0
        if any(term in protocol_l for term in ("theta", "meditation", "relax")):
            return 136.1
        mood = str(current_state.get("mood", "neutral"))
        return {
            "stressed": 136.1,
            "anxious": 132.0,
            "fatigued": 196.0,
        }.get(mood, 160.0)

    def _beat_for_protocol(self, protocol: str, goal: str, state: dict[str, Any]) -> float:
        """Return the beat in hertz recommended with ``protocol``."""
        protocol_l = protocol.lower()
        if "gamma" in protocol_l:
            return 40.0
        if "focus" in protocol_l:
            return 14.0
        if "theta" in protocol_l or "meditation" in protocol_l:
            return 6.0
        if "sleep" in protocol_l:
            return 2.5
        if "relax" in protocol_l or "calm" in goal:
            return 8.0
        if float(state.get("stress_level", 0.5)) > 0.7:
            return 7.0
        return 10.0

    def _reasoning(
        self,
        protocol: str,
        goal: str,
        current_state: dict[str, Any],
        state: dict[str, Any],
    ) -> str:
        """Explain in one sentence why ``protocol`` was chosen."""
        mood = str(current_state.get("mood", "neutral"))
        stress = float(state.get("stress_level", 0.5))
        if any(term in goal for term in ("relax", "calm")):
            return f"Goal favours down-regulation and {protocol} scored highest for calm induction."
        if any(term in goal for term in ("focus", "work")):
            return (
                f"Goal favours cognitive activation and {protocol} best matches "
                "the requested focus state."
            )
        if mood in {"stressed", "anxious"} or stress > 0.7:
            return (
                f"Current state indicates elevated stress, so {protocol} ranks "
                "highest for stabilisation."
            )
        return f"{protocol} best fits the stored twin state and current context."


_SERVICE_LOCK = RLock()
_service: AIVoiceCompatService | None = None


def get_ai_voice_compat_service() -> AIVoiceCompatService:
    """Return the process-wide AI voice service, creating it on first use."""
    global _service
    with _SERVICE_LOCK:
        if _service is None:
            _service = AIVoiceCompatService()
        return _service


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s AI-voice digital-twin state if the service was initialised."""
    with _SERVICE_LOCK:
        service = _service
    if service is None:
        return 0
    return service.erase_user(user_id)
