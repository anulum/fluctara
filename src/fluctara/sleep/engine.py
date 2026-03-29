# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Advanced sleep engine: closed-loop sleep, circadian, dream enhancement, polyphasic."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class SleepStage(StrEnum):
    AWAKE = "awake"
    N1 = "n1"
    N2 = "n2"
    N3 = "n3"  # deep/slow-wave
    REM = "rem"


class CircadianPhase(StrEnum):
    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    NIGHT = "night"
    LATE_NIGHT = "late_night"


class DreamProtocol(StrEnum):
    LUCID_INDUCTION = "lucid_induction"
    DREAM_RECALL = "dream_recall"
    NIGHTMARE_RELIEF = "nightmare_relief"
    CREATIVE_INCUBATION = "creative_incubation"


STAGE_FREQUENCIES = {
    SleepStage.N1: (4.0, 8.0),  # theta
    SleepStage.N2: (2.0, 6.0),  # theta-delta spindles
    SleepStage.N3: (0.5, 4.0),  # delta
    SleepStage.REM: (4.0, 30.0),  # mixed theta-beta
    SleepStage.AWAKE: (8.0, 30.0),
}


@dataclass
class SleepSession:
    session_id: str
    started_at: str
    target_stage: str = "n3"
    current_stage: str = "awake"
    stages_history: list[dict[str, Any]] = field(default_factory=list)
    total_deep_min: float = 0.0
    total_rem_min: float = 0.0
    sleep_score: float = 0.0
    ended_at: str | None = None


@dataclass
class CircadianProfile:
    user_id: str
    chronotype: str = "intermediate"  # early/intermediate/late
    wake_time: str = "07:00"
    sleep_time: str = "23:00"
    optimal_nap_window: str = "14:00-15:30"
    melatonin_onset_est: str = "21:30"
    light_exposure_min: float = 0.0


@dataclass
class DreamSession:
    session_id: str
    protocol: str
    started_at: str
    target_frequency: float = 6.3  # theta-gamma boundary for lucidity
    rem_detected: bool = False
    lucidity_cues_sent: int = 0
    dream_report: str = ""
    ended_at: str | None = None


class SleepEngine:
    def __init__(self) -> None:
        self._sessions: dict[str, SleepSession] = {}
        self._dream_sessions: dict[str, DreamSession] = {}
        self._profiles: dict[str, CircadianProfile] = {}

    # --- Closed-loop sleep ---

    def start_sleep_session(self, target_stage: str = "n3") -> SleepSession:
        sid = uuid.uuid4().hex[:16]
        session = SleepSession(
            session_id=sid,
            started_at=datetime.now(UTC).isoformat(),
            target_stage=target_stage,
        )
        self._sessions[sid] = session
        return session

    def update_stage(
        self, session_id: str, stage: str, duration_min: float = 0.0
    ) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.current_stage = stage
        s.stages_history.append(
            {"stage": stage, "duration_min": duration_min, "at": datetime.now(UTC).isoformat()}
        )
        if stage == "n3":
            s.total_deep_min += duration_min
        elif stage == "rem":
            s.total_rem_min += duration_min

        freq_range = STAGE_FREQUENCIES.get(SleepStage(stage), (1.0, 8.0))
        target_hz = (freq_range[0] + freq_range[1]) / 2
        return {
            "session_id": session_id,
            "stage": stage,
            "recommended_frequency": target_hz,
            "total_deep_min": s.total_deep_min,
            "total_rem_min": s.total_rem_min,
        }

    def stop_sleep_session(self, session_id: str) -> SleepSession | None:
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.ended_at = datetime.now(UTC).isoformat()
        deep_pct = s.total_deep_min / max(s.total_deep_min + s.total_rem_min + 1, 1)
        rem_pct = s.total_rem_min / max(s.total_deep_min + s.total_rem_min + 1, 1)
        s.sleep_score = round(min(100, deep_pct * 50 + rem_pct * 30 + 20), 1)
        return s

    def get_sleep_session(self, session_id: str) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        return asdict(s) if s else None

    def list_sleep_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        return [
            asdict(s)
            for s in sorted(self._sessions.values(), key=lambda x: x.started_at, reverse=True)[
                :limit
            ]
        ]

    # --- Circadian ---

    def set_circadian_profile(
        self,
        user_id: str,
        chronotype: str = "intermediate",
        wake_time: str = "07:00",
        sleep_time: str = "23:00",
    ) -> CircadianProfile:
        wake_h, wake_m = map(int, wake_time.split(":"))
        sleep_h, sleep_m = map(int, sleep_time.split(":"))
        mid_day = (wake_h + 7) % 24
        melatonin = (sleep_h - 2) % 24
        profile = CircadianProfile(
            user_id=user_id,
            chronotype=chronotype,
            wake_time=wake_time,
            sleep_time=sleep_time,
            optimal_nap_window=f"{mid_day:02d}:00-{mid_day + 1:02d}:30",
            melatonin_onset_est=f"{melatonin:02d}:30",
        )
        self._profiles[user_id] = profile
        return profile

    def get_circadian_profile(self, user_id: str) -> dict[str, Any] | None:
        p = self._profiles.get(user_id)
        return asdict(p) if p else None

    def get_circadian_recommendation(self, user_id: str, current_hour: int) -> dict[str, Any]:
        profile = self._profiles.get(user_id)
        if not profile:
            profile = self.set_circadian_profile(user_id)

        wake_h = int(profile.wake_time.split(":")[0])
        sleep_h = int(profile.sleep_time.split(":")[0])

        if wake_h <= current_hour < wake_h + 3:
            phase = "morning"
            rec = {
                "protocol": "energy-morning-001",
                "frequency": 18.0,
                "description": "Beta entrainment for alertness",
            }
        elif wake_h + 3 <= current_hour < 14:
            phase = "midday"
            rec = {
                "protocol": "focus-deep-work-001",
                "frequency": 14.0,
                "description": "Alpha-beta for productivity",
            }
        elif 14 <= current_hour < sleep_h - 2:
            phase = "afternoon"
            rec = {
                "protocol": "relax-stress-001",
                "frequency": 10.0,
                "description": "Alpha for wind-down",
            }
        elif sleep_h - 2 <= current_hour < sleep_h:
            phase = "evening"
            rec = {
                "protocol": "sleep-onset-001",
                "frequency": 4.0,
                "description": "Theta for sleep preparation",
            }
        else:
            phase = "night"
            rec = {
                "protocol": "sleep-deep-delta-001",
                "frequency": 2.0,
                "description": "Delta for deep sleep",
            }

        return {"phase": phase, "hour": current_hour, **rec}

    # --- Dream enhancement ---

    def start_dream_session(self, protocol: str = "lucid_induction") -> DreamSession:
        sid = uuid.uuid4().hex[:16]
        freq_map = {
            "lucid_induction": 6.3,
            "dream_recall": 5.0,
            "nightmare_relief": 7.83,
            "creative_incubation": 6.0,
        }
        session = DreamSession(
            session_id=sid,
            protocol=protocol,
            started_at=datetime.now(UTC).isoformat(),
            target_frequency=freq_map.get(protocol, 6.0),
        )
        self._dream_sessions[sid] = session
        return session

    def send_lucidity_cue(self, session_id: str) -> dict[str, Any] | None:
        s = self._dream_sessions.get(session_id)
        if not s:
            return None
        s.lucidity_cues_sent += 1
        return {
            "session_id": session_id,
            "cues_sent": s.lucidity_cues_sent,
            "frequency": s.target_frequency,
        }

    def stop_dream_session(self, session_id: str, dream_report: str = "") -> DreamSession | None:
        s = self._dream_sessions.get(session_id)
        if not s:
            return None
        s.ended_at = datetime.now(UTC).isoformat()
        s.dream_report = dream_report
        return s

    def list_dream_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        return [
            asdict(s)
            for s in sorted(
                self._dream_sessions.values(), key=lambda x: x.started_at, reverse=True
            )[:limit]
        ]


class SleepDebtTracker:
    """Track cumulative sleep deficit (Borbély two-process model).

    Maintains running deficit relative to target hours per night.
    Affects entrainment response — sleep-deprived users need different
    protocols. Unprecedented in consumer entrainment.
    """

    def __init__(self, target_hours: float = 8.0, decay_rate: float = 0.1) -> None:
        self.target_hours = target_hours
        self.decay_rate = decay_rate
        self._debt_hours: float = 0.0
        self._log: list[dict[str, float]] = []

    def log_sleep(self, hours: float) -> float:
        """Record actual sleep hours. Returns current debt."""
        deficit = self.target_hours - hours
        self._debt_hours = max(0.0, self._debt_hours + deficit)
        # Partial recovery: sleeping extra reduces debt with diminishing returns
        if deficit < 0:
            recovery = min(abs(deficit) * 0.7, self._debt_hours)
            self._debt_hours -= recovery
        self._log.append({"hours": hours, "debt_after": round(self._debt_hours, 2)})
        return round(self._debt_hours, 2)

    @property
    def current_debt_hours(self) -> float:
        return round(self._debt_hours, 2)

    def recommended_session_adjustment(self) -> dict[str, Any]:
        """Adjust entrainment parameters based on sleep debt."""
        if self._debt_hours > 10:
            return {
                "intensity_factor": 0.6,
                "recommended_protocol": "sleep",
                "note": "Severe sleep debt — prioritise sleep over entrainment",
            }
        if self._debt_hours > 5:
            return {
                "intensity_factor": 0.8,
                "recommended_protocol": "relaxation",
                "note": "Moderate sleep debt — use calming protocols",
            }
        return {
            "intensity_factor": 1.0,
            "recommended_protocol": None,
            "note": "Sleep debt within normal range",
        }

    def reset(self) -> None:
        self._debt_hours = 0.0
        self._log.clear()
