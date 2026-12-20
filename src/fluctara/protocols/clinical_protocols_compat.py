# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocols Compatibility
"""Standalone-compatible clinical protocols service.

Audio renders are delegated to :mod:`fluctara.protocols.clinical_protocol_audio`, which
returns bounded-memory WAV streams. GENUS consistency tracking is held in process memory
per account and evaluated against the service clock.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from threading import RLock
from typing import Any

from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.protocols.clinical_protocol_audio import (
    render_gamma,
    render_hrv,
    render_tinnitus,
    render_vagus,
)
from fluctara.refusals import RequestRefusal

_SAMPLE_RATE = 44_100
_GENUS_TARGET_AGE = 55
_ABSOLUTE_CONTRAINDICATIONS = (
    {
        "id": "photosensitive_epilepsy",
        "name": "Photosensitive Epilepsy",
        "description": "History of seizures triggered by flashing lights",
    },
    {
        "id": "active_seizures",
        "name": "Active Seizure Disorder",
        "description": "Currently experiencing seizures or recently diagnosed",
    },
    {
        "id": "recent_seizure_history",
        "name": "Recent Seizure History",
        "description": "Seizure within the past 6 months",
    },
    {
        "id": "implanted_devices",
        "name": "Implanted Electronic Devices",
        "description": "Pacemaker, deep brain stimulator, or similar devices",
    },
)
_RELATIVE_CONTRAINDICATIONS = (
    {
        "id": "non_photosensitive_epilepsy",
        "name": "Non-Photosensitive Epilepsy",
        "description": "Epilepsy not triggered by visual stimuli",
    },
    {
        "id": "migraine_with_aura",
        "name": "Migraine with Aura",
        "description": "History of migraines with visual aura",
    },
    {
        "id": "severe_anxiety",
        "name": "Severe Anxiety",
        "description": "Panic disorder or severe anxiety",
    },
    {
        "id": "traumatic_brain_injury",
        "name": "Traumatic Brain Injury",
        "description": "History of TBI or concussion",
    },
    {
        "id": "pregnancy",
        "name": "Pregnancy",
        "description": "Currently pregnant (precautionary)",
    },
)
_GENUS_PREVENTION_CONFIG: dict[str, Any] = {
    "frequency_hz": 40.0,
    "modality": "audiovisual",
    "audio_method": "binaural_beat",
    "carrier_frequency_hz": 340.0,
    "audio_volume": 0.5,
    "visual_pattern": "gamma_flicker",
    "visual_brightness": 0.4,
    "visual_color": "#FFFFFF",
    "visual_duty_cycle": 0.5,
    "preparation_duration": 90,
    "ramp_up_duration": 90,
    "main_duration": 3540,
    "ramp_down_duration": 90,
    "recovery_duration": 90,
    "max_visual_brightness": 0.6,
    "photosensitivity_warning": True,
    "break_reminder_interval": 1800,
}


def _utc_now() -> datetime:
    """Return the current wall-clock time in UTC; the service's default clock."""
    return datetime.now(UTC)


def _prevention_duration_minutes() -> float:
    """Return the full GENUS prevention session length in minutes."""
    return (
        float(_GENUS_PREVENTION_CONFIG["preparation_duration"])
        + float(_GENUS_PREVENTION_CONFIG["ramp_up_duration"])
        + float(_GENUS_PREVENTION_CONFIG["main_duration"])
        + float(_GENUS_PREVENTION_CONFIG["ramp_down_duration"])
        + float(_GENUS_PREVENTION_CONFIG["recovery_duration"])
    ) / 60.0


def _contraindications_payload() -> dict[str, list[dict[str, str]]]:
    """Return fresh copies of the absolute and relative contraindication lists."""
    return {
        "absolute": [dict(item) for item in _ABSOLUTE_CONTRAINDICATIONS],
        "relative": [dict(item) for item in _RELATIVE_CONTRAINDICATIONS],
    }


@dataclass
class GenusSessionRecord:
    """One recorded GENUS session of one account."""

    session_id: str
    user_id: str
    date: str
    duration_minutes: float
    completed: bool
    modality: str
    frequency_hz: float = 40.0
    started_at: str | None = None
    ended_at: str | None = None
    notes: str | None = None


class GenusConsistencyTracker:
    """In-memory GENUS session history, streaks and efficacy metrics for one account."""

    def __init__(self, user_id: str, clock: Callable[[], datetime] = _utc_now) -> None:
        """Track ``user_id``'s sessions, judging "today" by ``clock``."""
        self.user_id = user_id
        self._clock = clock
        self._sessions: list[GenusSessionRecord] = []

    def record_session(
        self,
        session_id: str,
        duration_minutes: float,
        completed: bool,
        modality: str = "audiovisual",
        date_value: str | None = None,
    ) -> GenusSessionRecord:
        """Record one session, dated ``date_value`` (ISO date) or today."""
        if date_value is not None:
            # Validate the ISO date BEFORE the record is stored: an unvalidated
            # bad date would be persisted and then poison every later read that
            # parses it (get_streak / get_efficacy_metrics call date.fromisoformat),
            # turning one bad request into a permanent 500 on the metrics routes.
            try:
                date.fromisoformat(date_value)
            except ValueError as exc:
                raise RequestRefusal(
                    f"Invalid session date '{date_value}': expected ISO format YYYY-MM-DD"
                ) from exc
        now = self._clock()
        session_date = date_value or now.date().isoformat()
        timestamp = now.isoformat()
        record = GenusSessionRecord(
            session_id=session_id,
            user_id=self.user_id,
            date=session_date,
            duration_minutes=duration_minutes,
            completed=completed,
            modality=modality,
            started_at=timestamp,
            ended_at=timestamp,
        )
        self._sessions.append(record)
        return record

    def get_streak(self) -> dict[str, Any]:
        """Return current and longest runs of consecutive days with a qualifying session.

        A day qualifies when it holds a completed session of at least 30 minutes. The
        current streak counts only if its latest day is today or yesterday.
        """
        if not self._sessions:
            return {
                "current_streak": 0,
                "longest_streak": 0,
                "streak_start_date": None,
                "last_session_date": None,
            }

        valid_dates = sorted(
            {
                record.date
                for record in self._sessions
                if record.completed and record.duration_minutes >= 30
            },
            reverse=True,
        )
        if not valid_dates:
            return {
                "current_streak": 0,
                "longest_streak": 0,
                "streak_start_date": None,
                "last_session_date": None,
            }

        today = self._clock().date()
        yesterday = today - timedelta(days=1)
        parsed = [date.fromisoformat(item) for item in valid_dates]

        current_streak = 0
        streak_start_date: str | None = None
        if parsed[0] in {today, yesterday}:
            current_streak = 1
            streak_start_date = valid_dates[0]
            for idx in range(1, len(parsed)):
                if (parsed[idx - 1] - parsed[idx]).days == 1:
                    current_streak += 1
                    streak_start_date = valid_dates[idx]
                else:
                    break

        longest_streak = 0
        temp_streak = 1
        for idx in range(1, len(parsed)):
            if (parsed[idx - 1] - parsed[idx]).days == 1:
                temp_streak += 1
            else:
                longest_streak = max(longest_streak, temp_streak)
                temp_streak = 1
        longest_streak = max(longest_streak, temp_streak, current_streak)

        return {
            "current_streak": current_streak,
            "longest_streak": longest_streak,
            "streak_start_date": streak_start_date,
            "last_session_date": valid_dates[0],
        }

    def get_efficacy_metrics(self) -> dict[str, Any]:
        """Return completion, duration, recency and modality metrics with the streak."""
        if not self._sessions:
            return {
                "total_sessions": 0,
                "completed_sessions": 0,
                "total_hours": 0.0,
                "completion_rate": 0.0,
                "average_duration_minutes": 0.0,
                "sessions_this_week": 0,
                "sessions_this_month": 0,
                "optimal_duration_sessions": 0,
                "optimal_duration_rate": 0.0,
                "modality_breakdown": {},
            }

        completed = [session for session in self._sessions if session.completed]
        total_minutes = sum(session.duration_minutes for session in completed)
        optimal = [session for session in completed if session.duration_minutes >= 60]
        today = self._clock().date()
        week_cutoff = today - timedelta(days=7)
        month_cutoff = today - timedelta(days=30)

        sessions_this_week = sum(
            1 for session in self._sessions if date.fromisoformat(session.date) >= week_cutoff
        )
        sessions_this_month = sum(
            1 for session in self._sessions if date.fromisoformat(session.date) >= month_cutoff
        )

        modality_breakdown: dict[str, int] = {}
        for session in completed:
            modality_breakdown[session.modality] = modality_breakdown.get(session.modality, 0) + 1

        return {
            "total_sessions": len(self._sessions),
            "completed_sessions": len(completed),
            "total_hours": round(total_minutes / 60.0, 1),
            "completion_rate": round(len(completed) / len(self._sessions) * 100.0, 1),
            "average_duration_minutes": round(total_minutes / len(completed), 1)
            if completed
            else 0.0,
            "sessions_this_week": sessions_this_week,
            "sessions_this_month": sessions_this_month,
            "optimal_duration_sessions": len(optimal),
            "optimal_duration_rate": round(len(optimal) / len(completed) * 100.0, 1)
            if completed
            else 0.0,
            "modality_breakdown": modality_breakdown,
            "streak": self.get_streak(),
        }

    def to_dict(self) -> dict[str, Any]:
        """Return the account, its sessions and their metrics."""
        return {
            "user_id": self.user_id,
            "sessions": [asdict(session) for session in self._sessions],
            "metrics": self.get_efficacy_metrics(),
        }


class ClinicalProtocolsCompatService:
    """Clinical-protocol catalogue, audio renders and GENUS prevention tracking."""

    def __init__(
        self, sample_rate: int = _SAMPLE_RATE, clock: Callable[[], datetime] = _utc_now
    ) -> None:
        """Render audio at ``sample_rate`` and date sessions by ``clock``."""
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        self._sample_rate = sample_rate
        self._clock = clock
        self._lock = RLock()
        self._trackers: dict[str, GenusConsistencyTracker] = {}

    @property
    def sample_rate(self) -> int:
        """Return the sample rate every audio render of this service uses."""
        return self._sample_rate

    def get_status(self) -> dict[str, Any]:
        """Return the service identity, its components and protocol identifiers."""
        return {
            "phase": 36,
            "name": "Clinical Protocols",
            "version": "1.0.0",
            "components": {
                "gamma_protocol": True,
                "vagus_nerve": True,
                "hrv_coherence": True,
                "tinnitus_management": True,
            },
            "protocols": list(self.get_available_protocols().keys()),
        }

    def get_available_protocols(self) -> dict[str, Any]:
        """Return the catalogue entry of every available protocol."""
        return {
            "gamma_40hz": {
                "name": "40Hz Gamma Stimulation",
                "description": "MIT research-based protocol for brain health",
                "indications": ["Cognitive decline", "Alzheimer's prevention", "Brain fog"],
                "evidence_level": "High (Phase III trials)",
            },
            "vagus_nerve": {
                "name": "Vagus Nerve Audio Stimulation",
                "description": "Polyvagal theory-based nervous system regulation",
                "indications": ["Anxiety", "Stress", "Trauma", "Inflammation"],
                "evidence_level": "Moderate-High",
            },
            "hrv_coherence": {
                "name": "HRV Coherence Training",
                "description": "HeartMath-style heart-brain synchronization",
                "indications": ["Stress", "Anxiety", "Performance", "Emotional regulation"],
                "evidence_level": "High",
            },
            "tinnitus_management": {
                "name": "Tinnitus Management Suite",
                "description": "Multi-approach tinnitus relief",
                "indications": ["Tinnitus", "Hyperacusis"],
                "evidence_level": "Moderate",
            },
        }

    def generate_gamma_wav(
        self,
        duration_minutes: float,
        frequency: float,
        modulation_type: str,
    ) -> PcmWavStream:
        """Return a measured stereo gamma-stimulation WAV stream."""
        return render_gamma(
            duration_minutes=duration_minutes,
            frequency=frequency,
            modulation_type=modulation_type,
            sample_rate=self._sample_rate,
        )

    def generate_vagus_wav(
        self,
        duration_minutes: float,
        protocol: str,
        intensity: str,
        carrier_hz: float | None = None,
        delivery: str = "amplitude_modulation",
    ) -> PcmWavStream:
        """Return a measured vagal-stimulation WAV stream.

        ``carrier_hz`` replaces the protocol's own carrier when given; ``delivery`` is
        ``amplitude_modulation`` or ``binaural``.
        """
        return render_vagus(
            duration_minutes=duration_minutes,
            protocol=protocol,
            intensity=intensity,
            sample_rate=self._sample_rate,
            carrier_hz=carrier_hz,
            delivery=delivery,
        )

    def generate_hrv_wav(
        self,
        duration_minutes: float,
        breathing_rate: float,
        target_coherence: float,
    ) -> PcmWavStream:
        """Return a measured HRV-coherence breathing-guide WAV stream."""
        return render_hrv(
            duration_minutes=duration_minutes,
            breathing_rate=breathing_rate,
            target_coherence=target_coherence,
            sample_rate=self._sample_rate,
        )

    def generate_tinnitus_wav(
        self,
        duration_minutes: float,
        tinnitus_frequency: float,
        protocol_type: str,
    ) -> PcmWavStream:
        """Return a measured tinnitus-management WAV stream."""
        return render_tinnitus(
            duration_minutes=duration_minutes,
            tinnitus_frequency=tinnitus_frequency,
            protocol_type=protocol_type,
            sample_rate=self._sample_rate,
        )

    @staticmethod
    def get_prevention_info() -> dict[str, Any]:
        """Return the GENUS prevention protocol description and contraindications."""
        return {
            "name": "GENUS Prevention Protocol",
            "description": "Brain Health Maintenance for Adults 55+",
            "target_age": _GENUS_TARGET_AGE,
            "duration_minutes": _prevention_duration_minutes(),
            "modality": _GENUS_PREVENTION_CONFIG["modality"],
            "frequency_hz": _GENUS_PREVENTION_CONFIG["frequency_hz"],
            "intensity": {
                "audio_volume": _GENUS_PREVENTION_CONFIG["audio_volume"],
                "visual_brightness": _GENUS_PREVENTION_CONFIG["visual_brightness"],
            },
            "benefits": [
                "Supports microglial amyloid clearance",
                "Promotes healthy gamma oscillations",
                "May help maintain cognitive function",
                "Gentle intensity for daily compliance",
            ],
            "recommendations": [
                "Complete 60-minute sessions daily for best results",
                "Morning or early afternoon sessions recommended",
                "Maintain consistent schedule for optimal benefits",
                "Track your streak for motivation",
                "Consult healthcare provider before starting",
            ],
            "contraindications": _contraindications_payload(),
        }

    def assess_prevention_eligibility(
        self, age: int, conditions: list[str] | None = None
    ) -> dict[str, Any]:
        """Return whether ``age`` and ``conditions`` allow the prevention protocol."""
        safety = self._check_prevention_safety(conditions or [])
        age_eligible = age >= _GENUS_TARGET_AGE
        return {
            "eligible": age_eligible and safety["safe_to_proceed"],
            "age_eligible": age_eligible,
            "age": age,
            "target_age": _GENUS_TARGET_AGE,
            "safety_check": safety,
            "recommendations": [
                "Consult with your healthcare provider before starting",
                "Start with shorter sessions if new to entrainment",
                "Track your consistency for optimal benefits",
            ]
            if age_eligible and safety["safe_to_proceed"]
            else [
                "This protocol is designed for adults 55 and older",
                "Please address any safety concerns before starting",
            ],
        }

    def start_prevention_session(
        self, age: int, conditions: list[str] | None = None
    ) -> dict[str, Any]:
        """Return the initial state of a prevention session with its safety check."""
        eligibility = self.assess_prevention_eligibility(age, conditions)
        session_id = f"gamma_{self._clock().strftime('%Y%m%d_%H%M%S')}"
        total_duration_minutes = _prevention_duration_minutes()
        total_duration_seconds = int(total_duration_minutes * 60)
        return {
            "success": True,
            "session": {
                "session_id": session_id,
                "phase": "preparation",
                "is_active": True,
                "is_paused": False,
                "current_intensity": 0.0,
                "elapsed_seconds": 0.0,
                "phase_elapsed_seconds": 0.0,
                "phase_progress": 0.0,
                "total_progress": 0.0,
                "remaining_seconds": total_duration_seconds,
                "config": {
                    **_GENUS_PREVENTION_CONFIG,
                    "total_duration_seconds": total_duration_seconds,
                    "total_duration_minutes": total_duration_minutes,
                },
            },
            "safety": eligibility["safety_check"],
            "initial_phase": "preparation",
            "instructions": (
                "Find a comfortable position. Ensure the room is quiet and dimly lit. "
                "Put on headphones, settle your gaze, and ease into the session slowly."
            ),
        }

    def get_consistency(self, user_id: str) -> dict[str, Any]:
        """Return ``user_id``'s GENUS sessions and metrics."""
        return self._tracker(user_id).to_dict()

    def get_streak(self, user_id: str) -> dict[str, Any]:
        """Return ``user_id``'s GENUS streak."""
        return self._tracker(user_id).get_streak()

    def record_genus_session(
        self,
        user_id: str,
        session_id: str,
        duration_minutes: float,
        completed: bool,
        modality: str,
        date_value: str | None,
    ) -> dict[str, Any]:
        """Record one GENUS session for ``user_id`` and return the updated metrics."""
        tracker = self._tracker(user_id)
        record = tracker.record_session(
            session_id=session_id,
            duration_minutes=duration_minutes,
            completed=completed,
            modality=modality,
            date_value=date_value,
        )
        return {
            "recorded": True,
            "session": {
                "session_id": record.session_id,
                "duration_minutes": record.duration_minutes,
                "completed": record.completed,
                "date": record.date,
            },
            "updated_metrics": tracker.get_efficacy_metrics(),
        }

    def get_genus_recommendations(self, user_id: str) -> dict[str, Any]:
        """Return prioritised practice recommendations from ``user_id``'s metrics."""
        tracker = self._tracker(user_id)
        metrics = tracker.get_efficacy_metrics()
        streak = metrics.get("streak", {})
        current_streak = int(streak.get("current_streak", 0))
        recommendations: list[dict[str, Any]] = []

        if current_streak == 0:
            recommendations.append(
                {
                    "type": "start_streak",
                    "priority": "high",
                    "message": (
                        "Start your daily GENUS practice today! Consistency is key for benefits."
                    ),
                    "action": "Start a 60-minute session",
                }
            )
        elif current_streak < 7:
            recommendations.append(
                {
                    "type": "build_streak",
                    "priority": "medium",
                    "message": (
                        f"Great job! You're on day {current_streak}. "
                        "Keep going to reach a 7-day streak!"
                    ),
                    "action": "Complete today's session",
                }
            )
        elif current_streak < 30:
            recommendations.append(
                {
                    "type": "maintain_streak",
                    "priority": "medium",
                    "message": (
                        f"Excellent! {current_streak}-day streak. "
                        "Research shows benefits increase with consistent practice."
                    ),
                    "action": "Maintain your daily practice",
                }
            )
        else:
            recommendations.append(
                {
                    "type": "celebrate_streak",
                    "priority": "low",
                    "message": (
                        f"Amazing! {current_streak}-day streak. "
                        "You're maximizing the neuroprotective benefits!"
                    ),
                    "action": "Keep up the great work",
                }
            )

        if float(metrics.get("optimal_duration_rate", 0.0)) < 50.0:
            recommendations.append(
                {
                    "type": "increase_duration",
                    "priority": "medium",
                    "message": (
                        "Aim for full 60-minute sessions for optimal amyloid clearance benefits."
                    ),
                    "action": "Try to complete the full session today",
                }
            )

        modality_breakdown = metrics.get("modality_breakdown", {})
        audiovisual_threshold = max(1, metrics.get("completed_sessions", 0)) * 0.5
        if modality_breakdown.get("audiovisual", 0) < audiovisual_threshold:
            recommendations.append(
                {
                    "type": "try_audiovisual",
                    "priority": "low",
                    "message": (
                        "Combined audiovisual stimulation shows the strongest effects in research."
                    ),
                    "action": "Try an audiovisual session",
                }
            )

        return {
            "user_id": user_id,
            "recommendations": recommendations,
            "current_metrics": metrics,
        }

    def _tracker(self, user_id: str) -> GenusConsistencyTracker:
        """Return ``user_id``'s tracker, creating it on first use."""
        with self._lock:
            tracker = self._trackers.get(user_id)
            if tracker is None:
                tracker = GenusConsistencyTracker(user_id, self._clock)
                self._trackers[user_id] = tracker
            return tracker

    def _check_prevention_safety(self, conditions: list[str]) -> dict[str, Any]:
        """Classify ``conditions`` against the absolute and relative contraindications."""
        normalized = {condition.strip().lower() for condition in conditions}
        blockers = [
            {
                "type": "absolute_contraindication",
                "condition": item["id"],
                "message": (
                    f"Visual entrainment is contraindicated due to: {item['name'].lower()}"
                ),
            }
            for item in _ABSOLUTE_CONTRAINDICATIONS
            if item["id"] in normalized
        ]
        warnings = [
            {
                "type": "relative_contraindication",
                "condition": item["id"],
                "message": (
                    f"Use caution due to: {item['name'].lower()}. Consult healthcare provider."
                ),
            }
            for item in _RELATIVE_CONTRAINDICATIONS
            if item["id"] in normalized
        ]
        recommendations = [
            "Take breaks every 30-60 minutes for extended sessions",
            "Stop immediately if you experience discomfort, dizziness, or visual disturbances",
            "Ensure adequate hydration during sessions",
            "Use in a comfortable, quiet environment",
        ]
        return {
            "safe_to_proceed": not blockers,
            "blockers": blockers,
            "warnings": warnings,
            "recommendations": recommendations,
            "photosensitivity_warning": True,
            "requires_medical_clearance": bool(warnings),
        }


_SERVICE_LOCK = RLock()
_service: ClinicalProtocolsCompatService | None = None


def get_clinical_protocols_compat_service() -> ClinicalProtocolsCompatService:
    """Return the process-wide clinical protocols service."""
    global _service
    with _SERVICE_LOCK:
        if _service is None:
            _service = ClinicalProtocolsCompatService()
        return _service


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s GENUS consistency tracker if the service was initialised."""
    with _SERVICE_LOCK:
        service = _service
    if service is None:
        return 0
    with service._lock:
        tracker = service._trackers.pop(user_id, None)
    if tracker is None:
        return 0
    return len(tracker._sessions) or 1
