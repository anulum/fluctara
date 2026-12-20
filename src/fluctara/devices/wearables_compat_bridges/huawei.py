# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Huawei Health Compatibility Bridge
"""Huawei Health compatibility bridge: a simulated connection per account and labelled values.

No Huawei Health Kit partner approval is held, so sign-in is refused with 501 and only a
simulated device can be connected. Its readings are deterministic per account and day,
and each one is flagged ``simulated``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from fluctara.devices.oauth import OAuthCredentials
from fluctara.devices.wearables.huawei import HuaweiHealthClient
from fluctara.devices.wearables_compat_bridges.common import (
    SubjectSummary,
    iso,
    now_utc,
    rights_value,
    stable_seed,
    unavailable,
)
from fluctara.refusals import RequestRefusal


@dataclass
class HuaweiConnectionRecord:
    """A simulated Huawei connection and its device type."""

    user_id: str
    client: HuaweiHealthClient
    device_type: str
    simulated: bool
    connected_at: datetime = field(default_factory=now_utc)
    auth_state: str = "authenticated"

    def device_payload(self) -> dict[str, Any]:
        """Return the connection's public device description."""
        return {
            "device_type": self.device_type,
            "display_name": self.device_type.replace("_", " ").title(),
            "provider": "huawei",
            "simulated": self.simulated,
            "connected_at": iso(self.connected_at),
        }


class HuaweiBridge:
    """The Huawei Health routes' service: each account's simulated Huawei connection."""

    def __init__(self) -> None:
        """Start with no Huawei connection."""
        self._records: dict[str, HuaweiConnectionRecord] = {}

    def status(self) -> dict[str, Any]:
        """Return the Huawei bridge's supported devices and features."""
        supported = [
            "watch_gt4",
            "watch_gt3",
            "watch_fit3",
            "band_8",
            "watch_4_pro",
        ]
        return {
            "service": "huawei_health",
            "version": "1.0.0",
            "supported_devices": supported,
            "features": [
                "heart_rate",
                "hrv",
                "stress",
                "spo2",
                "sleep",
                "activity",
                "workouts",
            ],
        }

    def connect_simulated(self, user_id: str, device_type: str) -> dict[str, Any]:
        """Connect a simulated Huawei device with placeholder credentials."""
        client = HuaweiHealthClient()
        client.credentials = OAuthCredentials(
            access_token=f"simulated_{uuid.uuid4().hex[:8]}",
            refresh_token=f"simulated_refresh_{uuid.uuid4().hex[:8]}",
            expires_at=time.time() + 86400 * 365,
            scopes=["heartrate", "activity", "sleep", "stress", "spo2"],
        )
        record = HuaweiConnectionRecord(
            user_id=user_id,
            client=client,
            device_type=device_type,
            simulated=True,
            auth_state="simulated",
        )
        self._records[user_id] = record
        return {
            "status": "connected",
            "provider": "huawei",
            "simulated": True,
            "device": record.device_payload(),
        }

    def connection_status(self, user_id: str) -> dict[str, Any]:
        """Report the caller's Huawei connection."""
        record = self._records.get(user_id)
        return {
            "connected": record is not None,
            "provider": "huawei",
            "user_id": user_id,
            "device": record.device_payload() if record else None,
            "auth_state": record.auth_state if record else "not_authenticated",
        }

    def disconnect(self, user_id: str) -> dict[str, Any]:
        """Remove the caller's Huawei connection."""
        self._records.pop(user_id, None)
        return {"status": "disconnected", "user_id": user_id}

    def auth_url(self, user_id: str, redirect_uri: str) -> dict[str, Any]:
        """Refuse to start a Huawei sign-in that no token exchange could complete."""
        del user_id, redirect_uri
        raise unavailable("huawei", "Provider sign-in")

    def complete_auth(
        self, user_id: str, code: str, redirect_uri: str, state: str
    ) -> dict[str, Any]:
        """Refuse a Huawei callback; no code is exchanged and no token is invented."""
        del user_id, code, redirect_uri, state
        raise unavailable("huawei", "Provider sign-in")

    def heart_rate(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated heart rate for the window."""
        self._require(user_id)
        data = []
        for day_offset in range(days_back):
            current_day = now_utc() - timedelta(days=day_offset)
            for hour in (6, 9, 12, 18, 22):
                value = self._value(user_id, day_offset, hour, 54, 94)
                data.append(
                    {
                        "timestamp": iso(
                            current_day.replace(
                                hour=hour,
                                minute=0,
                                second=0,
                                microsecond=0,
                            )
                        ),
                        "heart_rate_bpm": value,
                        "simulated": True,
                    }
                )
        return {"heart_rate_data": data, "count": len(data)}

    def hrv(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated HRV for the window."""
        self._require(user_id)
        data = [
            {
                "timestamp": iso(
                    (now_utc() - timedelta(days=day_offset)).replace(hour=7, minute=0)
                ),
                "hrv_rmssd_ms": round(self._value(user_id, day_offset, 1, 24, 68), 3),
                "readiness": round(self._value(user_id, day_offset, 2, 0.3, 0.95), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"hrv_data": data, "count": len(data)}

    def stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated stress for the window."""
        self._require(user_id)
        data = [
            {
                "timestamp": iso(
                    (now_utc() - timedelta(days=day_offset)).replace(hour=14, minute=0)
                ),
                "stress_score": round(self._value(user_id, day_offset, 3, 18, 74), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"stress_data": data, "count": len(data)}

    def spo2(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated SpO2 for the window."""
        self._require(user_id)
        data = [
            {
                "timestamp": iso(
                    (now_utc() - timedelta(days=day_offset)).replace(hour=6, minute=30)
                ),
                "spo2_pct": round(self._value(user_id, day_offset, 4, 95, 100), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"spo2_data": data, "count": len(data)}

    def sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated sleep for the window."""
        self._require(user_id)
        data = [
            {
                "date": (now_utc() - timedelta(days=day_offset)).date().isoformat(),
                "sleep_minutes": int(self._value(user_id, day_offset, 5, 360, 510)),
                "deep_sleep_minutes": int(self._value(user_id, day_offset, 6, 70, 140)),
                "rem_sleep_minutes": int(self._value(user_id, day_offset, 7, 60, 130)),
                "sleep_score": round(self._value(user_id, day_offset, 8, 55, 92), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"sleep_data": data, "count": len(data)}

    def activity(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated activity for the window."""
        self._require(user_id)
        data = [
            {
                "date": (now_utc() - timedelta(days=day_offset)).date().isoformat(),
                "steps": int(self._value(user_id, day_offset, 9, 3500, 16000)),
                "active_calories": int(self._value(user_id, day_offset, 10, 180, 860)),
                "distance_km": round(self._value(user_id, day_offset, 11, 2.0, 12.0), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"activity_data": data, "count": len(data)}

    def workouts(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated workouts for the window."""
        self._require(user_id)
        workouts = []
        now = now_utc()
        for day_offset in range(days_back):
            seed = stable_seed(user_id, "workout", str(day_offset))
            if seed % 5 > 2:
                start = (now - timedelta(days=day_offset)).replace(
                    hour=18,
                    minute=0,
                    second=0,
                    microsecond=0,
                )
                duration_minutes = 25 + seed % 50
                workouts.append(
                    {
                        "workout_id": f"hw_{seed % 10_000_000:07d}",
                        "workout_type": ["running", "walking", "cycling", "strength"][seed % 4],
                        "start_time": iso(start),
                        "end_time": iso(start + timedelta(minutes=duration_minutes)),
                        "duration_seconds": duration_minutes * 60,
                        "calories": int(duration_minutes * (6 + seed % 5)),
                        "simulated": True,
                    }
                )
        return {"workout_data": workouts, "count": len(workouts)}

    def daily_summary(self, user_id: str) -> dict[str, Any]:
        """Summarise today's labelled simulated Huawei values."""
        self._require(user_id)
        heart_rate = self.heart_rate(user_id, 1)["heart_rate_data"]
        hrv = self.hrv(user_id, 1)["hrv_data"]
        stress = self.stress(user_id, 1)["stress_data"]
        spo2 = self.spo2(user_id, 1)["spo2_data"]
        sleep = self.sleep(user_id, 1)["sleep_data"]
        activity = self.activity(user_id, 1)["activity_data"]
        return {
            "user_id": user_id,
            "date": now_utc().date().isoformat(),
            "heart_rate_resting": heart_rate[0]["heart_rate_bpm"] if heart_rate else None,
            "hrv_rmssd_ms": hrv[0]["hrv_rmssd_ms"] if hrv else None,
            "stress_score": stress[0]["stress_score"] if stress else None,
            "spo2_pct": spo2[0]["spo2_pct"] if spo2 else None,
            "sleep_score": sleep[0]["sleep_score"] if sleep else None,
            "steps": activity[0]["steps"] if activity else None,
            "simulated": True,
        }

    def subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's Huawei connection; a real one needs reconciliation."""
        record = self._records.get(subject_id)
        return SubjectSummary(
            providers=frozenset({"HUAWEI"}) if subject_id in self._records else frozenset(),
            counts={"huawei_connections": int(subject_id in self._records)},
            reconciliation_required=record is not None and not getattr(record, "simulated", False),
        )

    def export_subject(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's Huawei device payload without credentials."""
        huawei = self._records.get(subject_id)
        return {
            "huawei": rights_value(huawei.device_payload())
            if huawei is not None and hasattr(huawei, "device_payload")
            else None
        }

    def purge_subject(self, subject_id: str) -> None:
        """Drop the subject's Huawei connection."""
        self._records.pop(subject_id, None)

    def _require(self, user_id: str) -> HuaweiConnectionRecord:
        """Return the caller's Huawei connection, or refuse when there is none."""
        record = self._records.get(user_id)
        if record is None:
            raise RequestRefusal("Huawei not connected for user")
        return record

    def _value(self, user_id: str, day_offset: int, slot: int, low: float, high: float) -> float:
        """Return a stable simulated value from ``low`` to ``high`` for this user, day and slot."""
        seed = stable_seed(user_id, str(day_offset), str(slot))
        fraction = (seed % 10_000) / 10_000.0
        return low + (high - low) * fraction
