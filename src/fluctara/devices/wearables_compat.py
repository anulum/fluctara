# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility
"""Standalone-compatible wearable bridge services backed by FLUCTARA adapters."""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from hashlib import sha256
from typing import Any

from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading
from fluctara.devices.metabolic.dexcom import DexcomClient
from fluctara.devices.oauth import OAuthCredentials
from fluctara.devices.wearables.apple_watch import AppleWatchAdapter
from fluctara.devices.wearables.garmin import GarminClient
from fluctara.devices.wearables.huawei import HuaweiHealthClient
from fluctara.devices.wearables.whoop import WhoopCloudClient


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _seed(*parts: str) -> int:
    digest = sha256("::".join(parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


try:
    from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    if _HAS_RUST:
        return float(_rust_mean(values, [1.0] * len(values)))
    return sum(values) / len(values)


def _masked_username(username: str) -> str:
    if "@" not in username:
        return f"{username[:2]}***"
    local, domain = username.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


@dataclass
class AppleWatchDeviceRecord:
    user_id: str
    device_id: str
    name: str
    model: str
    os_version: str
    connected: bool = False
    simulated: bool = False
    registered_at: datetime = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "device_id": self.device_id,
            "name": self.name,
            "model": self.model,
            "os_version": self.os_version,
            "connected": self.connected,
            "simulated": self.simulated,
            "registered_at": _iso(self.registered_at),
        }


@dataclass
class AppleWatchSessionRecord:
    session_id: str
    user_id: str
    device_id: str
    workout_type: str
    started_at: datetime = field(default_factory=_now)
    state: str = "streaming"
    stopped_at: datetime | None = None
    heart_rates: list[float] = field(default_factory=list)
    rr_values_ms: list[float] = field(default_factory=list)
    sample_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        end_time = self.stopped_at or _now()
        duration = (end_time - self.started_at).total_seconds()
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "device_id": self.device_id,
            "workout_type": self.workout_type,
            "state": self.state,
            "started_at": _iso(self.started_at),
            "stopped_at": _iso(self.stopped_at) if self.stopped_at else None,
            "duration_seconds": round(duration, 3),
            "sample_count": self.sample_count,
            "metrics": {
                "heart_rate_avg": round(_mean(self.heart_rates), 3) if self.heart_rates else None,
                "hrv_rr_ms_avg": round(_mean(self.rr_values_ms), 3) if self.rr_values_ms else None,
            },
        }


@dataclass
class HuaweiConnectionRecord:
    user_id: str
    client: HuaweiHealthClient
    device_type: str
    simulated: bool
    connected_at: datetime = field(default_factory=_now)
    auth_state: str = "authenticated"

    def device_payload(self) -> dict[str, Any]:
        return {
            "device_type": self.device_type,
            "display_name": self.device_type.replace("_", " ").title(),
            "provider": "huawei",
            "simulated": self.simulated,
            "connected_at": _iso(self.connected_at),
        }


@dataclass
class EmotiBitRecord:
    device_id: str
    adapter: EmotiBitAdapter
    simulated: bool
    connected: bool = False
    streaming: bool = False
    connected_at: datetime = field(default_factory=_now)
    snapshots: list[dict[str, Any]] = field(default_factory=list)
    ppg: list[dict[str, Any]] = field(default_factory=list)
    eda: list[dict[str, Any]] = field(default_factory=list)
    heart_rate: list[dict[str, Any]] = field(default_factory=list)
    stress: list[dict[str, Any]] = field(default_factory=list)
    current_values: dict[str, float | None] = field(
        default_factory=lambda: {
            "heart_rate": None,
            "hrv_sdnn": None,
            "eda": None,
            "temperature": None,
            "spo2": None,
        }
        )


@dataclass
class WearableConnectionRecord:
    user_id: str
    provider: str
    client: GarminClient | WhoopCloudClient
    simulated: bool
    auth_state: str
    connected_at: datetime = field(default_factory=_now)
    pending_states: set[str] = field(default_factory=set)

    @property
    def connected(self) -> bool:
        return self.auth_state in {"authenticated", "simulated"} and self.client.is_authenticated


@dataclass
class DexcomConnectionRecord:
    username_masked: str
    region: str
    connected_at: datetime = field(default_factory=_now)
    polling: bool = False
    polling_interval: int = 300
    readings: list[dict[str, Any]] = field(default_factory=list)


class WearablesCompatibilityService:
    def __init__(self) -> None:
        self._apple_adapters: dict[str, AppleWatchAdapter] = {}
        self._apple_devices: dict[str, list[AppleWatchDeviceRecord]] = {}
        self._apple_sessions: dict[str, AppleWatchSessionRecord] = {}
        self._apple_samples: dict[str, dict[str, list[dict[str, Any]]]] = {}
        self._wearables: dict[str, dict[str, WearableConnectionRecord]] = {}
        self._huawei: dict[str, HuaweiConnectionRecord] = {}
        self._emotibit: EmotiBitRecord | None = None
        self._dexcom: DexcomConnectionRecord | None = None
        self._cgm_reports = CGMReportEngine()

    def apple_status(self) -> dict[str, Any]:
        active = [item for item in self._apple_sessions.values() if item.state == "streaming"]
        return {
            "service": "apple_watch_hrv",
            "version": "1.0.0",
            "registered_devices": sum(len(items) for items in self._apple_devices.values()),
            "active_sessions": len(active),
            "features": [
                "real_time_hrv",
                "heart_rate_monitoring",
                "healthkit_sync",
                "workout_tracking",
                "simulated_device",
            ],
        }

    def apple_register_device(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        device = AppleWatchDeviceRecord(
            user_id=user_id,
            device_id=str(payload.get("device_id") or f"apple_{uuid.uuid4().hex[:8]}"),
            name=str(payload.get("name") or "Apple Watch"),
            model=str(payload.get("model") or "Unknown"),
            os_version=str(payload.get("os_version") or "Unknown"),
        )
        self._apple_devices.setdefault(user_id, [])
        self._apple_devices[user_id] = [
            item for item in self._apple_devices[user_id] if item.device_id != device.device_id
        ]
        self._apple_devices[user_id].append(device)
        self._ensure_apple_adapter(user_id)
        return device.to_dict()

    def apple_connect_simulated(self, user_id: str) -> dict[str, Any]:
        devices = self._apple_devices.setdefault(user_id, [])
        if not devices:
            registered = self.apple_register_device(
                user_id,
                {
                    "name": "Apple Watch Simulated",
                    "model": "Watch Ultra 2",
                    "os_version": "watchOS 11",
                },
            )
            devices = self._apple_devices[user_id]
            devices[0].simulated = True
            devices[0].connected = True
            return registered | {"connected": True, "simulated": True}
        device = devices[0]
        device.connected = True
        device.simulated = True
        return device.to_dict()

    def apple_get_devices(self, user_id: str) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self._apple_devices.get(user_id, [])]

    def apple_start_session(
        self, user_id: str, device_id: str, workout_type: str
    ) -> dict[str, Any]:
        device = next(
            (item for item in self._apple_devices.get(user_id, []) if item.device_id == device_id),
            None,
        )
        if device is None:
            raise ValueError(f"Unknown Apple Watch device: {device_id}")
        session = AppleWatchSessionRecord(
            session_id=f"watch_{uuid.uuid4().hex[:8]}",
            user_id=user_id,
            device_id=device_id,
            workout_type=workout_type,
        )
        self._apple_sessions[session.session_id] = session
        return session.to_dict()

    def apple_stop_session(self, session_id: str) -> dict[str, Any]:
        session = self._require_apple_session(session_id)
        session.state = "stopped"
        session.stopped_at = _now()
        return session.to_dict()

    def apple_get_session_state(self, session_id: str) -> dict[str, Any]:
        session = self._require_apple_session(session_id)
        result = session.to_dict()
        result["realtime_metrics"] = {
            "heart_rate_current": session.heart_rates[-1] if session.heart_rates else None,
            "hrv_rr_ms_current": session.rr_values_ms[-1] if session.rr_values_ms else None,
            "sample_count": session.sample_count,
        }
        return result

    def apple_sync_healthkit(self, user_id: str, days_back: int) -> dict[str, Any]:
        samples = self._apple_samples.get(user_id, {})
        end_date = _now()
        start_date = end_date - timedelta(days=days_back)
        hrv_count = len(samples.get("hrv", []))
        hr_count = len(samples.get("heart_rate", []))
        return {
            "status": "sync_requested",
            "user_id": user_id,
            "date_range": {"start": _iso(start_date), "end": _iso(end_date)},
            "hrv_samples": hrv_count,
            "heart_rate_samples": hr_count,
        }

    def apple_push_data(
        self, user_id: str, data_type: str, samples: list[dict[str, Any]]
    ) -> dict[str, Any]:
        adapter = self._ensure_apple_adapter(user_id)
        user_store = self._apple_samples.setdefault(user_id, {})
        bucket_name = self._canonical_apple_data_type(data_type)
        bucket = user_store.setdefault(bucket_name, [])

        for sample in samples:
            record = dict(sample)
            timestamp = sample.get("timestamp")
            if timestamp is None:
                record["timestamp"] = _iso(_now())
            bucket.append(record)
            payload: dict[str, Any] = {}
            if data_type in {"heart_rate", "hr"}:
                value = sample.get("heart_rate") or sample.get("hr_bpm") or sample.get("value")
                if value is not None:
                    payload["hr_bpm"] = float(value)
            elif data_type in {"hrv", "rr", "hrv_rr"}:
                value = sample.get("hr_rr_ms") or sample.get("rr_ms") or sample.get("value")
                if value is not None:
                    payload["hr_rr_ms"] = float(value)
            if payload:
                adapter.ingest(payload)

        return {"status": "received", "count": len(samples)}

    def apple_daily_summary(self, user_id: str, day: date) -> dict[str, Any]:
        samples = self._apple_samples.get(user_id)
        if not samples:
            return {"valid": False, "message": "No data available"}

        day_str = day.isoformat()
        hr_values = self._apple_daily_values(
            user_id,
            day_str,
            ("heart_rate", "hr"),
            ("heart_rate", "hr_bpm", "value"),
        )
        hrv_values = self._apple_daily_values(
            user_id,
            day_str,
            ("hrv", "rr", "hrv_rr"),
            ("hr_rr_ms", "rr_ms", "value"),
        )
        return {
            "valid": bool(hr_values or hrv_values),
            "date": day_str,
            "heart_rate_avg": round(_mean(hr_values), 3) if hr_values else None,
            "hrv_rr_ms_avg": round(_mean(hrv_values), 3) if hrv_values else None,
            "heart_rate_samples": len(hr_values),
            "hrv_samples": len(hrv_values),
        }

    def wearable_status(self) -> dict[str, Any]:
        connected = [
            record
            for provider_records in self._wearables.values()
            for record in provider_records.values()
            if record.connected
        ]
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

    def wearable_connect_simulated(self, user_id: str, provider: str) -> dict[str, Any]:
        record = self._ensure_wearable_record(user_id, provider)
        record.client.credentials = OAuthCredentials(
            access_token=f"simulated_{provider}_{uuid.uuid4().hex[:8]}",
            refresh_token=f"simulated_refresh_{uuid.uuid4().hex[:8]}",
            expires_at=time.time() + 86400 * 365,
            scopes=self._wearable_scope_list(provider),
        )
        record.simulated = True
        record.auth_state = "simulated"
        record.connected_at = _now()
        return {"status": "connected", "provider": provider, "simulated": True}

    def wearable_auth_url(self, user_id: str, provider: str, redirect_uri: str) -> dict[str, Any]:
        record = self._ensure_wearable_record(user_id, provider)
        state = f"{provider}:{uuid.uuid4().hex[:8]}"
        record.pending_states.add(state)
        record.auth_state = "pending"
        return {
            "auth_url": record.client.get_auth_url(
                redirect_uri,
                self._wearable_scope_string(provider),
                state=state,
            ),
            "provider": provider,
        }

    def wearable_complete_auth(
        self,
        user_id: str,
        provider: str,
        code: str,
        redirect_uri: str,
        state: str,
    ) -> dict[str, Any]:
        record = self._ensure_wearable_record(user_id, provider)
        if state not in record.pending_states:
            raise ValueError(f"Unknown or expired OAuth state for provider: {provider}")
        record.pending_states.remove(state)
        record.client.credentials = OAuthCredentials(
            access_token=f"oauth_{provider}_{code[:8]}",
            refresh_token=f"refresh_{provider}_{code[:8]}",
            expires_at=time.time() + 3600,
            scopes=self._wearable_scope_list(provider),
        )
        record.simulated = False
        record.auth_state = "authenticated"
        record.connected_at = _now()
        return {
            "status": "authenticated",
            "provider": provider,
            "user_id": user_id,
            "credentials": {
                "access_token": record.client.credentials.access_token,
                "refresh_token": record.client.credentials.refresh_token,
                "expires_at": record.client.credentials.expires_at,
                "redirect_uri": redirect_uri,
                "state": state,
            },
        }

    def wearable_connection_status(self, user_id: str) -> dict[str, Any]:
        provider_records = self._wearables.get(user_id, {})
        return {
            "garmin": self._wearable_connection_payload(provider_records.get("garmin")),
            "whoop": self._wearable_connection_payload(provider_records.get("whoop")),
        }

    def wearable_stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_wearable_connection(user_id, "garmin")
        data: list[dict[str, Any]] = []
        for current_day in self._date_range(days_back):
            for hour in range(24):
                stress = self._garmin_stress_level(user_id, current_day, hour)
                data.append(
                    {
                        "timestamp": _iso(
                            datetime.combine(current_day, dt_time(hour=hour), tzinfo=UTC)
                        ),
                        "stress_level": stress,
                        "category": self._stress_category(stress),
                        "source": "garmin",
                        "body_battery": self._garmin_body_battery_level(
                            user_id,
                            current_day,
                            hour,
                            stress,
                        ),
                    }
                )
        return {"stress_data": data, "count": len(data)}

    def wearable_recovery(self, user_id: str, days_back: int) -> dict[str, Any]:
        provider_records = self._wearables.get(user_id, {})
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
                }
            )
        if whoop is not None and whoop.connected:
            results.extend(self._whoop_recovery_entries(user_id, days_back))
        return {"recovery_data": results, "count": len(results)}

    def wearable_sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        provider_records = self._wearables.get(user_id, {})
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

    def wearable_activity(self, user_id: str, days_back: int) -> dict[str, Any]:
        provider_records = self._wearables.get(user_id, {})
        garmin = provider_records.get("garmin")
        if garmin is None or not garmin.connected:
            return {"activity_data": [], "count": 0}
        results = [
            self._activity_entry(user_id, current_day)
            for current_day in self._date_range(days_back)
        ]
        return {"activity_data": results, "count": len(results)}

    def wearable_strain(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_wearable_connection(user_id, "whoop")
        data = self._whoop_strain_entries(user_id, days_back)
        return {"strain_data": data, "count": len(data)}

    def wearable_readiness(self, user_id: str) -> dict[str, Any]:
        provider_records = self._wearables.get(user_id, {})
        today = _now().date()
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
            "timestamp": _iso(_now()),
        }

    def huawei_status(self) -> dict[str, Any]:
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

    def huawei_connect_simulated(self, user_id: str, device_type: str) -> dict[str, Any]:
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
        self._huawei[user_id] = record
        return {
            "status": "connected",
            "provider": "huawei",
            "simulated": True,
            "device": record.device_payload(),
        }

    def huawei_connection_status(self, user_id: str) -> dict[str, Any]:
        record = self._huawei.get(user_id)
        return {
            "connected": record is not None,
            "provider": "huawei",
            "user_id": user_id,
            "device": record.device_payload() if record else None,
            "auth_state": record.auth_state if record else "not_authenticated",
        }

    def huawei_disconnect(self, user_id: str) -> dict[str, Any]:
        self._huawei.pop(user_id, None)
        return {"status": "disconnected", "user_id": user_id}

    def huawei_auth_url(self, user_id: str, redirect_uri: str) -> dict[str, Any]:
        client = self._huawei.get(user_id)
        if client is None:
            client = HuaweiConnectionRecord(
                user_id=user_id,
                client=HuaweiHealthClient(),
                device_type="watch_gt4",
                simulated=False,
                auth_state="pending",
            )
            self._huawei[user_id] = client
        state = f"{user_id}:{uuid.uuid4().hex[:8]}"
        scopes = "heartrate sleep activity oxygen"
        return {
            "auth_url": client.client.get_auth_url(redirect_uri, scopes, state=state),
            "provider": "huawei",
        }

    def huawei_complete_auth(
        self, user_id: str, code: str, redirect_uri: str, state: str
    ) -> dict[str, Any]:
        client = HuaweiHealthClient()
        client.credentials = OAuthCredentials(
            access_token=f"oauth_{code[:8]}",
            refresh_token=f"refresh_{code[:8]}",
            expires_at=time.time() + 3600,
            scopes=["heartrate", "activity", "sleep", "stress", "spo2"],
        )
        record = HuaweiConnectionRecord(
            user_id=user_id,
            client=client,
            device_type="watch_gt4",
            simulated=False,
            auth_state="authenticated",
        )
        self._huawei[user_id] = record
        return {
            "status": "authenticated",
            "provider": "huawei",
            "user_id": user_id,
            "credentials": {
                "access_token": client.credentials.access_token,
                "refresh_token": client.credentials.refresh_token,
                "expires_at": client.credentials.expires_at,
                "redirect_uri": redirect_uri,
                "state": state,
            },
        }

    def huawei_heart_rate(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_huawei(user_id)
        data = []
        for day_offset in range(days_back):
            current_day = _now() - timedelta(days=day_offset)
            for hour in (6, 9, 12, 18, 22):
                value = self._huawei_value(user_id, day_offset, hour, 54, 94)
                data.append(
                    {
                        "timestamp": _iso(
                            current_day.replace(
                                hour=hour,
                                minute=0,
                                second=0,
                                microsecond=0,
                            )
                        ),
                        "heart_rate_bpm": value,
                    }
                )
        return {"heart_rate_data": data, "count": len(data)}

    def huawei_hrv(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_huawei(user_id)
        data = [
            {
                "timestamp": _iso((_now() - timedelta(days=day_offset)).replace(hour=7, minute=0)),
                "hrv_rmssd_ms": round(self._huawei_value(user_id, day_offset, 1, 24, 68), 3),
                "readiness": round(self._huawei_value(user_id, day_offset, 2, 0.3, 0.95), 3),
            }
            for day_offset in range(days_back)
        ]
        return {"hrv_data": data, "count": len(data)}

    def huawei_stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_huawei(user_id)
        data = [
            {
                "timestamp": _iso((_now() - timedelta(days=day_offset)).replace(hour=14, minute=0)),
                "stress_score": round(self._huawei_value(user_id, day_offset, 3, 18, 74), 3),
            }
            for day_offset in range(days_back)
        ]
        return {"stress_data": data, "count": len(data)}

    def huawei_spo2(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_huawei(user_id)
        data = [
            {
                "timestamp": _iso((_now() - timedelta(days=day_offset)).replace(hour=6, minute=30)),
                "spo2_pct": round(self._huawei_value(user_id, day_offset, 4, 95, 100), 3),
            }
            for day_offset in range(days_back)
        ]
        return {"spo2_data": data, "count": len(data)}

    def huawei_sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_huawei(user_id)
        data = [
            {
                "date": (_now() - timedelta(days=day_offset)).date().isoformat(),
                "sleep_minutes": int(self._huawei_value(user_id, day_offset, 5, 360, 510)),
                "deep_sleep_minutes": int(self._huawei_value(user_id, day_offset, 6, 70, 140)),
                "rem_sleep_minutes": int(self._huawei_value(user_id, day_offset, 7, 60, 130)),
                "sleep_score": round(self._huawei_value(user_id, day_offset, 8, 55, 92), 3),
            }
            for day_offset in range(days_back)
        ]
        return {"sleep_data": data, "count": len(data)}

    def huawei_activity(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_huawei(user_id)
        data = [
            {
                "date": (_now() - timedelta(days=day_offset)).date().isoformat(),
                "steps": int(self._huawei_value(user_id, day_offset, 9, 3500, 16000)),
                "active_calories": int(self._huawei_value(user_id, day_offset, 10, 180, 860)),
                "distance_km": round(self._huawei_value(user_id, day_offset, 11, 2.0, 12.0), 3),
            }
            for day_offset in range(days_back)
        ]
        return {"activity_data": data, "count": len(data)}

    def huawei_workouts(self, user_id: str, days_back: int) -> dict[str, Any]:
        self._require_huawei(user_id)
        workouts = []
        now = _now()
        for day_offset in range(days_back):
            seed = _seed(user_id, "workout", str(day_offset))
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
                        "start_time": _iso(start),
                        "end_time": _iso(start + timedelta(minutes=duration_minutes)),
                        "duration_seconds": duration_minutes * 60,
                        "calories": int(duration_minutes * (6 + seed % 5)),
                    }
                )
        return {"workout_data": workouts, "count": len(workouts)}

    def huawei_daily_summary(self, user_id: str) -> dict[str, Any]:
        self._require_huawei(user_id)
        heart_rate = self.huawei_heart_rate(user_id, 1)["heart_rate_data"]
        hrv = self.huawei_hrv(user_id, 1)["hrv_data"]
        stress = self.huawei_stress(user_id, 1)["stress_data"]
        spo2 = self.huawei_spo2(user_id, 1)["spo2_data"]
        sleep = self.huawei_sleep(user_id, 1)["sleep_data"]
        activity = self.huawei_activity(user_id, 1)["activity_data"]
        return {
            "user_id": user_id,
            "date": _now().date().isoformat(),
            "heart_rate_resting": heart_rate[0]["heart_rate_bpm"] if heart_rate else None,
            "hrv_rmssd_ms": hrv[0]["hrv_rmssd_ms"] if hrv else None,
            "stress_score": stress[0]["stress_score"] if stress else None,
            "spo2_pct": spo2[0]["spo2_pct"] if spo2 else None,
            "sleep_score": sleep[0]["sleep_score"] if sleep else None,
            "steps": activity[0]["steps"] if activity else None,
        }

    def emotibit_status(self) -> dict[str, Any]:
        if self._emotibit is None:
            return {
                "status": "disconnected",
                "simulated_mode": False,
                "device": None,
                "streaming": False,
                "current_values": {
                    "heart_rate": None,
                    "hrv_sdnn": None,
                    "eda": None,
                    "temperature": None,
                    "spo2": None,
                },
                "buffer_sizes": {"ppg": 0, "eda": 0, "snapshots": 0},
            }
        device = {
            "device_id": self._emotibit.device_id,
            "display_name": DEVICE_CATALOG[DeviceType.EMOTIBIT].display_name,
            "connected_at": _iso(self._emotibit.connected_at),
        }
        return {
            "status": "connected" if self._emotibit.connected else "disconnected",
            "simulated_mode": self._emotibit.simulated,
            "device": device,
            "streaming": self._emotibit.streaming,
            "current_values": self._emotibit.current_values,
            "buffer_sizes": {
                "ppg": len(self._emotibit.ppg),
                "eda": len(self._emotibit.eda),
                "snapshots": len(self._emotibit.snapshots),
            },
        }

    async def emotibit_discover(self) -> dict[str, Any]:
        devices = [
            {
                "device_id": "emotibit_sim_001",
                "ip_address": "192.168.1.44",
                "display_name": "EmotiBit Simulated",
            }
        ]
        return {"devices": devices, "count": len(devices)}

    def emotibit_connect_simulated(self) -> dict[str, Any]:
        adapter = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        adapter.connect()
        adapter.start_stream(lambda _data: None)
        self._emotibit = EmotiBitRecord(
            device_id=f"emotibit_{uuid.uuid4().hex[:8]}",
            adapter=adapter,
            simulated=True,
            connected=True,
        )
        self._generate_emotibit_snapshot(force=True)
        return {"status": "connected", "simulated": True, "device_id": self._emotibit.device_id}

    def emotibit_disconnect(self) -> dict[str, Any]:
        if self._emotibit is not None:
            self._emotibit.adapter.disconnect()
            self._emotibit.connected = False
            self._emotibit.streaming = False
        return {"status": "disconnected"}

    def emotibit_start_streaming(self) -> dict[str, Any]:
        record = self._require_emotibit()
        record.streaming = True
        self._generate_emotibit_snapshot(force=True)
        return {"status": "streaming"}

    def emotibit_stop_streaming(self) -> dict[str, Any]:
        record = self._require_emotibit()
        record.streaming = False
        return {"status": "stopped"}

    def emotibit_snapshot(self) -> dict[str, Any]:
        return self._generate_emotibit_snapshot()

    def emotibit_snapshots(self, minutes: int) -> dict[str, Any]:
        record = self._require_emotibit()
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [
            item
            for item in record.snapshots
            if self._parse_ts(item["timestamp"]) >= cutoff
        ]
        return {"snapshots": readings, "count": len(readings), "minutes": minutes}

    def emotibit_ppg(self, seconds: int) -> dict[str, Any]:
        record = self._require_emotibit()
        cutoff = _now() - timedelta(seconds=seconds)
        readings = [item for item in record.ppg if self._parse_ts(item["timestamp"]) >= cutoff]
        return {"ppg_data": readings, "count": len(readings), "seconds": seconds}

    def emotibit_eda(self, minutes: int) -> dict[str, Any]:
        record = self._require_emotibit()
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [item for item in record.eda if self._parse_ts(item["timestamp"]) >= cutoff]
        return {"eda_data": readings, "count": len(readings), "minutes": minutes}

    def emotibit_heart_rate(self, minutes: int) -> dict[str, Any]:
        record = self._require_emotibit()
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [
            item
            for item in record.heart_rate
            if self._parse_ts(item["timestamp"]) >= cutoff
        ]
        return {"heart_rate_data": readings, "count": len(readings), "minutes": minutes}

    def emotibit_stress(self, minutes: int) -> dict[str, Any]:
        record = self._require_emotibit()
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [item for item in record.stress if self._parse_ts(item["timestamp"]) >= cutoff]
        return {"stress_data": readings, "count": len(readings), "minutes": minutes}

    def dexcom_status(self) -> dict[str, Any]:
        latest = self._dexcom.readings[-1] if self._dexcom and self._dexcom.readings else None
        return {
            "service": "dexcom_share",
            "connected": self._dexcom is not None,
            "polling": self._dexcom.polling if self._dexcom else False,
            "region": self._dexcom.region if self._dexcom else None,
            "username": self._dexcom.username_masked if self._dexcom else None,
            "current": latest,
            "api_hint": DexcomClient.AUTH_URL,
        }

    def dexcom_connect(self, username: str, password: str, region: str) -> dict[str, Any]:
        del password
        self._dexcom = DexcomConnectionRecord(
            username_masked=_masked_username(username),
            region=region,
            readings=self._generate_dexcom_readings(24),
        )
        return {
            "status": "connected",
            "provider": "dexcom",
            "region": region,
            "username": self._dexcom.username_masked,
        }

    def dexcom_disconnect(self) -> dict[str, Any]:
        self._dexcom = None
        return {"status": "disconnected"}

    def dexcom_current(self) -> dict[str, Any]:
        record = self._require_dexcom()
        return record.readings[-1]

    def dexcom_readings(self, hours: int) -> dict[str, Any]:
        record = self._require_dexcom()
        readings = self._generate_dexcom_readings(hours)
        record.readings = readings
        summary = self._cgm_reports.summarize(
            [
                GlucoseReading(
                    value_mg_dl=item["value_mg_dl"],
                    timestamp=item["timestamp"],
                    device="dexcom",
                )
                for item in readings
            ]
        )
        return {
            "readings": readings,
            "count": len(readings),
            "hours": hours,
            "summary": asdict(summary) if summary else None,
        }

    def dexcom_start_polling(self, interval: int) -> dict[str, Any]:
        record = self._require_dexcom()
        record.polling = True
        record.polling_interval = interval
        return {"status": "polling", "interval": interval}

    def dexcom_stop_polling(self) -> dict[str, Any]:
        record = self._require_dexcom()
        record.polling = False
        return {"status": "stopped"}

    def _ensure_apple_adapter(self, user_id: str) -> AppleWatchAdapter:
        if user_id not in self._apple_adapters:
            adapter = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
            adapter.start_stream(
                lambda payload, uid=user_id: self._apply_apple_payload(uid, payload)
            )
            self._apple_adapters[user_id] = adapter
        return self._apple_adapters[user_id]

    def _canonical_apple_data_type(self, data_type: str) -> str:
        if data_type in {"heart_rate", "hr"}:
            return "heart_rate"
        if data_type in {"hrv", "rr", "hrv_rr"}:
            return "hrv"
        return data_type

    def _ensure_wearable_record(
        self, user_id: str, provider: str
    ) -> WearableConnectionRecord:
        if provider not in {"garmin", "whoop"}:
            raise ValueError(f"Unsupported wearable provider: {provider}")
        user_records = self._wearables.setdefault(user_id, {})
        record = user_records.get(provider)
        if record is None:
            record = WearableConnectionRecord(
                user_id=user_id,
                provider=provider,
                client=self._new_wearable_client(provider),
                simulated=False,
                auth_state="not_authenticated",
            )
            user_records[provider] = record
        return record

    def _wearable_connection_payload(
        self, record: WearableConnectionRecord | None
    ) -> dict[str, Any]:
        return {
            "connected": bool(record and record.connected),
            "authenticated": bool(record and record.client.is_authenticated),
        }

    def _require_wearable_connection(
        self, user_id: str, provider: str
    ) -> WearableConnectionRecord:
        record = self._wearables.get(user_id, {}).get(provider)
        if record is None or not record.connected:
            raise ValueError(f"{provider.capitalize()} not connected for user")
        return record

    def _new_wearable_client(self, provider: str) -> GarminClient | WhoopCloudClient:
        if provider == "garmin":
            return GarminClient()
        if provider == "whoop":
            return WhoopCloudClient()
        raise ValueError(f"Unsupported wearable provider: {provider}")

    def _wearable_scope_string(self, provider: str) -> str:
        if provider == "garmin":
            return "stress_level sleep_data activity_data"
        if provider == "whoop":
            return "read:recovery read:sleep read:cycles read:workout"
        raise ValueError(f"Unsupported wearable provider: {provider}")

    def _wearable_scope_list(self, provider: str) -> list[str]:
        return self._wearable_scope_string(provider).split()

    def _apple_daily_values(
        self,
        user_id: str,
        day_str: str,
        bucket_names: tuple[str, ...],
        value_fields: tuple[str, ...],
    ) -> list[float]:
        samples = self._apple_samples.get(user_id, {})
        values: list[float] = []
        for bucket_name in bucket_names:
            for item in samples.get(bucket_name, []):
                if not str(item.get("timestamp", "")).startswith(day_str):
                    continue
                for field_name in value_fields:
                    value = item.get(field_name)
                    if value is not None:
                        values.append(float(value))
                        break
        return values

    def _date_range(self, days_back: int) -> list[date]:
        end_date = _now().date()
        start_date = end_date - timedelta(days=days_back)
        total_days = (end_date - start_date).days + 1
        return [start_date + timedelta(days=offset) for offset in range(total_days)]

    def _garmin_stress_level(self, user_id: str, current_day: date, hour: int) -> int:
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
            _seed(user_id, "garmin", "stress", current_day.isoformat(), str(hour)) % 21
        ) - 10
        return max(0, min(100, int(base + variation)))

    def _garmin_body_battery_level(
        self,
        user_id: str,
        current_day: date,
        hour: int,
        stress_level: int | None = None,
    ) -> int:
        if stress_level is None:
            stress_level = self._garmin_stress_level(user_id, current_day, hour)
        offset = (
            _seed(user_id, "garmin", "body_battery", current_day.isoformat(), str(hour)) % 25
        ) - 12
        return max(5, min(100, 100 - stress_level + offset))

    def _stress_category(self, stress_level: int) -> str:
        if stress_level < 25:
            return "rest"
        if stress_level < 50:
            return "low"
        if stress_level < 75:
            return "medium"
        return "high"

    def _recovery_status(self, score: float) -> str:
        if score >= 67:
            return "optimal"
        if score >= 34:
            return "moderate"
        return "low"

    def _readiness_recommendation(self, score: float) -> str:
        if score >= 67:
            return "Great recovery! Ideal for high-intensity sessions."
        if score >= 34:
            return "Moderate recovery. Consider lighter sessions."
        return "Low recovery. Prioritize rest and relaxation."

    def _whoop_recovery_entries(self, user_id: str, days_back: int) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for current_day in self._date_range(days_back):
            raw_score = 33.0 + (
                _seed(user_id, "whoop", "recovery", current_day.isoformat()) % 671
            ) / 10.0
            score = round(min(raw_score, 100.0), 1)
            entries.append(
                {
                    "date": current_day.isoformat(),
                    "score": score,
                    "status": self._recovery_status(score),
                    "hrv_rmssd": round(
                        30.0
                        + (_seed(user_id, "whoop", "hrv", current_day.isoformat()) % 701)
                        / 10.0,
                        1,
                    ),
                    "resting_hr": round(
                        48.0
                        + (
                            _seed(user_id, "whoop", "resting_hr", current_day.isoformat()) % 171
                        )
                        / 10.0,
                        1,
                    ),
                    "respiratory_rate": round(
                        12.0
                        + (
                            _seed(user_id, "whoop", "respiratory", current_day.isoformat()) % 41
                        )
                        / 10.0,
                        1,
                    ),
                    "skin_temp_deviation": round(
                        (
                            _seed(user_id, "whoop", "skin_temp", current_day.isoformat()) % 11
                        )
                        / 10.0
                        - 0.5,
                        2,
                    ),
                    "source": "whoop",
                }
            )
        return entries

    def _sleep_entry(self, provider: str, user_id: str, current_day: date) -> dict[str, Any]:
        total_sleep_seconds = 21600 + (
            _seed(user_id, provider, "sleep_total", current_day.isoformat()) % 10801
        )
        deep_pct = 0.15 + (
            _seed(user_id, provider, "sleep_deep", current_day.isoformat()) % 101
        ) / 1000.0
        rem_pct = 0.20 + (
            _seed(user_id, provider, "sleep_rem", current_day.isoformat()) % 61
        ) / 1000.0
        awake_pct = 0.02 + (
            _seed(user_id, provider, "sleep_awake", current_day.isoformat()) % 61
        ) / 1000.0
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
            + (_seed(user_id, provider, "sleep_score", current_day.isoformat()) % 36),
            "sleep_efficiency": round(
                0.85
                + (
                    _seed(user_id, provider, "sleep_efficiency", current_day.isoformat()) % 131
                )
                / 1000.0,
                3,
            ),
            "avg_hrv": round(
                30.0
                + (_seed(user_id, provider, "sleep_hrv", current_day.isoformat()) % 701) / 10.0,
                1,
            ),
            "avg_hr": round(
                48.0
                + (_seed(user_id, provider, "sleep_hr", current_day.isoformat()) % 171) / 10.0,
                1,
            ),
            "source": provider,
        }

    def _activity_entry(self, user_id: str, current_day: date) -> dict[str, Any]:
        is_weekend = current_day.weekday() >= 5
        base_steps = 8000 if is_weekend else 6000
        steps = base_steps + (
            _seed(user_id, "garmin", "activity_steps", current_day.isoformat()) % 6001
        ) - 2000
        steps = max(2500, steps)
        return {
            "date": current_day.isoformat(),
            "steps": steps,
            "active_calories": int(steps * 0.04),
            "total_calories": 1800 + int(steps * 0.05),
            "active_minutes": max(20, int(steps / 110)),
            "sedentary_minutes": 600
            + (
                _seed(user_id, "garmin", "activity_sedentary", current_day.isoformat()) % 301
            )
            - 100,
            "distance_meters": round(steps * 0.75, 1),
            "distance_km": round(steps * 0.00075, 2),
            "floors_climbed": 5
            + (
                _seed(user_id, "garmin", "activity_floors", current_day.isoformat()) % 21
            ),
            "source": "garmin",
        }

    def _whoop_strain_entries(self, user_id: str, days_back: int) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for current_day in self._date_range(days_back):
            entries.append(
                {
                    "date": current_day.isoformat(),
                    "strain_score": round(
                        4.0
                        + (_seed(user_id, "whoop", "strain", current_day.isoformat()) % 141)
                        / 10.0,
                        1,
                    ),
                    "average_hr": round(
                        60.0
                        + (_seed(user_id, "whoop", "avg_hr", current_day.isoformat()) % 251)
                        / 10.0,
                        1,
                    ),
                    "max_hr": round(
                        120.0
                        + (_seed(user_id, "whoop", "max_hr", current_day.isoformat()) % 651)
                        / 10.0,
                        1,
                    ),
                    "kilojoules": round(
                        5000.0
                        + (
                            _seed(user_id, "whoop", "kilojoules", current_day.isoformat())
                            % 100001
                        )
                        / 10.0,
                        1,
                    ),
                    "source": "whoop",
                }
            )
        return entries

    def _apply_apple_payload(self, user_id: str, payload: dict[str, Any]) -> None:
        for session in self._apple_sessions.values():
            if session.user_id != user_id or session.state != "streaming":
                continue
            if payload.get("hr_bpm") is not None:
                session.heart_rates.append(float(payload["hr_bpm"]))
            if payload.get("hr_rr_ms") is not None:
                session.rr_values_ms.append(float(payload["hr_rr_ms"]))
            session.sample_count += 1

    def _require_apple_session(self, session_id: str) -> AppleWatchSessionRecord:
        session = self._apple_sessions.get(session_id)
        if session is None:
            raise ValueError(f"Session not found: {session_id}")
        return session

    def _require_huawei(self, user_id: str) -> HuaweiConnectionRecord:
        record = self._huawei.get(user_id)
        if record is None:
            raise ValueError("Huawei not connected for user")
        return record

    def _huawei_value(
        self, user_id: str, day_offset: int, slot: int, low: float, high: float
    ) -> float:
        seed = _seed(user_id, str(day_offset), str(slot))
        fraction = (seed % 10_000) / 10_000.0
        return low + (high - low) * fraction

    def _require_emotibit(self) -> EmotiBitRecord:
        if self._emotibit is None or not self._emotibit.connected:
            raise ValueError("EmotiBit not connected")
        return self._emotibit

    def _generate_emotibit_snapshot(self, force: bool = False) -> dict[str, Any]:
        record = self._require_emotibit()
        if not force and not record.streaming and record.snapshots:
            return record.snapshots[-1]

        timestamp = _now()
        phase = len(record.snapshots) + 1
        hr = 62.0 + 6.0 * math.sin(phase / 3.0)
        hrv = 38.0 + 5.0 * math.cos(phase / 4.0)
        eda = 1.2 + 0.25 * math.sin(phase / 5.0)
        temp = 33.1 + 0.2 * math.cos(phase / 6.0)
        spo2 = 97.0 + 0.8 * math.sin(phase / 7.0)
        stress = max(5.0, min(95.0, 48.0 + 14.0 * math.sin(phase / 4.5)))

        record.adapter.ingest(
            {
                "eda": eda,
                "ppg_ir": 1200 + 25 * phase,
                "temp_c": temp,
                "accel": [0.01 * phase, 0.02, 0.98],
            }
        )

        snapshot = {
            "timestamp": _iso(timestamp),
            "heart_rate": round(hr, 3),
            "hrv_sdnn": round(hrv, 3),
            "eda_level": round(eda, 4),
            "temperature": round(temp, 3),
            "spo2": round(spo2, 3),
            "stress_score": round(stress, 3),
        }
        record.current_values = {
            "heart_rate": snapshot["heart_rate"],
            "hrv_sdnn": snapshot["hrv_sdnn"],
            "eda": snapshot["eda_level"],
            "temperature": snapshot["temperature"],
            "spo2": snapshot["spo2"],
        }
        record.snapshots.append(snapshot)
        record.ppg.append({"timestamp": snapshot["timestamp"], "ppg_ir": 1200 + 25 * phase})
        record.eda.append({"timestamp": snapshot["timestamp"], "eda_us": snapshot["eda_level"]})
        record.heart_rate.append(
            {"timestamp": snapshot["timestamp"], "heart_rate_bpm": snapshot["heart_rate"]}
        )
        record.stress.append(
            {
                "timestamp": snapshot["timestamp"],
                "stress_score": snapshot["stress_score"],
            }
        )
        return snapshot

    def _require_dexcom(self) -> DexcomConnectionRecord:
        if self._dexcom is None:
            raise ValueError("Dexcom not connected")
        return self._dexcom

    def _generate_dexcom_readings(self, hours: int) -> list[dict[str, Any]]:
        now = _now()
        points = max(1, hours * 4)
        readings = []
        for index in range(points):
            timestamp = now - timedelta(minutes=15 * (points - index - 1))
            value = 112 + 24 * math.sin(index / 5.0) + 8 * math.cos(index / 3.0)
            rounded = round(value, 1)
            delta = 0.0 if index == 0 else rounded - readings[-1]["value_mg_dl"]
            readings.append(
                {
                    "timestamp": _iso(timestamp),
                    "value_mg_dl": rounded,
                    "trend": self._glucose_trend(delta),
                    "trend_arrow": self._trend_arrow(delta),
                    "status": self._glucose_status(rounded),
                }
            )
        return readings

    def _glucose_trend(self, delta: float) -> str:
        if delta >= 12:
            return "rising_fast"
        if delta >= 4:
            return "rising"
        if delta <= -12:
            return "falling_fast"
        if delta <= -4:
            return "falling"
        return "steady"

    def _trend_arrow(self, delta: float) -> str:
        mapping = {
            "rising_fast": "↑↑",
            "rising": "↑",
            "steady": "→",
            "falling": "↓",
            "falling_fast": "↓↓",
        }
        return mapping[self._glucose_trend(delta)]

    def _glucose_status(self, value: float) -> str:
        if value < 70:
            return "low"
        if value > 180:
            return "high"
        return "in_range"

    def _parse_ts(self, value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


_service: WearablesCompatibilityService | None = None


def get_wearables_compat_service() -> WearablesCompatibilityService:
    global _service
    if _service is None:
        _service = WearablesCompatibilityService()
    return _service
