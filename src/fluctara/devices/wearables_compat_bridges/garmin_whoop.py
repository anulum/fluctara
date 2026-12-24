# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Garmin and WHOOP Compatibility Bridge
"""Garmin and WHOOP compatibility bridge: simulated connections and labelled daily values.

No Garmin Health API approval or WHOOP developer application is held, so OAuth sign-in is
refused with 501 and only simulated connections exist. Their stress, body battery,
recovery, sleep, activity, strain and readiness values are deterministic per account and
day, and each one is flagged ``simulated``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from typing import Any

from fluctara.devices.wearables.garmin import GarminClient
from fluctara.devices.wearables.whoop import WhoopCloudClient
from fluctara.devices.wearables_compat_bridges.common import (
    SubjectSummary,
    iso,
    now_utc,
    stable_seed,
    unavailable,
)
from fluctara.refusals import RequestRefusal


@dataclass
class WearableConnectionRecord:
    """A Garmin or WHOOP connection record; only simulated ones can be connected."""

    user_id: str
    provider: str
    client: GarminClient | WhoopCloudClient
    simulated: bool
    auth_state: str
    connected_at: datetime = field(default_factory=now_utc)
    simulated_scopes: list[str] = field(default_factory=list)

    @property
    def connected(self) -> bool:
        """Report whether a simulated connection is active."""
        # Only simulated connections exist: no provider OAuth exchange is integrated, so a
        # connection is the record's own simulated state and never a provider session.
        return self.auth_state == "simulated" and self.simulated


class GarminWhoopBridge:
    """The Garmin and WHOOP routes' service: each account's simulated connections."""

    def __init__(self) -> None:
        """Start with no Garmin or WHOOP connection."""
        self._records: dict[str, dict[str, WearableConnectionRecord]] = {}

    def status(self, user_id: str | None = None) -> dict[str, Any]:
        """Count the caller's simulated Garmin and WHOOP connections.

        Calls without an account retain the response shape with zero counts.
        """
        records = self._records.get(user_id, {}) if user_id is not None else {}
        connected = [record for record in records.values() if record.connected]
        return {
            "service": "garmin_whoop",
            "version": "1.0.0",
            "providers": ["garmin", "whoop"],
            "garmin_connections": sum(1 for record in connected if record.provider == "garmin"),
            "whoop_connections": sum(1 for record in connected if record.provider == "whoop"),
            "features": [
                "stress_tracking",
                "body_battery",
                "recovery_score",
                "sleep_analysis",
                "activity_data",
                "strain_score",
                "readiness_assessment",
            ],
        }

    def connect_simulated(self, user_id: str, provider: str) -> dict[str, Any]:
        """Connect a simulated Garmin or WHOOP account with placeholder credentials."""
        record = self._ensure_record(user_id, provider)
        # The simulation lives on the record. A client with no published interface to call
        # holds no credentials, and writing one onto it would make it look connected.
        record.simulated_scopes = self._scope_list(provider)
        record.simulated = True
        record.auth_state = "simulated"
        record.connected_at = now_utc()
        return {"status": "connected", "provider": provider, "simulated": True}

    def auth_url(self, user_id: str, provider: str, redirect_uri: str) -> dict[str, Any]:
        """Refuse to start an OAuth flow that no token exchange could complete."""
        del user_id, redirect_uri
        self._scope_string(provider)
        raise unavailable(provider, "Provider sign-in")

    def complete_auth(
        self,
        user_id: str,
        provider: str,
        code: str,
        redirect_uri: str,
        state: str,
    ) -> dict[str, Any]:
        """Refuse an OAuth callback; no code is exchanged and no token is invented."""
        del user_id, code, redirect_uri, state
        self._scope_string(provider)
        raise unavailable(provider, "Provider sign-in")

    def connection_status(self, user_id: str) -> dict[str, Any]:
        """Report Garmin and WHOOP connection flags for the caller."""
        provider_records = self._records.get(user_id, {})
        return {
            "garmin": self._connection_payload(provider_records.get("garmin")),
            "whoop": self._connection_payload(provider_records.get("whoop")),
        }

    def stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated Garmin stress for each hour of the window."""
        self._require_connection(user_id, "garmin")
        data: list[dict[str, Any]] = []
        for current_day in self._date_range(days_back):
            for hour in range(24):
                stress = self._garmin_stress_level(user_id, current_day, hour)
                data.append(
                    {
                        "timestamp": iso(
                            datetime.combine(current_day, dt_time(hour=hour), tzinfo=UTC)
                        ),
                        "stress_level": stress,
                        "category": self._stress_category(stress),
                        "source": "garmin",
                        "simulated": True,
                        "body_battery": self._garmin_body_battery_level(
                            user_id,
                            current_day,
                            hour,
                            stress,
                        ),
                    }
                )
        return {"stress_data": data, "count": len(data)}

    def recovery(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated recovery for the caller's simulated connections."""
        provider_records = self._records.get(user_id, {})
        results: list[dict[str, Any]] = []
        end_day = self._date_range(days_back)[-1]
        garmin = provider_records.get("garmin")
        whoop = provider_records.get("whoop")
        if garmin is not None and garmin.connected:
            latest_battery = self._garmin_body_battery_level(user_id, end_day, 23)
            results.append(
                {
                    "date": end_day.isoformat(),
                    "score": latest_battery,
                    "status": self._recovery_status(latest_battery),
                    "source": "garmin_body_battery",
                    "simulated": True,
                }
            )
        if whoop is not None and whoop.connected:
            results.extend(self._whoop_recovery_entries(user_id, days_back))
        return {"recovery_data": results, "count": len(results)}

    def sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated sleep for the caller's simulated connections."""
        provider_records = self._records.get(user_id, {})
        results: list[dict[str, Any]] = []
        garmin = provider_records.get("garmin")
        whoop = provider_records.get("whoop")
        if garmin is not None and garmin.connected:
            results.extend(
                self._sleep_entry("garmin", user_id, current_day)
                for current_day in self._date_range(days_back)
            )
        if whoop is not None and whoop.connected:
            results.extend(
                self._sleep_entry("whoop", user_id, current_day)
                for current_day in self._date_range(days_back)
            )
        return {"sleep_data": results, "count": len(results)}

    def activity(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated Garmin activity, or nothing without a connection."""
        provider_records = self._records.get(user_id, {})
        garmin = provider_records.get("garmin")
        if garmin is None or not garmin.connected:
            return {"activity_data": [], "count": 0}
        results = [
            self._activity_entry(user_id, current_day)
            for current_day in self._date_range(days_back)
        ]
        return {"activity_data": results, "count": len(results)}

    def strain(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated WHOOP strain."""
        self._require_connection(user_id, "whoop")
        data = self._whoop_strain_entries(user_id, days_back)
        return {"strain_data": data, "count": len(data)}

    def readiness(self, user_id: str) -> dict[str, Any]:
        """Combine simulated body battery and recovery into a labelled readiness score."""
        provider_records = self._records.get(user_id, {})
        today = now_utc().date()
        scores: list[float] = []
        components: dict[str, float] = {}
        garmin = provider_records.get("garmin")
        whoop = provider_records.get("whoop")
        if garmin is not None and garmin.connected:
            body_battery = float(self._garmin_body_battery_level(user_id, today, 23))
            scores.append(body_battery)
            components["body_battery"] = round(body_battery, 1)
        if whoop is not None and whoop.connected:
            recovery = float(self._whoop_recovery_entries(user_id, 0)[0]["score"])
            scores.append(recovery)
            components["whoop_recovery"] = recovery
        if not scores:
            return {"valid": False, "message": "No wearable data available"}
        combined_score = sum(scores) / len(scores)
        return {
            "valid": True,
            "combined_score": round(combined_score, 1),
            "status": self._recovery_status(combined_score),
            "recommendation": self._readiness_recommendation(combined_score),
            "components": components,
            "timestamp": iso(now_utc()),
            "simulated": True,
        }

    def subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's Garmin and WHOOP connections; a real one needs reconciliation."""
        records = self._records.get(subject_id, {}).values()
        return SubjectSummary(
            providers=frozenset(record.provider for record in records),
            counts={"wearable_connections": len(self._records.get(subject_id, {}))},
            reconciliation_required=any(
                not getattr(record, "simulated", False) for record in records
            ),
        )

    def export_subject(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's Garmin and WHOOP connection metadata, never a client or token."""
        return {
            "wearable_connections": [
                {
                    "provider": record.provider,
                    "simulated": record.simulated,
                    "auth_state": record.auth_state,
                    "connected_at": iso(record.connected_at),
                }
                for record in self._records.get(subject_id, {}).values()
                if all(
                    hasattr(record, field_name)
                    for field_name in ("provider", "simulated", "auth_state", "connected_at")
                )
            ]
        }

    def purge_subject(self, subject_id: str) -> None:
        """Drop the subject's Garmin and WHOOP connections."""
        self._records.pop(subject_id, None)

    def _ensure_record(self, user_id: str, provider: str) -> WearableConnectionRecord:
        """Return the caller's record for ``provider``, creating an unauthenticated one."""
        if provider not in {"garmin", "whoop"}:
            raise RequestRefusal(f"Unsupported wearable provider: {provider}")
        user_records = self._records.setdefault(user_id, {})
        record = user_records.get(provider)
        if record is None:
            record = WearableConnectionRecord(
                user_id=user_id,
                provider=provider,
                client=self._new_client(provider),
                simulated=False,
                auth_state="not_authenticated",
            )
            user_records[provider] = record
        return record

    def _connection_payload(self, record: WearableConnectionRecord | None) -> dict[str, Any]:
        """Report whether a record is connected and whether its client holds credentials."""
        return {
            "connected": bool(record and record.connected),
            "authenticated": bool(record and record.client.is_authenticated),
        }

    def _require_connection(self, user_id: str, provider: str) -> WearableConnectionRecord:
        """Return the caller's connected record for ``provider``, or refuse without one."""
        record = self._records.get(user_id, {}).get(provider)
        if record is None or not record.connected:
            raise RequestRefusal(f"{provider.capitalize()} not connected for user")
        return record

    def _new_client(self, provider: str) -> GarminClient | WhoopCloudClient:
        """Build the provider's client object; it holds no credentials."""
        if provider == "garmin":
            return GarminClient()
        if provider == "whoop":
            return WhoopCloudClient()
        raise RequestRefusal(f"Unsupported wearable provider: {provider}")

    def _scope_string(self, provider: str) -> str:
        """Return the OAuth scopes a sign-in would ask the provider for, space-separated."""
        if provider == "garmin":
            return "stress_level sleep_data activity_data"
        if provider == "whoop":
            return "read:recovery read:sleep read:cycles read:workout"
        raise RequestRefusal(f"Unsupported wearable provider: {provider}")

    def _scope_list(self, provider: str) -> list[str]:
        """Return the provider's OAuth scopes as a list."""
        return self._scope_string(provider).split()

    def _date_range(self, days_back: int) -> list[date]:
        """Return every day from ``days_back`` days ago to today, inclusive."""
        end_date = now_utc().date()
        start_date = end_date - timedelta(days=days_back)
        total_days = (end_date - start_date).days + 1
        return [start_date + timedelta(days=offset) for offset in range(total_days)]

    def _garmin_stress_level(self, user_id: str, current_day: date, hour: int) -> int:
        """Return a simulated Garmin stress level, 0 to 100, with a daily rhythm."""
        if 6 <= hour <= 9:
            base = 46
        elif 12 <= hour <= 14:
            base = 38
        elif 17 <= hour <= 19:
            base = 52
        elif hour >= 22 or hour <= 5:
            base = 18
        else:
            base = 31
        variation = (
            stable_seed(user_id, "garmin", "stress", current_day.isoformat(), str(hour)) % 21
        ) - 10
        return max(0, min(100, int(base + variation)))

    def _garmin_body_battery_level(
        self,
        user_id: str,
        current_day: date,
        hour: int,
        stress_level: int | None = None,
    ) -> int:
        """Return a simulated body battery, 5 to 100, that falls as stress rises."""
        if stress_level is None:
            stress_level = self._garmin_stress_level(user_id, current_day, hour)
        offset = (
            stable_seed(user_id, "garmin", "body_battery", current_day.isoformat(), str(hour)) % 25
        ) - 12
        return max(5, min(100, 100 - stress_level + offset))

    def _stress_category(self, stress_level: int) -> str:
        """Name the stress band: rest under 25, low under 50, medium under 75, else high."""
        if stress_level < 25:
            return "rest"
        if stress_level < 50:
            return "low"
        if stress_level < 75:
            return "medium"
        return "high"

    def _recovery_status(self, score: float) -> str:
        """Name the recovery band: optimal from 67, moderate from 34, otherwise low."""
        if score >= 67:
            return "optimal"
        if score >= 34:
            return "moderate"
        return "low"

    def _readiness_recommendation(self, score: float) -> str:
        """Return the readiness advice for a recovery score's band."""
        if score >= 67:
            return "Great recovery! Ideal for high-intensity sessions."
        if score >= 34:
            return "Moderate recovery. Consider lighter sessions."
        return "Low recovery. Prioritize rest and relaxation."

    def _whoop_recovery_entries(self, user_id: str, days_back: int) -> list[dict[str, Any]]:
        """Return one simulated WHOOP recovery entry per day of the window."""
        entries: list[dict[str, Any]] = []
        for current_day in self._date_range(days_back):
            raw_score = (
                33.0
                + (stable_seed(user_id, "whoop", "recovery", current_day.isoformat()) % 671) / 10.0
            )
            score = round(min(raw_score, 100.0), 1)
            entries.append(
                {
                    "date": current_day.isoformat(),
                    "score": score,
                    "status": self._recovery_status(score),
                    "hrv_rmssd": round(
                        30.0
                        + (stable_seed(user_id, "whoop", "hrv", current_day.isoformat()) % 701)
                        / 10.0,
                        1,
                    ),
                    "resting_hr": round(
                        48.0
                        + (
                            stable_seed(user_id, "whoop", "resting_hr", current_day.isoformat())
                            % 171
                        )
                        / 10.0,
                        1,
                    ),
                    "respiratory_rate": round(
                        12.0
                        + (
                            stable_seed(user_id, "whoop", "respiratory", current_day.isoformat())
                            % 41
                        )
                        / 10.0,
                        1,
                    ),
                    "skin_temp_deviation": round(
                        (stable_seed(user_id, "whoop", "skin_temp", current_day.isoformat()) % 11)
                        / 10.0
                        - 0.5,
                        2,
                    ),
                    "source": "whoop",
                    "simulated": True,
                }
            )
        return entries

    def _sleep_entry(self, provider: str, user_id: str, current_day: date) -> dict[str, Any]:
        """Return the provider's simulated sleep summary for one day."""
        total_sleep_seconds = 21600 + (
            stable_seed(user_id, provider, "sleep_total", current_day.isoformat()) % 10801
        )
        deep_pct = (
            0.15
            + (stable_seed(user_id, provider, "sleep_deep", current_day.isoformat()) % 101) / 1000.0
        )
        rem_pct = (
            0.20
            + (stable_seed(user_id, provider, "sleep_rem", current_day.isoformat()) % 61) / 1000.0
        )
        awake_pct = (
            0.02
            + (stable_seed(user_id, provider, "sleep_awake", current_day.isoformat()) % 61) / 1000.0
        )
        deep_sleep_seconds = int(total_sleep_seconds * deep_pct)
        rem_sleep_seconds = int(total_sleep_seconds * rem_pct)
        awake_seconds = int(total_sleep_seconds * awake_pct)
        light_sleep_seconds = max(
            0,
            total_sleep_seconds - deep_sleep_seconds - rem_sleep_seconds - awake_seconds,
        )
        return {
            "date": current_day.isoformat(),
            "total_sleep_seconds": total_sleep_seconds,
            "total_sleep_hours": round(total_sleep_seconds / 3600, 2),
            "deep_sleep_seconds": deep_sleep_seconds,
            "light_sleep_seconds": light_sleep_seconds,
            "rem_sleep_seconds": rem_sleep_seconds,
            "awake_seconds": awake_seconds,
            "sleep_score": 60
            + (stable_seed(user_id, provider, "sleep_score", current_day.isoformat()) % 36),
            "sleep_efficiency": round(
                0.85
                + (
                    stable_seed(user_id, provider, "sleep_efficiency", current_day.isoformat())
                    % 131
                )
                / 1000.0,
                3,
            ),
            "avg_hrv": round(
                30.0
                + (stable_seed(user_id, provider, "sleep_hrv", current_day.isoformat()) % 701)
                / 10.0,
                1,
            ),
            "avg_hr": round(
                48.0
                + (stable_seed(user_id, provider, "sleep_hr", current_day.isoformat()) % 171)
                / 10.0,
                1,
            ),
            "source": provider,
            "simulated": True,
        }

    def _activity_entry(self, user_id: str, current_day: date) -> dict[str, Any]:
        """Return a simulated Garmin activity day, with more steps at weekends."""
        is_weekend = current_day.weekday() >= 5
        base_steps = 8000 if is_weekend else 6000
        steps = (
            base_steps
            + (stable_seed(user_id, "garmin", "activity_steps", current_day.isoformat()) % 6001)
            - 2000
        )
        steps = max(2500, steps)
        return {
            "date": current_day.isoformat(),
            "steps": steps,
            "active_calories": int(steps * 0.04),
            "total_calories": 1800 + int(steps * 0.05),
            "active_minutes": max(20, int(steps / 110)),
            "sedentary_minutes": 600
            + (stable_seed(user_id, "garmin", "activity_sedentary", current_day.isoformat()) % 301)
            - 100,
            "distance_meters": round(steps * 0.75, 1),
            "distance_km": round(steps * 0.00075, 2),
            "floors_climbed": 5
            + (stable_seed(user_id, "garmin", "activity_floors", current_day.isoformat()) % 21),
            "source": "garmin",
            "simulated": True,
        }

    def _whoop_strain_entries(self, user_id: str, days_back: int) -> list[dict[str, Any]]:
        """Return one simulated WHOOP strain entry per day of the window."""
        entries: list[dict[str, Any]] = []
        for current_day in self._date_range(days_back):
            entries.append(
                {
                    "date": current_day.isoformat(),
                    "strain_score": round(
                        4.0
                        + (stable_seed(user_id, "whoop", "strain", current_day.isoformat()) % 141)
                        / 10.0,
                        1,
                    ),
                    "average_hr": round(
                        60.0
                        + (stable_seed(user_id, "whoop", "avg_hr", current_day.isoformat()) % 251)
                        / 10.0,
                        1,
                    ),
                    "max_hr": round(
                        120.0
                        + (stable_seed(user_id, "whoop", "max_hr", current_day.isoformat()) % 651)
                        / 10.0,
                        1,
                    ),
                    "kilojoules": round(
                        5000.0
                        + (
                            stable_seed(user_id, "whoop", "kilojoules", current_day.isoformat())
                            % 100001
                        )
                        / 10.0,
                        1,
                    ),
                    "source": "whoop",
                    "simulated": True,
                }
            )
        return entries
