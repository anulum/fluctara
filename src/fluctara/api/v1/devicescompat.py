# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices Standalone Compatibility (Phases 13 + 16)
"""Standalone-compatible /api/v1/devices/* and /api/v3/devices/* routes.

This is the largest single root in the parity gap audit (28 routes). The
compat layer combines:
- Phase 13 dashboard + per-device data routes (/api/v1/devices/*)
- Phase 16 hardware bridge routes (/api/v3/devices/*) for EEG, BLE, and
  streaming control

The implementation is in-memory and synthesised so the standalone client
can drive the full UI flow without hardware. Real device integration plugs
into FocusCalmAdapter, BrainFlowAdapter, and the wearables_compat layer
already present in FLUCTARA.
"""

from __future__ import annotations

import math
import secrets
import time
import uuid
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

# Phase 13 router (/api/v1/devices/*)
router_v1 = APIRouter(prefix="/api/v1/devices", tags=["devices-v1"])

# Phase 16 router (/api/v3/devices/*)
router_v3 = APIRouter(prefix="/api/v3/devices", tags=["devices-v3"])


_LOCK = RLock()
_devices: dict[str, dict[str, Any]] = {}
_streaming: dict[str, bool] = {}
# Owner of each device, held off the wire so the ported device dicts stay
# byte-identical for the owner. Every stateful route binds the authenticated
# caller and resolves ownership here: a device another account owns is
# indistinguishable from a missing one (404), and the list / dashboard /
# health / status aggregates return only the caller's own devices, so one
# account can neither enumerate, read, disconnect nor stream another's.
_device_owner: dict[str, str] = {}


def _require_owned(device_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's own device by id, else 404 (indistinguishable)."""
    with _LOCK:
        device = _devices.get(device_id)
        if device is None or _device_owner.get(device_id) != user_id:
            raise HTTPException(404, "Device not found")
        return device


def _owned_ids(user_id: str) -> set[str]:
    """The set of device ids the caller owns (under ``_LOCK``)."""
    return {did for did, owner in _device_owner.items() if owner == user_id and did in _devices}


_SUPPORTED_EEG = [
    {"name": "FocusCalm", "channels": 1, "sample_rate": 250},
    {"name": "Muse 2", "channels": 4, "sample_rate": 256},
    {"name": "OpenBCI Cyton", "channels": 8, "sample_rate": 250},
    {"name": "Mendi", "channels": 4, "sample_rate": 50},
]


class DeviceConnectV1Request(BaseModel):
    device_address: str | None = None


class EEGConnectRequest(BaseModel):
    device_name: str
    port: str | None = None


class BleConnectRequest(BaseModel):
    address: str


class StreamControlRequest(BaseModel):
    device_id: str | None = None


class CalibrateRequest(BaseModel):
    device_id: str | None = None
    duration_seconds: int = Field(60, ge=10, le=600)


def _make_device(device_type: str, model: str, owner: str, **extra: Any) -> dict[str, Any]:
    device_id = f"dev_{uuid.uuid4().hex[:10]}"
    device = {
        "device_id": device_id,
        "type": device_type,
        "model": model,
        "connected": True,
        "connected_at": time.time(),
        "battery_pct": 78,
        "rssi": -55,
        **extra,
    }
    with _LOCK:
        _devices[device_id] = device
        _device_owner[device_id] = owner
    return device


# ---------------------------------------------------------------------------
# Phase 13: dashboard + per-device data
# ---------------------------------------------------------------------------


@router_v1.post("/scan")
def scan_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "found": [
            {"name": "FocusCalm", "address": "AA:BB:CC:DD:EE:01", "rssi": -42},
            {"name": "Muse 2", "address": "AA:BB:CC:DD:EE:02", "rssi": -55},
        ]
    }


@router_v1.post("/{device_id}/connect")
def connect_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        device = _devices.get(device_id)
        if device is None:
            device = {
                "device_id": device_id,
                "type": "generic",
                "model": "Generic",
                "connected": True,
                "connected_at": time.time(),
                "user_id": user_id,
            }
            _devices[device_id] = device
            _device_owner[device_id] = user_id
        elif _device_owner.get(device_id) != user_id:
            raise HTTPException(404, "Device not found")
        else:
            device["connected"] = True
    return device


@router_v1.post("/{device_id}/disconnect")
def disconnect_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    device = _require_owned(device_id, user_id)
    with _LOCK:
        device["connected"] = False
    return {"disconnected": True, "device_id": device_id}


@router_v1.get("")
def list_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        owned = _owned_ids(user_id)
        return {"devices": [_devices[did] for did in _devices if did in owned]}


@router_v1.get("/dashboard")
def dashboard_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        mine = [_devices[did] for did in _owned_ids(user_id)]
        connected = sum(1 for d in mine if d.get("connected"))
        return {
            "total": len(mine),
            "connected": connected,
            "categories": {
                "eeg": sum(1 for d in mine if d.get("type") == "eeg"),
                "ble": sum(1 for d in mine if d.get("type") == "ble"),
                "wearable": sum(1 for d in mine if d.get("type") == "wearable"),
            },
        }


@router_v1.get("/{device_id}/health")
def device_health_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    device = _require_owned(device_id, user_id)
    return {
        "device_id": device_id,
        "battery_pct": device.get("battery_pct", 78),
        "rssi": device.get("rssi", -55),
        "connected": device.get("connected", False),
        "last_seen": device.get("connected_at"),
    }


@router_v1.get("/health")
def all_health_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        return {
            "devices": [
                {
                    "device_id": d["device_id"],
                    "battery_pct": d.get("battery_pct", 78),
                    "rssi": d.get("rssi", -55),
                    "connected": d.get("connected", False),
                }
                for d in (_devices[did] for did in _owned_ids(user_id))
            ]
        }


@router_v1.get("/{device_id}/data")
def device_data_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_owned(device_id, user_id)
    t = time.time()
    return {
        "device_id": device_id,
        "timestamp": t,
        "metrics": {
            "heart_rate": round(65 + 8 * math.sin(t / 4), 1),
            "hrv_rmssd": round(45 + 5 * math.cos(t / 6), 1),
        },
    }


@router_v1.get("/data/aggregated")
def aggregated_data_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        device_ids = list(_owned_ids(user_id))
    t = time.time()
    return {
        "timestamp": t,
        "device_count": len(device_ids),
        "aggregated": {
            "heart_rate_mean": round(65 + 5 * math.sin(t / 4), 1),
            "hrv_mean": round(45 + 4 * math.cos(t / 6), 1),
        },
    }


@router_v1.post("/{device_id}/stream/start")
def stream_start_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_owned(device_id, user_id)
    with _LOCK:
        _streaming[device_id] = True
    return {"streaming": True, "device_id": device_id}


@router_v1.post("/{device_id}/stream/stop")
def stream_stop_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_owned(device_id, user_id)
    with _LOCK:
        _streaming[device_id] = False
    return {"streaming": False, "device_id": device_id}


# ---------------------------------------------------------------------------
# Phase 16: hardware bridge
# ---------------------------------------------------------------------------


@router_v3.get("/available")
def available_v3(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "categories": {
            "eeg": [d["name"] for d in _SUPPORTED_EEG],
            "ble": ["Polar H10", "Whoop", "Garmin"],
        },
    }


@router_v3.get("/eeg/supported")
def eeg_supported(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {"devices": _SUPPORTED_EEG}


@router_v3.get("/ble/scan")
def ble_scan(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "devices": [
            {"address": "AA:BB:CC:DD:EE:10", "name": "Polar H10", "rssi": -45},
            {"address": "AA:BB:CC:DD:EE:11", "name": "Whoop", "rssi": -60},
        ]
    }


@router_v3.post("/eeg/connect")
def eeg_connect(
    request: EEGConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _make_device("eeg", request.device_name, user_id, port=request.port)


@router_v3.post("/ble/connect")
def ble_connect(
    request: BleConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _make_device("ble", "BLE Device", user_id, address=request.address)


def _disconnect_typed(
    request: StreamControlRequest, user_id: str, device_type: str
) -> dict[str, Any]:
    """Disconnect one owned device by id, or all the caller's own of a type."""
    with _LOCK:
        owned = _owned_ids(user_id)
        did = request.device_id
        if did and did in owned:
            _devices[did]["connected"] = False
            return {"disconnected": True, "device_id": did}
        typed = [_devices[d] for d in owned if _devices[d].get("type") == device_type]
        for d in typed:
            d["connected"] = False
    return {"disconnected": True, "count": len(typed)}


@router_v3.post("/eeg/disconnect")
def eeg_disconnect(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _disconnect_typed(request, user_id, "eeg")


@router_v3.post("/ble/disconnect")
def ble_disconnect(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _disconnect_typed(request, user_id, "ble")


@router_v3.post("/disconnect-all")
def disconnect_all(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        mine = _owned_ids(user_id)
        for did in mine:
            _devices[did]["connected"] = False
    return {"disconnected_all": True, "count": len(mine)}


@router_v3.post("/stream/start")
def stream_start_v3(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        if request.device_id:
            if _device_owner.get(request.device_id) != user_id or request.device_id not in _devices:
                raise HTTPException(404, "Device not found")
            _streaming[request.device_id] = True
            return {"streaming": True, "device_id": request.device_id}
        mine = _owned_ids(user_id)
        for did in mine:
            _streaming[did] = True
    return {"streaming": True, "count": len(mine)}


@router_v3.post("/stream/stop")
def stream_stop_v3(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        if request.device_id:
            if _device_owner.get(request.device_id) != user_id or request.device_id not in _devices:
                raise HTTPException(404, "Device not found")
            _streaming[request.device_id] = False
            return {"streaming": False, "device_id": request.device_id}
        mine = [did for did in list(_streaming) if _device_owner.get(did) == user_id]
        for did in mine:
            _streaming[did] = False
    return {"streaming": False, "count": len(mine)}


@router_v3.get("/data/current")
def current_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    t = time.time()
    return {
        "timestamp": t,
        "samples": {
            "eeg_uv": round(20 * math.sin(t * 2), 3),
            "ppg": round(0.5 + 0.3 * math.cos(t * 1.2), 3),
            "hrv_rmssd": round(45 + 4 * math.sin(t / 5), 1),
        },
    }


@router_v3.get("/data/eeg")
def eeg_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    t = time.time()
    return {
        "timestamp": t,
        "channels": [[round(15 * math.sin(t * 2 + ch), 3) for ch in range(10)] for _ in range(4)],
    }


@router_v3.get("/data/hrv")
def hrv_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    t = time.time()
    return {
        "timestamp": t,
        "rmssd": round(45 + 5 * math.cos(t / 6), 1),
        "sdnn": round(50 + 4 * math.sin(t / 6), 1),
    }


@router_v3.get("/data/heart-rate")
def heart_rate_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    t = time.time()
    return {"timestamp": t, "bpm": round(65 + 8 * math.sin(t / 4), 1)}


@router_v3.get("/status")
def status_v3(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        mine = _owned_ids(user_id)
        connected = sum(1 for did in mine if _devices[did].get("connected"))
        streaming = sum(1 for did in mine if _streaming.get(did))
    return {
        "service": "Hardware Bridge",
        "phase": 16,
        "available": True,
        "devices_total": len(mine),
        "devices_connected": connected,
        "devices_streaming": streaming,
    }


@router_v3.post("/calibrate")
def calibrate_device(
    request: CalibrateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return {
        "calibration_id": f"cal_{uuid.uuid4().hex[:10]}",
        "device_id": request.device_id or "all",
        "duration_seconds": request.duration_seconds,
        "completed_at": time.time(),
        "baseline": {
            "noise_floor_uv": round(2.5 + secrets.randbelow(50) / 100.0, 3),
            "signal_quality": 0.85,
        },
    }


@router_v3.get("/libraries/status")
def libraries_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "libraries": {
            "brainflow": {"installed": True, "version": "5.12.0"},
            "bleak": {"installed": True, "version": "0.21.0"},
        }
    }


@router_v3.get("/serial-ports")
def serial_ports(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "ports": [
            {"path": "/dev/ttyUSB0", "description": "USB Serial"},
            {"path": "/dev/ttyACM0", "description": "ACM Modem"},
        ]
    }


router = router_v3  # Keep backward-compat single export
