# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Sleep Store
"""ORM-backed sleep store — persists sleep/dream sessions, circadian profiles via GenericStore."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMSleepStore(PersistentEngineMixin):
    """Sleep store with persistent storage.

    Stores sleep sessions, dream sessions, and circadian profiles.
    """

    _engine_name = "sleep"

    _seal_at_rest = True

    """These rows describe a person's sleep; they are sealed at rest."""

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def _load_session(
        self, entity_type: str, session_id: str, owner: str | None
    ) -> dict[str, Any] | None:
        """Load a session, scoped to ``owner`` when supplied.

        With ``owner`` set a session owned by someone else folds into the same
        ``None`` a missing id returns (foreign == missing, no existence oracle),
        matching :meth:`PersistentEngineMixin._load_owned`. ``owner=None`` keeps
        the unscoped legacy path for direct/unit callers.
        """
        if owner is None:
            return self._load(entity_type, session_id)
        return self._load_owned(entity_type, session_id, owner)

    # --- Sleep sessions ---

    def start_sleep_session(
        self, target_stage: str = "n3", owner: str | None = None
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "started_at": datetime.now(UTC).isoformat(),
            "target_stage": target_stage,
            "current_stage": "awake",
            "stages_history": [],
            "total_deep_min": 0.0,
            "total_rem_min": 0.0,
            "sleep_score": 0.0,
        }
        self._store("sleep_session", sid, data, user_id=owner)
        return data

    def update_stage(
        self, session_id: str, stage: str, duration_min: float = 0.0, owner: str | None = None
    ) -> dict[str, Any] | None:
        s = self._load_session("sleep_session", session_id, owner)
        if not s:
            return None
        s["current_stage"] = stage
        s["stages_history"].append(
            {
                "stage": stage,
                "duration_min": duration_min,
                "at": datetime.now(UTC).isoformat(),
            }
        )
        if stage == "n3":
            s["total_deep_min"] = s.get("total_deep_min", 0.0) + duration_min
        elif stage == "rem":
            s["total_rem_min"] = s.get("total_rem_min", 0.0) + duration_min
        self._store("sleep_session", session_id, s)
        return s

    def end_sleep_session(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        s = self._load_session("sleep_session", session_id, owner)
        if not s:
            return None
        s["ended_at"] = datetime.now(UTC).isoformat()
        deep = s.get("total_deep_min", 0.0)
        rem = s.get("total_rem_min", 0.0)
        total = deep + rem
        s["sleep_score"] = round(min(100.0, (deep * 1.5 + rem) / max(total, 1) * 100), 1)
        self._store("sleep_session", session_id, s)
        return s

    def stop_sleep_session(
        self, session_id: str, owner: str | None = None
    ) -> dict[str, Any] | None:
        return self.end_sleep_session(session_id, owner)

    def get_sleep_session(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        return self._load_session("sleep_session", session_id, owner)

    def list_sleep_sessions(
        self, limit: int = 20, owner: str | None = None
    ) -> list[dict[str, Any]]:
        return self._list_entities("sleep_session", user_id=owner, limit=limit)

    # --- Circadian ---

    def set_circadian_profile(
        self,
        user_id: str,
        chronotype: str = "intermediate",
        wake_time: str = "07:00",
        sleep_time: str = "23:00",
        **kwargs: str,
    ) -> dict[str, Any]:
        wt = kwargs.get("wake_time", wake_time)
        st = kwargs.get("sleep_time", sleep_time)
        wake_h = int(wt.split(":")[0])
        sleep_h = int(st.split(":")[0])
        mid_day = (wake_h + 7) % 24
        melatonin = (sleep_h - 2) % 24
        data = {
            "user_id": user_id,
            "chronotype": chronotype,
            "wake_time": wt,
            "sleep_time": st,
            "optimal_nap_window": f"{mid_day:02d}:00-{mid_day + 1:02d}:30",
            "melatonin_onset_est": f"{melatonin:02d}:30",
            "light_exposure_min": 0.0,
        }
        self._store("circadian_profile", user_id, data, user_id=user_id)
        return data

    def get_circadian_profile(self, user_id: str) -> dict[str, Any] | None:
        return self._load("circadian_profile", user_id)

    def get_circadian_recommendation(self, user_id: str, current_hour: int) -> dict[str, Any]:
        profile = self.get_circadian_profile(user_id)
        if not profile:
            profile = self.set_circadian_profile(user_id)

        wake_h = int(profile["wake_time"].split(":")[0])
        sleep_h = int(profile["sleep_time"].split(":")[0])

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

    # --- Dream sessions ---

    def start_dream_session(
        self, protocol: str = "lucid_induction", owner: str | None = None
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        freq_map = {
            "lucid_induction": 6.3,
            "dream_recall": 5.0,
            "nightmare_relief": 7.83,
            "creative_incubation": 6.0,
        }
        data = {
            "session_id": sid,
            "protocol": protocol,
            "started_at": datetime.now(UTC).isoformat(),
            "target_frequency": freq_map.get(protocol, 6.0),
            "rem_detected": False,
            "lucidity_cues_sent": 0,
            "dream_report": "",
            "ended_at": None,
        }
        self._store("dream_session", sid, data, user_id=owner)
        return data

    def send_lucidity_cue(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        s = self._load_session("dream_session", session_id, owner)
        if not s:
            return None
        s["lucidity_cues_sent"] = s.get("lucidity_cues_sent", 0) + 1
        self._store("dream_session", session_id, s)
        return {
            "session_id": session_id,
            "cues_sent": s["lucidity_cues_sent"],
            "frequency": s["target_frequency"],
        }

    def stop_dream_session(
        self, session_id: str, dream_report: str = "", owner: str | None = None
    ) -> dict[str, Any] | None:
        s = self._load_session("dream_session", session_id, owner)
        if not s:
            return None
        s["ended_at"] = datetime.now(UTC).isoformat()
        s["dream_report"] = dream_report
        self._store("dream_session", session_id, s)
        return s

    def list_dream_sessions(
        self, limit: int = 20, owner: str | None = None
    ) -> list[dict[str, Any]]:
        return self._list_entities("dream_session", user_id=owner, limit=limit)
