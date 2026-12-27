# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apple Watch Compatibility Bridge
"""Apple Watch compatibility bridge: registered watches, watch sessions and HealthKit samples.

A companion app registers watches, records sessions and pushes HealthKit samples, all per
account. Heart rates and RR intervals are biometric. The routes ask for the explicit
biometric choice before samples are pushed or a session starts, and withdrawing that
choice drops the samples and sessions (:meth:`AppleWatchBridge.forget_readings`). Session
and daily means use the compiled engine when available, with an exact sum for
overflow or cancellation across signs.
"""

from __future__ import annotations

import math
import statistics
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from threading import Lock
from typing import TYPE_CHECKING, Any

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.wearables.apple_watch import AppleWatchAdapter
from fluctara.devices.wearables_compat_bridges.common import (
    SubjectSummary,
    iso,
    now_utc,
    parse_timestamp,
    rights_value,
)
from fluctara.refusals import RequestRefusal

if TYPE_CHECKING:
    from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean
else:
    try:
        from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean
    except ImportError:
        _rust_mean = None


_HAS_RUST = _rust_mean is not None


def _mean(values: list[float]) -> float:
    """Return the plain mean of ``values``, 0.0 when empty, on the compiled engine if installed."""
    if not values:
        return 0.0
    if _HAS_RUST:
        result = float(_rust_mean(values, [1.0] * len(values)))
    else:
        result = sum(values) / len(values)
    # A finite sample batch can overflow its intermediate sum or lose a small
    # remainder when large opposite signs cancel.
    if not math.isfinite(result) or min(values) < 0.0 < max(values):
        return statistics.mean(values)
    return result


def _numeric_sample_value(value: Any, field: str) -> float:
    """Accept finite numbers and numeric strings on both ingestion and legacy reads."""
    if isinstance(value, bool):
        raise RequestRefusal(f"sample field '{field}' must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RequestRefusal(f"sample field '{field}' must be numeric") from exc
    if not math.isfinite(result):
        raise RequestRefusal(f"sample field '{field}' must be finite")
    return result


_HR_FIELDS = ("heart_rate", "hr_bpm", "value")
_RR_FIELDS = ("hr_rr_ms", "rr_ms", "value")


def _sample_time(sample: dict[str, Any]) -> datetime | None:
    """Read an instant in UTC, skipping undated or malformed legacy samples."""
    stamp = sample.get("timestamp")
    if not isinstance(stamp, str):
        return None
    try:
        return parse_timestamp(stamp).astimezone(UTC)
    except ValueError, OverflowError:
        return None


def _window_count(samples: list[dict[str, Any]], start: datetime, end: datetime) -> int:
    """Count retained samples in the inclusive interval returned by the sync route."""
    return sum(
        1
        for sample in samples
        if (stamp := _sample_time(sample)) is not None and start <= stamp <= end
    )


def _reading(
    sample: dict[str, Any], fields: tuple[str, ...], error_field: str | None = None
) -> float | None:
    """Use the first non-null field, keeping zero and rejecting malformed readings."""
    for name in fields:
        value = sample.get(name)
        if value is not None:
            return _numeric_sample_value(value, error_field or name)
    return None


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
    registered_at: datetime = field(default_factory=now_utc)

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
            "registered_at": iso(self.registered_at),
        }


@dataclass
class AppleWatchSessionRecord:
    """A watch session and the samples pushed into it."""

    session_id: str
    user_id: str
    device_id: str
    workout_type: str
    started_at: datetime = field(default_factory=now_utc)
    state: str = "streaming"
    stopped_at: datetime | None = None
    heart_rates: list[float] = field(default_factory=list)
    rr_values_ms: list[float] = field(default_factory=list)
    sample_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Return the record's public fields."""
        end_time = self.stopped_at or now_utc()
        duration = (end_time - self.started_at).total_seconds()
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "device_id": self.device_id,
            "workout_type": self.workout_type,
            "state": self.state,
            "started_at": iso(self.started_at),
            "stopped_at": iso(self.stopped_at) if self.stopped_at else None,
            "duration_seconds": round(duration, 3),
            "sample_count": self.sample_count,
            "metrics": {
                "heart_rate_avg": round(_mean(self.heart_rates), 3) if self.heart_rates else None,
                "hrv_rr_ms_avg": round(_mean(self.rr_values_ms), 3) if self.rr_values_ms else None,
            },
        }


class AppleWatchBridge:
    """The Apple Watch routes' service: watches, sessions and pushed HealthKit samples."""

    def __init__(self) -> None:
        """Start with no watch, session, adapter or pushed sample."""
        self._adapters: dict[str, AppleWatchAdapter] = {}
        self._device_lock = Lock()
        self._devices: dict[str, list[AppleWatchDeviceRecord]] = {}
        self._sessions: dict[str, AppleWatchSessionRecord] = {}
        self._samples: dict[str, dict[str, list[dict[str, Any]]]] = {}

    def status(self, user_id: str | None = None) -> dict[str, Any]:
        """Count only the caller's registered watches and streaming sessions.

        Calls without an account retain the response shape with zero counts.
        """
        devices = self._devices.get(user_id, []) if user_id is not None else []
        active = sum(
            1
            for session in self._sessions.copy().values()
            if session.user_id == user_id and session.state == "streaming"
        )
        return {
            "service": "apple_watch_hrv",
            "version": "1.0.0",
            "registered_devices": len(devices),
            "active_sessions": active,
            "features": [
                "real_time_hrv",
                "heart_rate_monitoring",
                "healthkit_sync",
                "workout_tracking",
                "simulated_device",
            ],
        }

    def register_device(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Register or replace one of the caller's Apple Watches."""
        device = AppleWatchDeviceRecord(
            user_id=user_id,
            device_id=str(payload.get("device_id") or f"apple_{uuid.uuid4().hex[:8]}"),
            name=str(payload.get("name") or "Apple Watch"),
            model=str(payload.get("model") or "Unknown"),
            os_version=str(payload.get("os_version") or "Unknown"),
        )
        with self._device_lock:
            devices = self._devices.get(user_id, [])
            if any(item.device_id == device.device_id and item.simulated for item in devices):
                raise RequestRefusal("Device ID belongs to a simulated watch")
            self._ensure_adapter(user_id)
            self._devices[user_id] = [
                item for item in devices if item.device_id != device.device_id
            ] + [device]
        return device.to_dict()

    def connect_simulated(self, user_id: str) -> dict[str, Any]:
        """Reuse the account's simulator or create one separate from companion watches."""
        with self._device_lock:
            devices = self._devices.get(user_id, [])
            for device in devices:
                if device.simulated:
                    return device.to_dict()
            simulated = AppleWatchDeviceRecord(
                user_id=user_id,
                device_id=f"apple_sim_{uuid.uuid4().hex}",
                name="Apple Watch Simulated",
                model="Watch Ultra 2",
                os_version="watchOS 11",
                connected=True,
                simulated=True,
            )
            self._ensure_adapter(user_id)
            self._devices[user_id] = [*devices, simulated]
            return simulated.to_dict()

    def get_devices(self, user_id: str) -> list[dict[str, Any]]:
        """List the caller's registered watches."""
        return [item.to_dict() for item in self._devices.get(user_id, [])]

    def start_session(self, user_id: str, device_id: str, workout_type: str) -> dict[str, Any]:
        """Start a streaming session on one of the caller's watches."""
        device = next(
            (item for item in self._devices.get(user_id, []) if item.device_id == device_id),
            None,
        )
        if device is None:
            raise RequestRefusal(f"Unknown Apple Watch device: {device_id}")
        session = AppleWatchSessionRecord(
            session_id=f"watch_{uuid.uuid4().hex[:8]}",
            user_id=user_id,
            device_id=device_id,
            workout_type=workout_type,
        )
        self._sessions[session.session_id] = session
        return session.to_dict()

    def stop_session(self, user_id: str, session_id: str) -> dict[str, Any]:
        """Stop one of the caller's sessions."""
        session = self._require_session(user_id, session_id)
        session.state = "stopped"
        session.stopped_at = now_utc()
        return session.to_dict()

    def get_session_state(self, user_id: str, session_id: str) -> dict[str, Any]:
        """Return a session with its latest pushed heart rate and RR interval."""
        session = self._require_session(user_id, session_id)
        result = session.to_dict()
        result["realtime_metrics"] = {
            "heart_rate_current": session.heart_rates[-1] if session.heart_rates else None,
            "hrv_rr_ms_current": session.rr_values_ms[-1] if session.rr_values_ms else None,
            "sample_count": session.sample_count,
        }
        return result

    def sync_healthkit(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Count retained HealthKit samples in the requested rolling UTC window."""
        samples = self._samples.get(user_id, {})
        end_date = now_utc()
        start_date = end_date - timedelta(days=days_back)
        hrv_count = _window_count(samples.get("hrv", []), start_date, end_date)
        hr_count = _window_count(samples.get("heart_rate", []), start_date, end_date)
        return {
            "status": "sync_requested",
            "user_id": user_id,
            "date_range": {"start": iso(start_date), "end": iso(end_date)},
            "hrv_samples": hrv_count,
            "heart_rate_samples": hr_count,
        }

    def push_data(
        self, user_id: str, data_type: str, samples: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Validate the entire batch before storing samples or feeding a session."""
        bucket_name = self._canonical_data_type(data_type)
        records: list[dict[str, Any]] = []
        readings: list[float] = []
        fields = _HR_FIELDS if bucket_name == "heart_rate" else _RR_FIELDS
        metric = "hr_bpm" if bucket_name == "heart_rate" else "hr_rr_ms"
        for sample in samples:
            if bucket_name in {"heart_rate", "hrv"}:
                if sample.get("timestamp") is not None and _sample_time(sample) is None:
                    raise RequestRefusal(
                        "sample timestamp must be an ISO 8601 date or time in UTC range"
                    )
                value = _reading(sample, fields, metric)
                if value is not None:
                    readings.append(value)
            record = dict(sample)
            if record.get("timestamp") is None:
                record["timestamp"] = iso(now_utc())
            records.append(record)

        adapter = self._ensure_adapter(user_id)
        self._samples.setdefault(user_id, {}).setdefault(bucket_name, []).extend(records)
        for reading in readings:
            adapter.ingest({metric: reading})

        return {"status": "received", "count": len(samples)}

    def daily_summary(self, user_id: str, day: date) -> dict[str, Any]:
        """Average one day's pushed heart-rate and RR samples."""
        samples = self._samples.get(user_id)
        if not samples:
            return {"valid": False, "message": "No data available"}

        day_str = day.isoformat()
        hr_values = self._daily_values(
            user_id,
            day,
            ("heart_rate", "hr"),
            _HR_FIELDS,
        )
        hrv_values = self._daily_values(
            user_id,
            day,
            ("hrv", "rr", "hrv_rr"),
            _RR_FIELDS,
        )
        return {
            "valid": bool(hr_values or hrv_values),
            "date": day_str,
            "heart_rate_avg": round(_mean(hr_values), 3) if hr_values else None,
            "hrv_rr_ms_avg": round(_mean(hrv_values), 3) if hrv_values else None,
            "heart_rate_samples": len(hr_values),
            "hrv_samples": len(hrv_values),
        }

    def _ensure_adapter(self, user_id: str) -> AppleWatchAdapter:
        """Return the caller's watch adapter, opening one that feeds the caller's sessions."""
        if user_id not in self._adapters:
            adapter = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
            uid = user_id

            def _on_payload(payload: dict[str, Any], uid: str = uid) -> None:
                """Feed one adapter payload into the caller's streaming sessions."""
                self._apply_payload(uid, payload)

            adapter.start_stream(_on_payload)
            self._adapters[user_id] = adapter
        return self._adapters[user_id]

    def _canonical_data_type(self, data_type: str) -> str:
        """Map the companion app's data-type aliases to a stored bucket name."""
        if data_type in {"heart_rate", "hr"}:
            return "heart_rate"
        if data_type in {"hrv", "rr", "hrv_rr"}:
            return "hrv"
        return data_type

    def _daily_values(
        self,
        user_id: str,
        day: date,
        bucket_names: tuple[str, ...],
        value_fields: tuple[str, ...],
    ) -> list[float]:
        """Return one day's sample values, taking the first present field of each sample."""
        samples = self._samples.get(user_id, {})
        values: list[float] = []
        for bucket_name in bucket_names:
            for item in samples.get(bucket_name, []):
                stamp = _sample_time(item)
                if stamp is None or stamp.date() != day:
                    continue
                value = _reading(item, value_fields)
                if value is not None:
                    values.append(value)
        return values

    def _apply_payload(self, user_id: str, payload: dict[str, Any]) -> None:
        """Add a payload's heart rate and RR interval to the caller's streaming sessions."""
        for session in self._sessions.values():
            if session.user_id != user_id or session.state != "streaming":
                continue
            if payload.get("hr_bpm") is not None:
                session.heart_rates.append(float(payload["hr_bpm"]))
            if payload.get("hr_rr_ms") is not None:
                session.rr_values_ms.append(float(payload["hr_rr_ms"]))
            session.sample_count += 1

    def _require_session(self, user_id: str, session_id: str) -> AppleWatchSessionRecord:
        """Return the caller's session; a foreign or unknown id is refused as not found."""
        # A watch session belongs to the user who started it; a non-owner is
        # refused as if it were missing so session ids cannot be probed.
        session = self._sessions.get(session_id)
        if session is None or session.user_id != user_id:
            raise RequestRefusal(f"Session not found: {session_id}")
        return session

    def _session_ids(self, subject_id: str) -> set[str]:
        """Return the ids of the subject's watch sessions."""
        return {
            session_id
            for session_id, record in self._sessions.items()
            if record.user_id == subject_id
        }

    def subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's watch adapter, watches, sessions and HealthKit sample groups.

        A real watch or an open adapter means a provider-side link the purge cannot reach.
        """
        return SubjectSummary(
            providers=frozenset({"APPLE"})
            if subject_id in self._adapters or subject_id in self._devices
            else frozenset(),
            counts={
                "apple_adapters": int(subject_id in self._adapters),
                "apple_devices": len(self._devices.get(subject_id, [])),
                "apple_sessions": len(self._session_ids(subject_id)),
                "apple_sample_groups": sum(
                    len(samples) for samples in self._samples.get(subject_id, {}).values()
                ),
            },
            reconciliation_required=subject_id in self._adapters
            or any(
                not getattr(record, "simulated", False)
                for record in self._devices.get(subject_id, [])
            ),
        )

    def export_subject(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's watches, sessions and pushed samples without credentials."""
        return {
            "apple_devices": [
                rights_value(record.to_dict())
                for record in self._devices.get(subject_id, [])
                if hasattr(record, "to_dict")
            ],
            "apple_sessions": [
                rights_value(self._sessions[session_id].to_dict())
                for session_id in sorted(self._session_ids(subject_id))
                if hasattr(self._sessions[session_id], "to_dict")
            ],
            "apple_samples": rights_value(self._samples.get(subject_id, {})),
        }

    def purge_subject(self, subject_id: str) -> None:
        """Drop the subject's watch adapter, watches, samples and sessions."""
        session_ids = self._session_ids(subject_id)
        with self._device_lock:
            self._adapters.pop(subject_id, None)
            self._devices.pop(subject_id, None)
        self._samples.pop(subject_id, None)
        for session_id in session_ids:
            self._sessions.pop(session_id, None)

    def forget_readings(self, user_id: str) -> int:
        """Drop the subject's pushed HealthKit samples and watch sessions; return how many went."""
        forgotten = sum(len(group) for group in self._samples.pop(user_id, {}).values())
        sessions = [sid for sid, item in self._sessions.items() if item.user_id == user_id]
        for sid in sessions:
            del self._sessions[sid]
        return forgotten + len(sessions)
