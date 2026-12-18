# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility
"""Standalone-compatible wearable bridge services backed by FLUCTARA adapters."""

from __future__ import annotations

import hmac
import json
import math
import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from hashlib import sha256
from typing import TYPE_CHECKING, Any, NamedTuple

from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.oauth import OAuthCredentials
from fluctara.devices.wearables.apple_watch import AppleWatchAdapter
from fluctara.devices.wearables.garmin import GarminClient
from fluctara.devices.wearables.huawei import HuaweiHealthClient
from fluctara.devices.wearables.whoop import WhoopCloudClient
from fluctara.devices.wearables_compat_bridges.common import SubjectSummary, unavailable
from fluctara.devices.wearables_compat_bridges.dexcom import DexcomBridge
from fluctara.webhooks.replay_store import (
    REPLAY_ACQUIRED,
    REPLAY_IN_FLIGHT,
    REPLAY_PROCESSED,
    TERRA_PROCESSED_RETENTION_S,
    WEBHOOK_IN_FLIGHT_LEASE_S,
    claim_webhook_replay,
    finish_webhook_delivery,
    release_webhook_delivery,
    reset_webhook_replay_cache,
    signatures_match,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean
else:
    try:
        from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean
    except ImportError:
        _rust_mean = None

_HAS_RUST = _rust_mean is not None


# Terra signs ``t=<unix seconds>,v1=<hex>`` and the payload ``f"{t}.{raw_body}"``.
# https://docs.tryterra.co/destinations/webhooks.md (Manual verification, step 2–4).
# Five minutes is the tolerance Terra's own help centre calls sensible.
TERRA_SIGNATURE_TOLERANCE_S = 300


def reset_terra_replay_cache() -> None:
    """Drop remembered Terra deliveries. Tests use this between cases."""
    reset_webhook_replay_cache("terra")


def _claim_terra_delivery(key: str, now: float) -> tuple[str, str]:
    """Claim this delivery for the in-flight lease.

    The signature tolerance is checked before this call. The lease is short so
    a hard-killed worker does not block the provider's next attempt. The
    processed marker lasts one second past that inclusive window, because a
    later ``t`` is a different delivery and the stores drop a row at
    ``expires_at <= now``.
    """
    claim = claim_webhook_replay(
        "terra",
        key,
        expires_at=now + WEBHOOK_IN_FLIGHT_LEASE_S,
        now=now,
    )
    return claim.state, claim.token


class WebhookDeliveryInProgress(Exception):
    """Another worker is still processing this signed delivery."""


class WebhookConfigurationError(RuntimeError):
    """A webhook cannot be processed because the server is not configured to verify it.

    Raised when an inbound machine-to-machine webhook arrives but the signing secret
    needed to authenticate it is absent from the environment. This is a server-side
    misconfiguration, not a client error, so the route maps it to 503 rather than 400.
    The service refuses to process the webhook (fail-closed) rather than trusting an
    unverifiable payload.
    """


def _now() -> datetime:
    return datetime.now(UTC)


def _retain_nothing(owner: str) -> bool:
    """Keep no webhook readings: the default when no caller decides for the account."""
    del owner
    return False


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _seed(*parts: str) -> int:
    digest = sha256("::".join(parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    if _HAS_RUST:
        return float(_rust_mean(values, [1.0] * len(values)))
    return sum(values) / len(values)


def _numeric_sample_value(value: Any, field: str) -> float:
    """Coerce one pushed HealthKit sample value to float.

    ``apple_push_data`` accepts a free-form client ``list[dict[str, Any]]``
    (Pydantic does not coerce the dict values), so a caller can send a
    non-numeric heart-rate / HRV reading — at the push write site, or a value
    that the write site skips as falsy (``""``) but the daily-summary read then
    floats. Raising ``ValueError`` here lets the route answer 400 instead of
    letting ``float()`` surface a 500. ``float()`` accepts JSON
    ``NaN``/``Infinity`` without raising, so the except guard alone fails open —
    a single stored NaN sample used to turn the whole day's ``heart_rate_avg``
    into NaN. The routes' own valid samples always carry a finite numeric
    value, so those paths are unchanged.
    """
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"sample field '{field}' must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"sample field '{field}' must be finite")
    return result


_RIGHTS_SECRET_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "authorization",
        "challenge",
        "client_secret",
        "credential",
        "credential_id",
        "failure_url",
        "lookup_hash",
        "oauth_token",
        "password",
        "refresh_token",
        "secret",
        "signature",
        "success_url",
        "token",
        "token_hash",
        "url",
    }
)


def _rights_value(value: Any) -> Any:
    """Recursively remove credential-like fields from an authenticated export."""

    if isinstance(value, dict):
        return {
            str(key): _rights_value(nested)
            for key, nested in value.items()
            if str(key).lower() not in _RIGHTS_SECRET_KEYS
            and not str(key).lower().endswith(("_secret", "_token", "_sealed"))
        }
    if isinstance(value, (list, tuple)):
        return [_rights_value(item) for item in value]
    return value


TERRA_SUPPORTED_PROVIDERS = (
    "GARMIN",
    "FITBIT",
    "OURA",
    "WHOOP",
    "POLAR",
    "WITHINGS",
    "APPLE",
    "GOOGLE",
    "SAMSUNG",
    "DEXCOM",
    "EIGHT_SLEEP",
    "PELOTON",
    "SUUNTO",
    "COROS",
    "WAHOO",
    "HUAWEI",
    "XIAOMI",
    "AMAZFIT",
    "FREESTYLELIBRE",
    "CRONOMETER",
    "NUTRACHECK",
    "IFIT",
    "LEZYNE",
    "HAMMERHEAD",
    "ZWIFT",
    "TRAININGPEAKS",
    "TEMPO",
    "TONAL",
    "RENPHO",
    "OMRON",
    "DEXCOMV3",
    "CLUE",
    "HEALTH_MATE",
)

TERRA_PROVIDER_CATEGORIES = {
    "smartwatches": [
        "GARMIN",
        "FITBIT",
        "POLAR",
        "SUUNTO",
        "COROS",
        "SAMSUNG",
        "HUAWEI",
        "XIAOMI",
        "AMAZFIT",
    ],
    "recovery": ["OURA", "WHOOP", "EIGHT_SLEEP"],
    "cgm": ["DEXCOM", "DEXCOMV3", "FREESTYLELIBRE"],
    "fitness_apps": ["APPLE", "GOOGLE", "PELOTON", "ZWIFT", "TRAININGPEAKS", "WAHOO"],
    "nutrition": ["CRONOMETER", "NUTRACHECK"],
    "scales": ["WITHINGS", "RENPHO", "OMRON"],
}

TERRA_DATA_TYPES = ("activity", "sleep", "body", "daily", "nutrition", "menstruation", "athlete")


@dataclass
class AppleWatchDeviceRecord:
    """An Apple Watch registered by a companion app, or a labelled simulated one."""

    user_id: str
    device_id: str
    name: str
    model: str
    os_version: str
    connected: bool = False
    simulated: bool = False
    registered_at: datetime = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        """Return the record's public fields."""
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
    """A watch session and the samples pushed into it."""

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
        """Return the record's public fields."""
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
    """A simulated Huawei connection and its device type."""

    user_id: str
    client: HuaweiHealthClient
    device_type: str
    simulated: bool
    connected_at: datetime = field(default_factory=_now)
    auth_state: str = "authenticated"

    def device_payload(self) -> dict[str, Any]:
        """Return the connection's public device description."""
        return {
            "device_type": self.device_type,
            "display_name": self.device_type.replace("_", " ").title(),
            "provider": "huawei",
            "simulated": self.simulated,
            "connected_at": _iso(self.connected_at),
        }


@dataclass
class EmotiBitRecord:
    """A simulated EmotiBit connection and its generated buffers."""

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
    """A Garmin or WHOOP connection record; only simulated ones can be connected."""

    user_id: str
    provider: str
    client: GarminClient | WhoopCloudClient
    simulated: bool
    auth_state: str
    connected_at: datetime = field(default_factory=_now)
    simulated_scopes: list[str] = field(default_factory=list)

    @property
    def connected(self) -> bool:
        """Report whether a simulated connection is active."""
        # Only simulated connections exist: no provider OAuth exchange is integrated, so a
        # connection is the record's own simulated state and never a provider session.
        return self.auth_state == "simulated" and self.simulated


@dataclass
class TerraUserRecord:
    """A Terra user owned by one account, simulated or authorised by webhook."""

    user_id: str
    provider: str
    reference_id: str | None = None
    scopes: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=_now)
    last_webhook_update: datetime | None = None
    simulated: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return the record's public fields."""
        return {
            "user_id": self.user_id,
            "provider": self.provider,
            "reference_id": self.reference_id,
            "last_webhook_update": _iso(self.last_webhook_update)
            if self.last_webhook_update
            else None,
            "scopes": list(self.scopes),
            "created_at": _iso(self.created_at),
            "simulated": self.simulated,
        }


class _RightsPart(NamedTuple):
    """One provider's answers to a privacy rights request about one subject."""

    summary: Callable[[str], SubjectSummary]
    export: Callable[[str], dict[str, Any]]
    purge: Callable[[str], None]


class WearablesCompatibilityService:
    """In-process state behind the retained wearable compatibility routes."""

    def __init__(self) -> None:
        """Start with no devices, connections, sessions or retained webhooks."""
        self._apple_adapters: dict[str, AppleWatchAdapter] = {}
        self._apple_devices: dict[str, list[AppleWatchDeviceRecord]] = {}
        self._apple_sessions: dict[str, AppleWatchSessionRecord] = {}
        self._apple_samples: dict[str, dict[str, list[dict[str, Any]]]] = {}
        self._wearables: dict[str, dict[str, WearableConnectionRecord]] = {}
        self._huawei: dict[str, HuaweiConnectionRecord] = {}
        self._emotibit: dict[str, EmotiBitRecord] = {}
        self._terra_users: dict[str, TerraUserRecord] = {}
        self._terra_webhooks: dict[str, list[dict[str, Any]]] = {}
        self.dexcom = DexcomBridge()
        """The Dexcom Share bridge; it refuses every data access."""

    def apple_status(self) -> dict[str, Any]:
        """Return registered-device and active-session counts."""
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
        """Register or replace one of the caller's Apple Watches."""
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
        """Connect a simulated Apple Watch, registering one if needed."""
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
        """List the caller's registered watches."""
        return [item.to_dict() for item in self._apple_devices.get(user_id, [])]

    def apple_start_session(
        self, user_id: str, device_id: str, workout_type: str
    ) -> dict[str, Any]:
        """Start a streaming session on one of the caller's watches."""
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

    def apple_stop_session(self, user_id: str, session_id: str) -> dict[str, Any]:
        """Stop one of the caller's sessions."""
        session = self._require_apple_session(user_id, session_id)
        session.state = "stopped"
        session.stopped_at = _now()
        return session.to_dict()

    def apple_get_session_state(self, user_id: str, session_id: str) -> dict[str, Any]:
        """Return a session with its latest pushed heart rate and RR interval."""
        session = self._require_apple_session(user_id, session_id)
        result = session.to_dict()
        result["realtime_metrics"] = {
            "heart_rate_current": session.heart_rates[-1] if session.heart_rates else None,
            "hrv_rr_ms_current": session.rr_values_ms[-1] if session.rr_values_ms else None,
            "sample_count": session.sample_count,
        }
        return result

    def apple_sync_healthkit(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Report retained HealthKit sample counts; no HealthKit request is made."""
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
        """Store pushed HealthKit samples and feed them to active sessions."""
        adapter = self._ensure_apple_adapter(user_id)
        user_store = self._apple_samples.setdefault(user_id, {})
        bucket_name = self._canonical_apple_data_type(data_type)
        bucket = user_store.setdefault(bucket_name, [])

        for sample in samples:
            record = dict(sample)
            timestamp = sample.get("timestamp")
            if timestamp is None:
                record["timestamp"] = _iso(_now())
            payload: dict[str, Any] = {}
            if data_type in {"heart_rate", "hr"}:
                value = sample.get("heart_rate") or sample.get("hr_bpm") or sample.get("value")
                if value is not None:
                    payload["hr_bpm"] = _numeric_sample_value(value, "hr_bpm")
            elif data_type in {"hrv", "rr", "hrv_rr"}:
                value = sample.get("hr_rr_ms") or sample.get("rr_ms") or sample.get("value")
                if value is not None:
                    payload["hr_rr_ms"] = _numeric_sample_value(value, "hr_rr_ms")
            bucket.append(record)
            if payload:
                adapter.ingest(payload)

        return {"status": "received", "count": len(samples)}

    def apple_daily_summary(self, user_id: str, day: date) -> dict[str, Any]:
        """Average one day's pushed heart-rate and RR samples."""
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
        """Count simulated Garmin and WHOOP connections."""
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
        """Connect a simulated Garmin or WHOOP account with placeholder credentials."""
        record = self._ensure_wearable_record(user_id, provider)
        # The simulation lives on the record. A client with no published interface to call
        # holds no credentials, and writing one onto it would make it look connected.
        record.simulated_scopes = self._wearable_scope_list(provider)
        record.simulated = True
        record.auth_state = "simulated"
        record.connected_at = _now()
        return {"status": "connected", "provider": provider, "simulated": True}

    def wearable_auth_url(self, user_id: str, provider: str, redirect_uri: str) -> dict[str, Any]:
        """Refuse to start an OAuth flow that no token exchange could complete."""
        del user_id, redirect_uri
        self._wearable_scope_string(provider)
        raise unavailable(provider, "Provider sign-in")

    def wearable_complete_auth(
        self,
        user_id: str,
        provider: str,
        code: str,
        redirect_uri: str,
        state: str,
    ) -> dict[str, Any]:
        """Refuse an OAuth callback; no code is exchanged and no token is invented."""
        del user_id, code, redirect_uri, state
        self._wearable_scope_string(provider)
        raise unavailable(provider, "Provider sign-in")

    def wearable_connection_status(self, user_id: str) -> dict[str, Any]:
        """Report Garmin and WHOOP connection flags for the caller."""
        provider_records = self._wearables.get(user_id, {})
        return {
            "garmin": self._wearable_connection_payload(provider_records.get("garmin")),
            "whoop": self._wearable_connection_payload(provider_records.get("whoop")),
        }

    def wearable_stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated Garmin stress for each hour of the window."""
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

    def wearable_recovery(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated recovery for the caller's simulated connections."""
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
                    "simulated": True,
                }
            )
        if whoop is not None and whoop.connected:
            results.extend(self._whoop_recovery_entries(user_id, days_back))
        return {"recovery_data": results, "count": len(results)}

    def wearable_sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated sleep for the caller's simulated connections."""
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
        """Generate labelled simulated Garmin activity, or nothing without a connection."""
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
        """Generate labelled simulated WHOOP strain."""
        self._require_wearable_connection(user_id, "whoop")
        data = self._whoop_strain_entries(user_id, days_back)
        return {"strain_data": data, "count": len(data)}

    def wearable_readiness(self, user_id: str) -> dict[str, Any]:
        """Combine simulated body battery and recovery into a labelled readiness score."""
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
            "simulated": True,
        }

    def huawei_status(self) -> dict[str, Any]:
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

    def huawei_connect_simulated(self, user_id: str, device_type: str) -> dict[str, Any]:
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
        self._huawei[user_id] = record
        return {
            "status": "connected",
            "provider": "huawei",
            "simulated": True,
            "device": record.device_payload(),
        }

    def huawei_connection_status(self, user_id: str) -> dict[str, Any]:
        """Report the caller's Huawei connection."""
        record = self._huawei.get(user_id)
        return {
            "connected": record is not None,
            "provider": "huawei",
            "user_id": user_id,
            "device": record.device_payload() if record else None,
            "auth_state": record.auth_state if record else "not_authenticated",
        }

    def huawei_disconnect(self, user_id: str) -> dict[str, Any]:
        """Remove the caller's Huawei connection."""
        self._huawei.pop(user_id, None)
        return {"status": "disconnected", "user_id": user_id}

    def huawei_auth_url(self, user_id: str, redirect_uri: str) -> dict[str, Any]:
        """Refuse to start a Huawei sign-in that no token exchange could complete."""
        del user_id, redirect_uri
        raise unavailable("huawei", "Provider sign-in")

    def huawei_complete_auth(
        self, user_id: str, code: str, redirect_uri: str, state: str
    ) -> dict[str, Any]:
        """Refuse a Huawei callback; no code is exchanged and no token is invented."""
        del user_id, code, redirect_uri, state
        raise unavailable("huawei", "Provider sign-in")

    def huawei_heart_rate(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated heart rate for the window."""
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
                        "simulated": True,
                    }
                )
        return {"heart_rate_data": data, "count": len(data)}

    def huawei_hrv(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated HRV for the window."""
        self._require_huawei(user_id)
        data = [
            {
                "timestamp": _iso((_now() - timedelta(days=day_offset)).replace(hour=7, minute=0)),
                "hrv_rmssd_ms": round(self._huawei_value(user_id, day_offset, 1, 24, 68), 3),
                "readiness": round(self._huawei_value(user_id, day_offset, 2, 0.3, 0.95), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"hrv_data": data, "count": len(data)}

    def huawei_stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated stress for the window."""
        self._require_huawei(user_id)
        data = [
            {
                "timestamp": _iso((_now() - timedelta(days=day_offset)).replace(hour=14, minute=0)),
                "stress_score": round(self._huawei_value(user_id, day_offset, 3, 18, 74), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"stress_data": data, "count": len(data)}

    def huawei_spo2(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated SpO2 for the window."""
        self._require_huawei(user_id)
        data = [
            {
                "timestamp": _iso((_now() - timedelta(days=day_offset)).replace(hour=6, minute=30)),
                "spo2_pct": round(self._huawei_value(user_id, day_offset, 4, 95, 100), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"spo2_data": data, "count": len(data)}

    def huawei_sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated sleep for the window."""
        self._require_huawei(user_id)
        data = [
            {
                "date": (_now() - timedelta(days=day_offset)).date().isoformat(),
                "sleep_minutes": int(self._huawei_value(user_id, day_offset, 5, 360, 510)),
                "deep_sleep_minutes": int(self._huawei_value(user_id, day_offset, 6, 70, 140)),
                "rem_sleep_minutes": int(self._huawei_value(user_id, day_offset, 7, 60, 130)),
                "sleep_score": round(self._huawei_value(user_id, day_offset, 8, 55, 92), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"sleep_data": data, "count": len(data)}

    def huawei_activity(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated activity for the window."""
        self._require_huawei(user_id)
        data = [
            {
                "date": (_now() - timedelta(days=day_offset)).date().isoformat(),
                "steps": int(self._huawei_value(user_id, day_offset, 9, 3500, 16000)),
                "active_calories": int(self._huawei_value(user_id, day_offset, 10, 180, 860)),
                "distance_km": round(self._huawei_value(user_id, day_offset, 11, 2.0, 12.0), 3),
                "simulated": True,
            }
            for day_offset in range(days_back)
        ]
        return {"activity_data": data, "count": len(data)}

    def huawei_workouts(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Generate labelled simulated workouts for the window."""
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
                        "simulated": True,
                    }
                )
        return {"workout_data": workouts, "count": len(workouts)}

    def huawei_daily_summary(self, user_id: str) -> dict[str, Any]:
        """Summarise today's labelled simulated Huawei values."""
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
            "simulated": True,
        }

    def emotibit_status(self, user_id: str) -> dict[str, Any]:
        """Report the caller's EmotiBit state, current values and buffer sizes."""
        record = self._emotibit.get(user_id)
        if record is None:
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
            "device_id": record.device_id,
            "display_name": DEVICE_CATALOG[DeviceType.EMOTIBIT].display_name,
            "connected_at": _iso(record.connected_at),
        }
        return {
            "status": "connected" if record.connected else "disconnected",
            "simulated_mode": record.simulated,
            "device": device,
            "streaming": record.streaming,
            "current_values": record.current_values,
            "buffer_sizes": {
                "ppg": len(record.ppg),
                "eda": len(record.eda),
                "snapshots": len(record.snapshots),
            },
        }

    async def emotibit_discover(self) -> dict[str, Any]:
        """List the single simulated EmotiBit that can be connected.

        A simulated device has no network address, so ``ip_address`` is ``None`` rather than an
        invented private address.
        """
        devices = [
            {
                "device_id": "emotibit_sim_001",
                "ip_address": None,
                "display_name": "EmotiBit Simulated",
                "simulated": True,
            }
        ]
        return {"devices": devices, "count": len(devices)}

    def emotibit_connect_simulated(self, user_id: str) -> dict[str, Any]:
        """Connect a simulated EmotiBit and generate its first snapshot."""
        adapter = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        adapter.open_session()
        adapter.start_stream(lambda _data: None)
        record = EmotiBitRecord(
            device_id=f"emotibit_{uuid.uuid4().hex[:8]}",
            adapter=adapter,
            simulated=True,
            connected=True,
        )
        self._emotibit[user_id] = record
        self._generate_emotibit_snapshot(user_id, force=True)
        return {"status": "connected", "simulated": True, "device_id": record.device_id}

    def emotibit_disconnect(self, user_id: str) -> dict[str, Any]:
        """Disconnect the caller's EmotiBit, if any."""
        record = self._emotibit.get(user_id)
        if record is not None:
            record.adapter.close_session()
            record.connected = False
            record.streaming = False
        return {"status": "disconnected"}

    def emotibit_start_streaming(self, user_id: str) -> dict[str, Any]:
        """Start generating simulated snapshots."""
        record = self._require_emotibit(user_id)
        record.streaming = True
        self._generate_emotibit_snapshot(user_id, force=True)
        return {"status": "streaming"}

    def emotibit_stop_streaming(self, user_id: str) -> dict[str, Any]:
        """Stop generating simulated snapshots."""
        record = self._require_emotibit(user_id)
        record.streaming = False
        return {"status": "stopped"}

    def emotibit_snapshot(self, user_id: str) -> dict[str, Any]:
        """Return the latest or a newly generated simulated snapshot."""
        return self._generate_emotibit_snapshot(user_id)

    def emotibit_snapshots(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated snapshots newer than the cutoff."""
        record = self._require_emotibit(user_id)
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [
            item for item in record.snapshots if self._parse_ts(item["timestamp"]) >= cutoff
        ]
        return {"snapshots": readings, "count": len(readings), "minutes": minutes}

    def emotibit_ppg(self, user_id: str, seconds: int) -> dict[str, Any]:
        """Return simulated PPG values newer than the cutoff."""
        record = self._require_emotibit(user_id)
        cutoff = _now() - timedelta(seconds=seconds)
        readings = [item for item in record.ppg if self._parse_ts(item["timestamp"]) >= cutoff]
        return {"ppg_data": readings, "count": len(readings), "seconds": seconds}

    def emotibit_eda(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated EDA values newer than the cutoff."""
        record = self._require_emotibit(user_id)
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [item for item in record.eda if self._parse_ts(item["timestamp"]) >= cutoff]
        return {"eda_data": readings, "count": len(readings), "minutes": minutes}

    def emotibit_heart_rate(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated heart-rate values newer than the cutoff."""
        record = self._require_emotibit(user_id)
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [
            item for item in record.heart_rate if self._parse_ts(item["timestamp"]) >= cutoff
        ]
        return {"heart_rate_data": readings, "count": len(readings), "minutes": minutes}

    def emotibit_stress(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated stress values newer than the cutoff."""
        record = self._require_emotibit(user_id)
        cutoff = _now() - timedelta(minutes=minutes)
        readings = [item for item in record.stress if self._parse_ts(item["timestamp"]) >= cutoff]
        return {"stress_data": readings, "count": len(readings), "minutes": minutes}

    def terra_status(self) -> dict[str, Any]:
        """Report the Terra bridge, which serves simulated users only."""
        return {
            "service": "TerraUnifiedAPI",
            "version": "1.0.0",
            "status": "simulated_only",
            "simulated_mode": True,
            "connected_users": len(self._terra_users),
            "supported_providers": list(TERRA_SUPPORTED_PROVIDERS),
            "data_types": list(TERRA_DATA_TYPES),
            "api_configured": bool(
                os.getenv("FLUCTARA_TERRA_DEV_ID") and os.getenv("FLUCTARA_TERRA_API_KEY")
            ),
        }

    def terra_providers(self) -> dict[str, Any]:
        """List Terra provider names and categories."""
        return {
            "providers": list(TERRA_SUPPORTED_PROVIDERS),
            "count": len(TERRA_SUPPORTED_PROVIDERS),
            "categories": TERRA_PROVIDER_CATEGORIES,
        }

    def terra_generate_widget(
        self,
        user_id: str,
        providers: list[str] | None,
        success_url: str | None,
        failure_url: str | None,
    ) -> dict[str, Any]:
        """Refuse a Terra widget link; a real link needs a Terra API session."""
        del user_id, success_url, failure_url
        for provider in providers or []:
            self._terra_validate_provider(provider)
        raise unavailable("terra", "Terra connection widget")

    def terra_connect_simulated(self, user_id: str, provider: str) -> dict[str, Any]:
        """Create a simulated Terra user owned by the caller."""
        normalized_provider = self._terra_validate_provider(provider)
        terra_user = TerraUserRecord(
            user_id=f"sim_{uuid.uuid4().hex[:12]}",
            provider=normalized_provider,
            reference_id=user_id,
            scopes=["activity", "sleep", "daily", "body", "nutrition"],
            simulated=True,
        )
        self._terra_users[terra_user.user_id] = terra_user
        return {
            "status": "connected",
            "message": f"Simulated {normalized_provider} user connected",
            "user": terra_user.to_dict(),
        }

    def terra_users(self, caller_id: str) -> dict[str, Any]:
        """List the Terra users the caller owns, oldest first."""
        users = sorted(
            (item for item in self._terra_users.values() if item.reference_id == caller_id),
            key=lambda item: item.created_at,
        )
        return {"count": len(users), "users": [user.to_dict() for user in users]}

    def terra_disconnect_user(self, caller_id: str, terra_user_id: str) -> dict[str, Any]:
        """Remove one of the caller's Terra users and its retained webhooks."""
        # Only the caller who owns the Terra connection (its ``reference_id``)
        # may disconnect it; a foreign or missing id is refused identically.
        record = self._terra_users.get(terra_user_id)
        if record is None or record.reference_id != caller_id:
            raise ValueError(f"Unknown Terra user: {terra_user_id}")
        self._terra_users.pop(terra_user_id, None)
        self._terra_webhooks.pop(terra_user_id, None)
        return {"status": "disconnected", "user_id": terra_user_id}

    def rights_process(
        self,
        operation: str,
        subject_id: str,
        job_id: str,
    ) -> dict[str, Any]:
        """Export owned sensor data or revoke process-local device state.

        Known measurements and connection metadata are included for access and
        portability, while clients, adapters, tokens, secrets and callback URLs
        never cross this boundary. Each provider answers for its own state; this
        method only combines their answers, in a fixed provider order.
        """

        del job_id
        parts = self._rights_parts()
        summaries = [part.summary(subject_id) for part in parts]
        counts = {name: count for summary in summaries for name, count in summary.counts.items()}
        record_count = sum(counts.values())

        if operation in {"access", "portability"}:
            providers: set[str] = set()
            for summary in summaries:
                providers.update(summary.providers)
            artifact: dict[str, Any] = {"providers": sorted(providers), "counts": counts}
            for part in parts:
                artifact.update(part.export(subject_id))
            return {
                "status": "completed",
                "action_code": "device.data_exported",
                "record_count": record_count,
                "artifact": artifact,
            }

        if operation in {"erasure", "withdrawal", "restriction", "objection"}:
            provider_reconciliation_required = any(
                summary.reconciliation_required for summary in summaries
            )
            for part in parts:
                part.purge(subject_id)
            return {
                "status": "delayed"
                if provider_reconciliation_required
                else ("completed" if record_count else "not_applicable"),
                "action_code": "device.local_purge_provider_reconciliation_required"
                if provider_reconciliation_required
                else (
                    "device.local_credentials_purged" if record_count else "device.no_subject_state"
                ),
                "record_count": record_count,
                "next_review_at": "provider_contract_or_token_expiry"
                if provider_reconciliation_required
                else None,
            }

        return {
            "status": "not_applicable",
            "action_code": "device.operation_not_supported",
            "record_count": record_count,
        }

    def _rights_parts(self) -> tuple[_RightsPart, ...]:
        """Return each provider's rights answers in the order their fields appear."""
        return (
            _RightsPart(self._apple_subject_summary, self._apple_export, self._apple_purge),
            _RightsPart(
                self._wearable_subject_summary, self._wearable_export, self._wearable_purge
            ),
            _RightsPart(self._huawei_subject_summary, self._huawei_export, self._huawei_purge),
            _RightsPart(
                self._emotibit_subject_summary, self._emotibit_export, self._emotibit_purge
            ),
            _RightsPart(self._terra_subject_summary, self._terra_export, self._terra_purge),
        )

    def _apple_session_ids(self, subject_id: str) -> set[str]:
        """Return the ids of the subject's watch sessions."""
        return {
            session_id
            for session_id, record in self._apple_sessions.items()
            if record.user_id == subject_id
        }

    def _apple_subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's watch adapter, watches, sessions and HealthKit sample groups.

        A real watch or an open adapter means a provider-side link the purge cannot reach.
        """
        return SubjectSummary(
            providers=frozenset({"APPLE"})
            if subject_id in self._apple_adapters or subject_id in self._apple_devices
            else frozenset(),
            counts={
                "apple_adapters": int(subject_id in self._apple_adapters),
                "apple_devices": len(self._apple_devices.get(subject_id, [])),
                "apple_sessions": len(self._apple_session_ids(subject_id)),
                "apple_sample_groups": sum(
                    len(samples) for samples in self._apple_samples.get(subject_id, {}).values()
                ),
            },
            reconciliation_required=subject_id in self._apple_adapters
            or any(
                not getattr(record, "simulated", False)
                for record in self._apple_devices.get(subject_id, [])
            ),
        )

    def _apple_export(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's watches, sessions and pushed samples without credentials."""
        return {
            "apple_devices": [
                _rights_value(record.to_dict())
                for record in self._apple_devices.get(subject_id, [])
                if hasattr(record, "to_dict")
            ],
            "apple_sessions": [
                _rights_value(self._apple_sessions[session_id].to_dict())
                for session_id in sorted(self._apple_session_ids(subject_id))
                if hasattr(self._apple_sessions[session_id], "to_dict")
            ],
            "apple_samples": _rights_value(self._apple_samples.get(subject_id, {})),
        }

    def _apple_purge(self, subject_id: str) -> None:
        """Drop the subject's watch adapter, watches, samples and sessions."""
        session_ids = self._apple_session_ids(subject_id)
        self._apple_adapters.pop(subject_id, None)
        self._apple_devices.pop(subject_id, None)
        self._apple_samples.pop(subject_id, None)
        for session_id in session_ids:
            self._apple_sessions.pop(session_id, None)

    def _wearable_subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's Garmin and WHOOP connections; a real one needs reconciliation."""
        records = self._wearables.get(subject_id, {}).values()
        return SubjectSummary(
            providers=frozenset(record.provider for record in records),
            counts={"wearable_connections": len(self._wearables.get(subject_id, {}))},
            reconciliation_required=any(
                not getattr(record, "simulated", False) for record in records
            ),
        )

    def _wearable_export(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's Garmin and WHOOP connection metadata, never a client or token."""
        return {
            "wearable_connections": [
                {
                    "provider": record.provider,
                    "simulated": record.simulated,
                    "auth_state": record.auth_state,
                    "connected_at": _iso(record.connected_at),
                }
                for record in self._wearables.get(subject_id, {}).values()
                if all(
                    hasattr(record, field_name)
                    for field_name in ("provider", "simulated", "auth_state", "connected_at")
                )
            ]
        }

    def _wearable_purge(self, subject_id: str) -> None:
        """Drop the subject's Garmin and WHOOP connections."""
        self._wearables.pop(subject_id, None)

    def _huawei_subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's Huawei connection; a real one needs reconciliation."""
        record = self._huawei.get(subject_id)
        return SubjectSummary(
            providers=frozenset({"HUAWEI"}) if subject_id in self._huawei else frozenset(),
            counts={"huawei_connections": int(subject_id in self._huawei)},
            reconciliation_required=record is not None and not getattr(record, "simulated", False),
        )

    def _huawei_export(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's Huawei device payload without credentials."""
        huawei = self._huawei.get(subject_id)
        return {
            "huawei": _rights_value(huawei.device_payload())
            if huawei is not None and hasattr(huawei, "device_payload")
            else None
        }

    def _huawei_purge(self, subject_id: str) -> None:
        """Drop the subject's Huawei connection."""
        self._huawei.pop(subject_id, None)

    def _emotibit_subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's simulated EmotiBit, which never needs reconciliation."""
        return SubjectSummary(
            providers=frozenset({"EMOTIBIT"}) if subject_id in self._emotibit else frozenset(),
            counts={"emotibit_connections": int(subject_id in self._emotibit)},
            reconciliation_required=False,
        )

    def _emotibit_export(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's EmotiBit state and generated buffers."""
        emotibit = self._emotibit.get(subject_id)
        return {
            "emotibit": _rights_value(
                {
                    "simulated": getattr(emotibit, "simulated", None),
                    "connected": getattr(emotibit, "connected", None),
                    "streaming": getattr(emotibit, "streaming", None),
                    "snapshots": getattr(emotibit, "snapshots", []),
                    "ppg": getattr(emotibit, "ppg", []),
                    "eda": getattr(emotibit, "eda", []),
                    "heart_rate": getattr(emotibit, "heart_rate", []),
                    "stress": getattr(emotibit, "stress", []),
                    "current_values": getattr(emotibit, "current_values", {}),
                }
            )
            if emotibit is not None
            else None
        }

    def _emotibit_purge(self, subject_id: str) -> None:
        """Drop the subject's EmotiBit connection and its buffers."""
        self._emotibit.pop(subject_id, None)

    def _terra_ids_of(self, subject_id: str) -> set[str]:
        """Return the Terra user ids whose connection belongs to the subject."""
        return {
            terra_id
            for terra_id, record in self._terra_users.items()
            if record.reference_id == subject_id
        }

    def _terra_subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's Terra connections and retained webhook events."""
        terra_ids = self._terra_ids_of(subject_id)
        return SubjectSummary(
            providers=frozenset(self._terra_users[terra_id].provider for terra_id in terra_ids),
            counts={
                "terra_connections": len(terra_ids),
                "terra_webhook_events": sum(
                    len(self._terra_webhooks.get(terra_id, [])) for terra_id in terra_ids
                ),
            },
            reconciliation_required=any(
                not self._terra_users[terra_id].simulated for terra_id in terra_ids
            ),
        )

    def _terra_export(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's Terra connections and retained webhook events."""
        terra_ids = sorted(self._terra_ids_of(subject_id))
        return {
            "terra_users": [
                _rights_value(self._terra_users[terra_id].to_dict()) for terra_id in terra_ids
            ],
            "terra_webhooks": _rights_value(
                {terra_id: self._terra_webhooks.get(terra_id, []) for terra_id in terra_ids}
            ),
        }

    def _terra_purge(self, subject_id: str) -> None:
        """Drop the subject's Terra connections and their retained webhook events."""
        for terra_id in self._terra_ids_of(subject_id):
            self._terra_users.pop(terra_id, None)
            self._terra_webhooks.pop(terra_id, None)

    def terra_sleep(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated sleep for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_sleep_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "sleep", "count": len(data), "data": data}

    def terra_daily(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated daily data for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_daily_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "daily", "count": len(data), "data": data}

    def terra_activity(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated activity for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_activity_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "activity", "count": len(data), "data": data}

    def terra_body(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated body data for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_body_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "body", "count": len(data), "data": data}

    def terra_nutrition(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated nutrition for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_nutrition_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "nutrition", "count": len(data), "data": data}

    def terra_comprehensive(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Combine every simulated data type for a simulated Terra user."""
        end = end_date or start_date
        sleep = self.terra_sleep(caller_id, user_id, start_date, end)
        daily = self.terra_daily(caller_id, user_id, start_date, end)
        activity = self.terra_activity(caller_id, user_id, start_date, end)
        body = self.terra_body(caller_id, user_id, start_date, end)
        return {
            "user_id": user_id,
            "date_range": {"start": start_date.isoformat(), "end": end.isoformat()},
            "sleep": {"count": sleep["count"], "data": sleep["data"]},
            "daily": {"count": daily["count"], "data": daily["data"]},
            "activity": {"count": activity["count"], "data": activity["data"]},
            "body": {"count": body["count"], "data": body["data"]},
        }

    def terra_process_webhook(
        self,
        payload: str,
        signature: str,
        *,
        may_retain: Callable[[str], bool] = _retain_nothing,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Verify a Terra webhook's signature, track auth and deauth events, and retain it.

        The event is retained only for a connection owned by an account (its ``reference_id``,
        from the known Terra user or else from the event) for which ``may_retain`` says yes;
        the route passes the account's biometric choice. The default keeps nothing. A
        ``deauth`` or ``access_revoked`` event removes the Terra user together with the events
        retained for it, which no account could reach once the user is gone. A verified
        delivery that was already processed returns ``already processed`` and does not run
        the handler again. An invalid signature raises ``ValueError``.
        """
        if not payload.strip():
            raise ValueError("Invalid Terra webhook payload")
        signing_secret = os.getenv("FLUCTARA_TERRA_SIGNING_SECRET")
        if not signing_secret:
            raise WebhookConfigurationError(
                "Terra webhook signing secret is not configured; refusing to process "
                "an unverifiable webhook"
            )
        state, delivery_key, token, signed_at = self._terra_delivery_state(
            payload, signature, signing_secret, now=now
        )
        if state == REPLAY_IN_FLIGHT:
            raise WebhookDeliveryInProgress()
        if state == REPLAY_PROCESSED:
            return {"detail": "already processed", "ok": True, "provider": "terra"}
        if state != REPLAY_ACQUIRED:
            raise ValueError("Invalid webhook signature")
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            release_webhook_delivery("terra", delivery_key, token)
            raise ValueError("Invalid Terra webhook payload") from exc

        try:
            event_type = str(data.get("type") or "unknown")
            user = data.get("user") or {}
            user_id = str(user.get("user_id") or "")
            provider = str(user.get("provider") or "UNKNOWN").upper()
            timestamp = _now()

            known = self._terra_users.get(user_id)
            owner = known.reference_id if known is not None else user.get("reference_id")
            retained = bool(user_id and isinstance(owner, str) and owner and may_retain(owner))
            if retained:
                self._terra_webhooks.setdefault(user_id, []).append(
                    {
                        "event_type": event_type,
                        "timestamp": _iso(timestamp),
                        "data": data,
                    }
                )

            if event_type == "auth" and user_id:
                normalized_provider = (
                    provider if provider in TERRA_SUPPORTED_PROVIDERS else "GARMIN"
                )
                existing = self._terra_users.get(user_id)
                self._terra_users[user_id] = TerraUserRecord(
                    user_id=user_id,
                    provider=normalized_provider,
                    reference_id=user.get("reference_id"),
                    scopes=list(
                        user.get("scopes") or ["activity", "sleep", "daily", "body", "nutrition"]
                    ),
                    created_at=existing.created_at if existing else timestamp,
                    last_webhook_update=timestamp,
                )
            elif event_type in {"deauth", "access_revoked"} and user_id:
                self._terra_users.pop(user_id, None)
                self._terra_webhooks.pop(user_id, None)
                retained = False
            elif user_id and user_id in self._terra_users:
                self._terra_users[user_id].last_webhook_update = timestamp

            result = {
                "event_type": event_type,
                "user_id": user_id,
                "provider": provider if provider != "UNKNOWN" else user.get("provider"),
                "data_type": data.get("type"),
                "processed_at": _iso(timestamp),
                # Reaching here means both the secret and the signature checks passed
                # (either raises otherwise), so the payload is always verified.
                "signature_verified": True,
                "retained": retained,
            }
        except Exception:
            release_webhook_delivery("terra", delivery_key, token)
            raise
        observed_at = time.time() if now is None else now
        # signed_at + tolerance + 1. The window includes t+300, and the stores
        # prune a row whose expires_at is less than or equal to now.
        finish_webhook_delivery(
            "terra",
            delivery_key,
            expires_at=float(signed_at) + TERRA_PROCESSED_RETENTION_S,
            now=observed_at,
        )
        return result

    def forget_biometric(self, user_id: str) -> int:
        """Drop ``user_id``'s readings; returns how many samples, sessions and events went.

        Removes the HealthKit samples the companion app pushed, the watch sessions with the
        heart rates and RR intervals fed into them, and the Terra webhook events retained for
        the account's Terra connections. Registered watches and provider connections stay:
        they are connected-device records, not readings. Simulated providers generate their
        values from a seed and hold none of a person's.
        """
        return self._apple_forget_readings(user_id) + self._terra_forget_readings(user_id)

    def _apple_forget_readings(self, user_id: str) -> int:
        """Drop the subject's pushed HealthKit samples and watch sessions; return how many went."""
        forgotten = sum(len(group) for group in self._apple_samples.pop(user_id, {}).values())
        sessions = [sid for sid, item in self._apple_sessions.items() if item.user_id == user_id]
        for sid in sessions:
            del self._apple_sessions[sid]
        return forgotten + len(sessions)

    def _terra_forget_readings(self, user_id: str) -> int:
        """Drop the retained webhook events of the subject's Terra connections; return how many."""
        forgotten = 0
        for terra_id, record in self._terra_users.items():
            if record.reference_id == user_id:
                forgotten += len(self._terra_webhooks.pop(terra_id, []))
        return forgotten

    def _ensure_apple_adapter(self, user_id: str) -> AppleWatchAdapter:
        if user_id not in self._apple_adapters:
            adapter = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
            uid = user_id

            def _on_payload(payload: dict[str, Any], uid: str = uid) -> None:
                self._apply_apple_payload(uid, payload)

            adapter.start_stream(_on_payload)
            self._apple_adapters[user_id] = adapter
        return self._apple_adapters[user_id]

    def _canonical_apple_data_type(self, data_type: str) -> str:
        if data_type in {"heart_rate", "hr"}:
            return "heart_rate"
        if data_type in {"hrv", "rr", "hrv_rr"}:
            return "hrv"
        return data_type

    def _ensure_wearable_record(self, user_id: str, provider: str) -> WearableConnectionRecord:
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

    def _require_wearable_connection(self, user_id: str, provider: str) -> WearableConnectionRecord:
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
                        values.append(_numeric_sample_value(value, field_name))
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
            raw_score = (
                33.0 + (_seed(user_id, "whoop", "recovery", current_day.isoformat()) % 671) / 10.0
            )
            score = round(min(raw_score, 100.0), 1)
            entries.append(
                {
                    "date": current_day.isoformat(),
                    "score": score,
                    "status": self._recovery_status(score),
                    "hrv_rmssd": round(
                        30.0
                        + (_seed(user_id, "whoop", "hrv", current_day.isoformat()) % 701) / 10.0,
                        1,
                    ),
                    "resting_hr": round(
                        48.0
                        + (_seed(user_id, "whoop", "resting_hr", current_day.isoformat()) % 171)
                        / 10.0,
                        1,
                    ),
                    "respiratory_rate": round(
                        12.0
                        + (_seed(user_id, "whoop", "respiratory", current_day.isoformat()) % 41)
                        / 10.0,
                        1,
                    ),
                    "skin_temp_deviation": round(
                        (_seed(user_id, "whoop", "skin_temp", current_day.isoformat()) % 11) / 10.0
                        - 0.5,
                        2,
                    ),
                    "source": "whoop",
                    "simulated": True,
                }
            )
        return entries

    def _sleep_entry(self, provider: str, user_id: str, current_day: date) -> dict[str, Any]:
        total_sleep_seconds = 21600 + (
            _seed(user_id, provider, "sleep_total", current_day.isoformat()) % 10801
        )
        deep_pct = (
            0.15 + (_seed(user_id, provider, "sleep_deep", current_day.isoformat()) % 101) / 1000.0
        )
        rem_pct = (
            0.20 + (_seed(user_id, provider, "sleep_rem", current_day.isoformat()) % 61) / 1000.0
        )
        awake_pct = (
            0.02 + (_seed(user_id, provider, "sleep_awake", current_day.isoformat()) % 61) / 1000.0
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
            + (_seed(user_id, provider, "sleep_score", current_day.isoformat()) % 36),
            "sleep_efficiency": round(
                0.85
                + (_seed(user_id, provider, "sleep_efficiency", current_day.isoformat()) % 131)
                / 1000.0,
                3,
            ),
            "avg_hrv": round(
                30.0
                + (_seed(user_id, provider, "sleep_hrv", current_day.isoformat()) % 701) / 10.0,
                1,
            ),
            "avg_hr": round(
                48.0 + (_seed(user_id, provider, "sleep_hr", current_day.isoformat()) % 171) / 10.0,
                1,
            ),
            "source": provider,
            "simulated": True,
        }

    def _activity_entry(self, user_id: str, current_day: date) -> dict[str, Any]:
        is_weekend = current_day.weekday() >= 5
        base_steps = 8000 if is_weekend else 6000
        steps = (
            base_steps
            + (_seed(user_id, "garmin", "activity_steps", current_day.isoformat()) % 6001)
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
            + (_seed(user_id, "garmin", "activity_sedentary", current_day.isoformat()) % 301)
            - 100,
            "distance_meters": round(steps * 0.75, 1),
            "distance_km": round(steps * 0.00075, 2),
            "floors_climbed": 5
            + (_seed(user_id, "garmin", "activity_floors", current_day.isoformat()) % 21),
            "source": "garmin",
            "simulated": True,
        }

    def _whoop_strain_entries(self, user_id: str, days_back: int) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for current_day in self._date_range(days_back):
            entries.append(
                {
                    "date": current_day.isoformat(),
                    "strain_score": round(
                        4.0
                        + (_seed(user_id, "whoop", "strain", current_day.isoformat()) % 141) / 10.0,
                        1,
                    ),
                    "average_hr": round(
                        60.0
                        + (_seed(user_id, "whoop", "avg_hr", current_day.isoformat()) % 251) / 10.0,
                        1,
                    ),
                    "max_hr": round(
                        120.0
                        + (_seed(user_id, "whoop", "max_hr", current_day.isoformat()) % 651) / 10.0,
                        1,
                    ),
                    "kilojoules": round(
                        5000.0
                        + (_seed(user_id, "whoop", "kilojoules", current_day.isoformat()) % 100001)
                        / 10.0,
                        1,
                    ),
                    "source": "whoop",
                    "simulated": True,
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

    def _require_apple_session(self, user_id: str, session_id: str) -> AppleWatchSessionRecord:
        # A watch session belongs to the user who started it; a non-owner is
        # refused as if it were missing so session ids cannot be probed.
        session = self._apple_sessions.get(session_id)
        if session is None or session.user_id != user_id:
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

    def _require_emotibit(self, user_id: str) -> EmotiBitRecord:
        record = self._emotibit.get(user_id)
        if record is None or not record.connected:
            raise ValueError("EmotiBit not connected")
        return record

    def _generate_emotibit_snapshot(self, user_id: str, force: bool = False) -> dict[str, Any]:
        record = self._require_emotibit(user_id)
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

        snapshot: dict[str, Any] = {
            "timestamp": _iso(timestamp),
            "heart_rate": round(hr, 3),
            "hrv_sdnn": round(hrv, 3),
            "eda_level": round(eda, 4),
            "temperature": round(temp, 3),
            "spo2": round(spo2, 3),
            "stress_score": round(stress, 3),
            "simulated": True,
        }
        record.current_values = {
            "heart_rate": float(snapshot["heart_rate"]),
            "hrv_sdnn": float(snapshot["hrv_sdnn"]),
            "eda": float(snapshot["eda_level"]),
            "temperature": float(snapshot["temperature"]),
            "spo2": float(snapshot["spo2"]),
        }
        record.snapshots.append(snapshot)
        stamp = {"timestamp": snapshot["timestamp"], "simulated": True}
        record.ppg.append(stamp | {"ppg_ir": 1200 + 25 * phase})
        record.eda.append(stamp | {"eda_us": snapshot["eda_level"]})
        record.heart_rate.append(stamp | {"heart_rate_bpm": snapshot["heart_rate"]})
        record.stress.append(stamp | {"stress_score": snapshot["stress_score"]})
        return snapshot

    def _terra_validate_provider(self, provider: str) -> str:
        normalized = provider.strip().replace(" ", "_").upper()
        normalized = normalized.replace("FREESTYLE_LIBRE", "FREESTYLELIBRE")
        normalized = normalized.replace("DEXCOM_V3", "DEXCOMV3")
        if normalized not in TERRA_SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported Terra provider: {provider}")
        return normalized

    def _require_terra_user(self, caller_id: str, terra_user_id: str) -> TerraUserRecord:
        # A Terra connection's data is confined to the caller who owns it (its
        # ``reference_id``); a foreign or unknown id is refused identically so a
        # Terra user id cannot be probed for existence across accounts.
        user = self._terra_users.get(terra_user_id)
        if user is None or user.reference_id != caller_id:
            raise ValueError(f"Unknown Terra user: {terra_user_id}")
        if not user.simulated:
            # Webhook payloads are retained, but no Terra API retrieval converts them.
            raise unavailable("terra", "Terra data retrieval")
        return user

    def _terra_dates(self, start_date: date, end_date: date | None) -> list[date]:
        end = end_date or start_date
        if end < start_date:
            raise ValueError("end_date must be on or after start_date")
        return [
            start_date + timedelta(days=offset) for offset in range((end - start_date).days + 1)
        ]

    def _terra_identity(self, terra_user: TerraUserRecord) -> str:
        return terra_user.reference_id or terra_user.user_id

    def _terra_float(
        self,
        terra_user: TerraUserRecord,
        current_day: date,
        metric: str,
        low: float,
        high: float,
    ) -> float:
        identity = self._terra_identity(terra_user)
        fraction = (
            _seed(identity, "terra", terra_user.provider, current_day.isoformat(), metric) % 10_000
        ) / 10_000.0
        return low + (high - low) * fraction

    def _terra_sleep_entry(self, terra_user: TerraUserRecord, current_day: date) -> dict[str, Any]:
        start_hour = 22 + int(
            self._terra_float(terra_user, current_day, "sleep_start_hour", 0, 1.99)
        )
        start_minute = int(
            self._terra_float(terra_user, current_day, "sleep_start_minute", 0, 59.99)
        )
        duration_hours = self._terra_float(terra_user, current_day, "sleep_duration", 6.4, 8.7)
        start_time = datetime.combine(
            current_day - timedelta(days=1),
            dt_time(hour=start_hour, minute=start_minute),
            tzinfo=UTC,
        )
        duration_seconds = int(duration_hours * 3600)
        end_time = start_time + timedelta(seconds=duration_seconds)
        deep_pct = self._terra_float(terra_user, current_day, "sleep_deep", 0.15, 0.24)
        rem_pct = self._terra_float(terra_user, current_day, "sleep_rem", 0.18, 0.26)
        awake_pct = self._terra_float(terra_user, current_day, "sleep_awake", 0.04, 0.1)
        deep_seconds = int(duration_seconds * deep_pct)
        rem_seconds = int(duration_seconds * rem_pct)
        awake_seconds = int(duration_seconds * awake_pct)
        light_seconds = max(0, duration_seconds - deep_seconds - rem_seconds - awake_seconds)
        avg_hr = round(self._terra_float(terra_user, current_day, "sleep_avg_hr", 50, 64), 1)
        min_hr = max(
            36, int(avg_hr - self._terra_float(terra_user, current_day, "sleep_min_hr", 4, 11))
        )
        max_hr = int(avg_hr + self._terra_float(terra_user, current_day, "sleep_max_hr", 9, 19))
        return {
            "start_time": _iso(start_time),
            "end_time": _iso(end_time),
            "duration_seconds": duration_seconds,
            "duration_hours": round(duration_seconds / 3600, 2),
            "sleep_efficiency": round(
                self._terra_float(terra_user, current_day, "sleep_efficiency", 85, 96), 1
            ),
            "stages": {
                "awake_seconds": awake_seconds,
                "light_seconds": light_seconds,
                "deep_seconds": deep_seconds,
                "rem_seconds": rem_seconds,
            },
            "respiratory_rate": round(
                self._terra_float(terra_user, current_day, "sleep_resp", 12, 17), 1
            ),
            "heart_rate": {"avg": avg_hr, "min": min_hr, "max": max_hr},
            "avg_hrv_rmssd": round(
                self._terra_float(terra_user, current_day, "sleep_hrv", 28, 78), 1
            ),
            "temperature_delta": round(
                self._terra_float(terra_user, current_day, "sleep_temp_delta", -0.5, 0.6),
                2,
            ),
            "spo2_avg": round(self._terra_float(terra_user, current_day, "sleep_spo2", 95, 99), 1),
            "sleep_score": int(self._terra_float(terra_user, current_day, "sleep_score", 70, 95)),
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_daily_entry(self, terra_user: TerraUserRecord, current_day: date) -> dict[str, Any]:
        steps = int(self._terra_float(terra_user, current_day, "daily_steps", 4500, 16500))
        distance_meters = round(
            steps * self._terra_float(terra_user, current_day, "daily_stride", 0.68, 0.82), 1
        )
        calories_total = round(
            self._terra_float(terra_user, current_day, "daily_cal_total", 1800, 3000), 1
        )
        calories_active = round(
            self._terra_float(terra_user, current_day, "daily_cal_active", 250, 900), 1
        )
        calories_bmr = round(max(1200.0, calories_total - calories_active), 1)
        active_duration_seconds = int(
            self._terra_float(terra_user, current_day, "daily_active_sec", 1800, 7800)
        )
        low_intensity = int(
            active_duration_seconds
            * self._terra_float(terra_user, current_day, "daily_low_pct", 0.35, 0.55)
        )
        medium_intensity = int(
            active_duration_seconds
            * self._terra_float(terra_user, current_day, "daily_medium_pct", 0.2, 0.35)
        )
        high_intensity = max(0, active_duration_seconds - low_intensity - medium_intensity)
        avg_hr = round(self._terra_float(terra_user, current_day, "daily_avg_hr", 62, 88), 1)
        return {
            "date": current_day.isoformat(),
            "steps": steps,
            "distance_meters": distance_meters,
            "distance_km": round(distance_meters / 1000, 2),
            "calories": {
                "total": calories_total,
                "active": calories_active,
                "bmr": calories_bmr,
            },
            "activity_duration": {
                "total_seconds": active_duration_seconds,
                "low_intensity_seconds": low_intensity,
                "medium_intensity_seconds": medium_intensity,
                "high_intensity_seconds": high_intensity,
            },
            "heart_rate": {
                "resting": int(self._terra_float(terra_user, current_day, "daily_rest_hr", 48, 70)),
                "avg": avg_hr,
                "max": int(self._terra_float(terra_user, current_day, "daily_max_hr", 118, 182)),
                "min": int(self._terra_float(terra_user, current_day, "daily_min_hr", 42, 58)),
            },
            "hrv": {
                "avg_rmssd": round(
                    self._terra_float(terra_user, current_day, "daily_hrv_rmssd", 28, 78), 1
                ),
                "avg_sdnn": round(
                    self._terra_float(terra_user, current_day, "daily_hrv_sdnn", 38, 98), 1
                ),
            },
            "stress": {
                "avg": int(self._terra_float(terra_user, current_day, "daily_stress_avg", 18, 58)),
                "max": int(self._terra_float(terra_user, current_day, "daily_stress_max", 52, 90)),
            },
            "scores": {
                "recovery": int(
                    self._terra_float(terra_user, current_day, "daily_recovery", 58, 96)
                ),
                "readiness": int(
                    self._terra_float(terra_user, current_day, "daily_readiness", 60, 94)
                ),
                "body_battery": int(
                    self._terra_float(terra_user, current_day, "daily_body_battery", 35, 100)
                ),
            },
            "spo2_avg": round(self._terra_float(terra_user, current_day, "daily_spo2", 95, 99), 1),
            "respiratory_rate_avg": round(
                self._terra_float(terra_user, current_day, "daily_resp", 13, 19), 1
            ),
            "floors_climbed": int(
                self._terra_float(terra_user, current_day, "daily_floors", 2, 28)
            ),
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_activity_entry(
        self, terra_user: TerraUserRecord, current_day: date
    ) -> dict[str, Any]:
        activity_types = (
            ("running", "Run"),
            ("walking", "Walk"),
            ("cycling", "Ride"),
            ("strength_training", "Strength"),
            ("yoga", "Yoga"),
        )
        index = _seed(
            self._terra_identity(terra_user),
            "terra",
            terra_user.provider,
            current_day.isoformat(),
            "activity_type",
        ) % len(activity_types)
        activity_type, activity_name = activity_types[index]
        duration_seconds = int(
            self._terra_float(terra_user, current_day, "activity_duration", 1800, 5400)
        )
        distance_meters = round(
            self._terra_float(terra_user, current_day, "activity_distance", 0, 22000)
            if activity_type not in {"strength_training", "yoga"}
            else 0.0,
            1,
        )
        start_time = datetime.combine(
            current_day,
            dt_time(
                hour=int(self._terra_float(terra_user, current_day, "activity_hour", 6, 19.99)),
                minute=int(self._terra_float(terra_user, current_day, "activity_minute", 0, 59.99)),
            ),
            tzinfo=UTC,
        )
        avg_speed_kmh = (
            round(
                distance_meters / 1000 / max(duration_seconds / 3600, 1 / 3600),
                2,
            )
            if distance_meters
            else None
        )
        avg_pace = round(60 / avg_speed_kmh, 2) if avg_speed_kmh else None
        return {
            "start_time": _iso(start_time),
            "end_time": _iso(start_time + timedelta(seconds=duration_seconds)),
            "activity_type": activity_type,
            "activity_name": activity_name,
            "duration_seconds": duration_seconds,
            "distance_meters": distance_meters,
            "distance_km": round(distance_meters / 1000, 2) if distance_meters else None,
            "calories_burned": round(
                self._terra_float(terra_user, current_day, "activity_calories", 180, 780), 1
            ),
            "heart_rate": {
                "avg": int(self._terra_float(terra_user, current_day, "activity_avg_hr", 96, 162)),
                "max": int(self._terra_float(terra_user, current_day, "activity_max_hr", 132, 192)),
            },
            "pace": {"avg_min_per_km": avg_pace, "avg_speed_kmh": avg_speed_kmh},
            "elevation_gain_meters": round(
                self._terra_float(terra_user, current_day, "activity_elevation", 0, 450), 1
            ),
            "steps": int(self._terra_float(terra_user, current_day, "activity_steps", 2500, 12000))
            if activity_type in {"running", "walking"}
            else None,
            "avg_power_watts": round(
                self._terra_float(terra_user, current_day, "activity_power", 95, 320), 1
            )
            if activity_type in {"running", "cycling"}
            else None,
            "training_load": round(
                self._terra_float(terra_user, current_day, "activity_load", 35, 180), 1
            ),
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_body_entry(self, terra_user: TerraUserRecord, current_day: date) -> dict[str, Any]:
        timestamp = datetime.combine(current_day, dt_time(hour=7, minute=0), tzinfo=UTC)
        weight_kg = round(self._terra_float(terra_user, current_day, "body_weight", 62, 92), 1)
        height_cm = round(self._terra_float(terra_user, current_day, "body_height", 160, 192), 1)
        bmi = round(weight_kg / ((height_cm / 100) ** 2), 1)
        return {
            "timestamp": _iso(timestamp),
            "weight_kg": weight_kg,
            "height_cm": height_cm,
            "bmi": bmi,
            "body_composition": {
                "body_fat_percent": round(
                    self._terra_float(terra_user, current_day, "body_fat", 10, 28), 1
                ),
                "muscle_mass_kg": round(
                    self._terra_float(terra_user, current_day, "body_muscle", 25, 42), 1
                ),
                "bone_mass_kg": round(
                    self._terra_float(terra_user, current_day, "body_bone", 2.2, 4.2), 1
                ),
                "water_percent": round(
                    self._terra_float(terra_user, current_day, "body_water", 49, 66), 1
                ),
                "visceral_fat_level": int(
                    self._terra_float(terra_user, current_day, "body_visceral", 3, 15)
                ),
            },
            "metabolic": {
                "metabolic_age": int(
                    self._terra_float(terra_user, current_day, "body_met_age", 22, 54)
                ),
                "basal_metabolic_rate": int(
                    self._terra_float(terra_user, current_day, "body_bmr", 1350, 2050)
                ),
            },
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_nutrition_entry(
        self, terra_user: TerraUserRecord, current_day: date
    ) -> dict[str, Any]:
        timestamp = datetime.combine(current_day, dt_time(hour=12, minute=0), tzinfo=UTC)
        return {
            "timestamp": _iso(timestamp),
            "macros": {
                "calories": int(
                    self._terra_float(terra_user, current_day, "nutrition_cal", 1800, 2800)
                ),
                "protein_g": int(
                    self._terra_float(terra_user, current_day, "nutrition_protein", 70, 180)
                ),
                "carbs_g": int(
                    self._terra_float(terra_user, current_day, "nutrition_carbs", 120, 360)
                ),
                "fat_g": int(self._terra_float(terra_user, current_day, "nutrition_fat", 45, 120)),
            },
            "water_ml": int(
                self._terra_float(terra_user, current_day, "nutrition_water", 1500, 3800)
            ),
            "provider": "CRONOMETER"
            if terra_user.provider not in {"CRONOMETER", "NUTRACHECK"}
            else terra_user.provider,
            "simulated": True,
        }

    def _terra_verify_signature(
        self,
        payload: str,
        signature: str,
        secret: str,
        *,
        now: float | None = None,
    ) -> bool:
        """Return whether this worker acquired the signed delivery.

        An in-flight or already processed delivery is not acquired. Callers that
        must answer a retry use :meth:`_terra_delivery_state`.
        """
        state, _key, _token, _signed_at = self._terra_delivery_state(
            payload, signature, secret, now=now
        )
        return state == REPLAY_ACQUIRED

    def _terra_delivery_state(
        self,
        payload: str,
        signature: str,
        secret: str,
        *,
        now: float | None = None,
    ) -> tuple[str, str, str, int]:
        """Verify Terra's ``t=<seconds>,v1=<hex>`` header and claim it.

        The signed string is the timestamp, a dot, and the raw body, as Terra's
        webhook guide specifies. Every ``v1`` signature is compared as bytes.
        A timestamp outside five minutes is refused. The claim is in flight
        until processing finishes or fails. Schemes other than ``v1`` are ignored.
        """
        if not signature or not secret:
            return "invalid", "", "", 0
        timestamp: str | None = None
        candidates: list[str] = []
        for part in signature.split(","):
            if "=" not in part:
                continue
            prefix, value = part.split("=", 1)
            prefix = prefix.strip()
            value = value.strip()
            if prefix == "t" and timestamp is None:
                timestamp = value
            elif prefix == "v1" and value:
                candidates.append(value)
        if timestamp is None or not candidates:
            return "invalid", "", "", 0
        try:
            signed_at = int(timestamp)
        except ValueError:
            return "invalid", "", "", 0
        current = time.time() if now is None else now
        if abs(current - signed_at) > TERRA_SIGNATURE_TOLERANCE_S:
            return "invalid", "", "", 0
        expected = hmac.new(
            secret.encode("utf-8"),
            f"{timestamp}.{payload}".encode(),
            "sha256",
        ).hexdigest()
        matched = False
        for candidate in candidates:
            matched = matched or signatures_match(candidate, expected)
        if not matched:
            return "invalid", "", "", 0
        # A fresh ``t`` is a new delivery, including a healthcheck or a repeated
        # deauth. The same signed ``t`` and body stays one delivery.
        delivery_key = sha256(f"{timestamp}.{payload}".encode()).hexdigest()
        state, token = _claim_terra_delivery(delivery_key, current)
        return state, delivery_key, token, signed_at

    def _parse_ts(self, value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


_service: WearablesCompatibilityService | None = None


def get_wearables_compat_service() -> WearablesCompatibilityService:
    """Return the process-wide compatibility service."""
    global _service
    if _service is None:
        _service = WearablesCompatibilityService()
    return _service


def forget_wearable_readings(user_id: str, db: Session) -> int:
    """Drop the wearable readings this process holds for ``user_id``; returns how many went.

    They live in process memory, so ``db`` is not needed, and the service is not created when
    it was never used.
    """
    del db
    if _service is None:
        return 0
    return _service.forget_biometric(user_id)
