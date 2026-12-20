# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EmotiBit Compatibility Bridge
"""EmotiBit compatibility bridge: one simulated EmotiBit per account and its generated buffers.

Only a simulated device can be connected. Its snapshots come from smooth deterministic
curves fed through the real :class:`~fluctara.devices.biofeedback.emotibit.EmotiBitAdapter`,
and each one is flagged ``simulated``.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.wearables_compat_bridges.common import (
    SubjectSummary,
    iso,
    now_utc,
    parse_timestamp,
    rights_value,
)
from fluctara.refusals import RequestRefusal


@dataclass
class EmotiBitRecord:
    """A simulated EmotiBit connection and its generated buffers."""

    device_id: str
    adapter: EmotiBitAdapter
    simulated: bool
    connected: bool = False
    streaming: bool = False
    connected_at: datetime = field(default_factory=now_utc)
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


class EmotiBitBridge:
    """The EmotiBit routes' service: each account's simulated EmotiBit and its buffers."""

    def __init__(self) -> None:
        """Start with no EmotiBit connected."""
        self._records: dict[str, EmotiBitRecord] = {}

    def status(self, user_id: str) -> dict[str, Any]:
        """Report the caller's EmotiBit state, current values and buffer sizes."""
        record = self._records.get(user_id)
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
            "connected_at": iso(record.connected_at),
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

    async def discover(self) -> dict[str, Any]:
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

    def connect_simulated(self, user_id: str) -> dict[str, Any]:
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
        self._records[user_id] = record
        self._generate_snapshot(user_id, force=True)
        return {"status": "connected", "simulated": True, "device_id": record.device_id}

    def disconnect(self, user_id: str) -> dict[str, Any]:
        """Disconnect the caller's EmotiBit, if any."""
        record = self._records.get(user_id)
        if record is not None:
            record.adapter.close_session()
            record.connected = False
            record.streaming = False
        return {"status": "disconnected"}

    def start_streaming(self, user_id: str) -> dict[str, Any]:
        """Start generating simulated snapshots."""
        record = self._require(user_id)
        record.streaming = True
        self._generate_snapshot(user_id, force=True)
        return {"status": "streaming"}

    def stop_streaming(self, user_id: str) -> dict[str, Any]:
        """Stop generating simulated snapshots."""
        record = self._require(user_id)
        record.streaming = False
        return {"status": "stopped"}

    def snapshot(self, user_id: str) -> dict[str, Any]:
        """Return the latest or a newly generated simulated snapshot."""
        return self._generate_snapshot(user_id)

    def snapshots(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated snapshots newer than the cutoff."""
        record = self._require(user_id)
        cutoff = now_utc() - timedelta(minutes=minutes)
        readings = [
            item for item in record.snapshots if parse_timestamp(item["timestamp"]) >= cutoff
        ]
        return {"snapshots": readings, "count": len(readings), "minutes": minutes}

    def ppg(self, user_id: str, seconds: int) -> dict[str, Any]:
        """Return simulated PPG values newer than the cutoff."""
        record = self._require(user_id)
        cutoff = now_utc() - timedelta(seconds=seconds)
        readings = [item for item in record.ppg if parse_timestamp(item["timestamp"]) >= cutoff]
        return {"ppg_data": readings, "count": len(readings), "seconds": seconds}

    def eda(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated EDA values newer than the cutoff."""
        record = self._require(user_id)
        cutoff = now_utc() - timedelta(minutes=minutes)
        readings = [item for item in record.eda if parse_timestamp(item["timestamp"]) >= cutoff]
        return {"eda_data": readings, "count": len(readings), "minutes": minutes}

    def heart_rate(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated heart-rate values newer than the cutoff."""
        record = self._require(user_id)
        cutoff = now_utc() - timedelta(minutes=minutes)
        readings = [
            item for item in record.heart_rate if parse_timestamp(item["timestamp"]) >= cutoff
        ]
        return {"heart_rate_data": readings, "count": len(readings), "minutes": minutes}

    def stress(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Return simulated stress values newer than the cutoff."""
        record = self._require(user_id)
        cutoff = now_utc() - timedelta(minutes=minutes)
        readings = [item for item in record.stress if parse_timestamp(item["timestamp"]) >= cutoff]
        return {"stress_data": readings, "count": len(readings), "minutes": minutes}

    def subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's simulated EmotiBit, which never needs reconciliation."""
        return SubjectSummary(
            providers=frozenset({"EMOTIBIT"}) if subject_id in self._records else frozenset(),
            counts={"emotibit_connections": int(subject_id in self._records)},
            reconciliation_required=False,
        )

    def export_subject(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's EmotiBit state and generated buffers."""
        emotibit = self._records.get(subject_id)
        return {
            "emotibit": rights_value(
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

    def purge_subject(self, subject_id: str) -> None:
        """Drop the subject's EmotiBit connection and its buffers."""
        self._records.pop(subject_id, None)

    def _require(self, user_id: str) -> EmotiBitRecord:
        """Return the caller's connected EmotiBit, or refuse with ``EmotiBit not connected``."""
        record = self._records.get(user_id)
        if record is None or not record.connected:
            raise RequestRefusal("EmotiBit not connected")
        return record

    def _generate_snapshot(self, user_id: str, force: bool = False) -> dict[str, Any]:
        """Return the latest snapshot, or generate the next one into every buffer.

        A new snapshot is generated when ``force`` is set, while streaming, or when none
        exists yet.
        """
        record = self._require(user_id)
        if not force and not record.streaming and record.snapshots:
            return record.snapshots[-1]

        timestamp = now_utc()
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
            "timestamp": iso(timestamp),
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
