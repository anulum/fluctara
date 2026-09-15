# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices Standalone Compatibility (Phases 13 + 16)
"""Standalone-compatible /api/v1/devices/* and /api/v3/devices/* routes.

The routes keep the standalone client's paths and request shapes, but no hardware bridge
stands behind them. Real connections go through ``/api/v1/devices`` (``connect``,
``disconnect``, ``status``, ``data``) and stream over ``/ws/devices``; the device
catalogue states which devices that path can reach.

What these routes do:

- Scans find nothing. Connecting, calibrating, reading current samples and listing serial
  ports answer 501 with what would be needed.
- Nothing is stored, so lists are empty, counts are zero, and a device id is always 404.
- ``/api/v3/devices/available`` and ``/eeg/supported`` come from the device catalogue;
  ``/libraries/status`` reports the installed BrainFlow and bleak packages.

Earlier versions returned fixed scan results with made-up Bluetooth addresses and serial
ports, created a "connected" device for any id or name, served heart rate, HRV, EEG and PPG
values computed from sines of the clock with no device attached, reported a random
calibration noise floor, and claimed fixed library versions.
"""

from __future__ import annotations

from importlib import metadata
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

# Phase 13 router (/api/v1/devices/*)
router_v1 = APIRouter(prefix="/api/v1/devices", tags=["devices-v1"])

# Phase 16 router (/api/v3/devices/*)
router_v3 = APIRouter(prefix="/api/v3/devices", tags=["devices-v3"])

BRIDGE_PROVIDER = "hardware_bridge"
BRIDGE_REQUIREMENT = (
    "No hardware bridge stands behind these routes; connect devices through "
    "/api/v1/devices and stream them over /ws/devices."
)
_LIBRARIES = ("brainflow", "bleak")


class EEGConnectRequest(BaseModel):
    """EEG device name and port; the connection is refused."""

    device_name: str
    port: str | None = None


class BleConnectRequest(BaseModel):
    """Bluetooth address to connect; the connection is refused."""

    address: str


class StreamControlRequest(BaseModel):
    """Device to control, or all of the caller's devices."""

    device_id: str | None = None


class CalibrateRequest(BaseModel):
    """Device and calibration length; calibration is refused."""

    device_id: str | None = None
    duration_seconds: int = Field(60, ge=10, le=600)


def _refuse(operation: str) -> NoReturn:
    """Raise the 501 refusal for an operation that needs a hardware bridge."""
    raise ProviderIntegrationUnavailable(BRIDGE_PROVIDER, operation, BRIDGE_REQUIREMENT)


def _no_device() -> NoReturn:
    """Raise the 404 every device id receives, since no device is ever stored."""
    raise HTTPException(404, "Device not found")


def _bridge_status() -> dict[str, str]:
    """Return the integration fields attached to empty answers."""
    return {"integration": "not_integrated", "requirement": BRIDGE_REQUIREMENT}


# ---------------------------------------------------------------------------
# Phase 13: dashboard + per-device data
# ---------------------------------------------------------------------------


@router_v1.post("/scan")
def scan_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report that a scan finds nothing, with what one would need."""
    return {"found": []} | _bridge_status()


@router_v1.post("/{device_id}/connect")
def connect_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a connection with 501; no device is created."""
    _refuse("Connecting a device by id")


@router_v1.post("/{device_id}/disconnect")
def disconnect_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no device is stored."""
    _no_device()


@router_v1.get("")
def list_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List the caller's devices, of which there are none."""
    return {"devices": []}


@router_v1.get("/dashboard")
def dashboard_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return zero counts: no device is stored."""
    return {
        "total": 0,
        "connected": 0,
        "categories": {"eeg": 0, "ble": 0, "wearable": 0},
    }


@router_v1.get("/{device_id}/health")
def device_health_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no device is stored."""
    _no_device()


@router_v1.get("/health")
def all_health_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return no device health entries: no device is stored."""
    return {"devices": []}


@router_v1.get("/{device_id}/data")
def device_data_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no device is stored."""
    _no_device()


@router_v1.get("/data/aggregated")
def aggregated_data_v1(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return no aggregate values: no device contributes any."""
    return {
        "device_count": 0,
        "aggregated": {"heart_rate_mean": None, "hrv_mean": None},
    }


@router_v1.post("/{device_id}/stream/start")
def stream_start_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no device is stored."""
    _no_device()


@router_v1.post("/{device_id}/stream/stop")
def stream_stop_v1(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no device is stored."""
    _no_device()


# ---------------------------------------------------------------------------
# Phase 16: hardware bridge
# ---------------------------------------------------------------------------


def _eeg_entries() -> list[dict[str, Any]]:
    """Return the catalogue's EEG devices; channel data only where an adapter reads it."""
    entries: list[dict[str, Any]] = []
    for info in DEVICE_CATALOG.values():
        if info.category is not DeviceCategory.EEG:
            continue
        connectable = info.server_connectable
        entries.append(
            {
                "name": info.display_name,
                "device_type": info.device_type.value,
                "channels": len(info.eeg_channels) if connectable else None,
                "sample_rate": info.sample_rate if connectable else None,
                "integration": info.integration.value,
                "server_connectable": connectable,
            }
        )
    return entries


@router_v3.get("/available")
def available_v3(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Name the devices ``/api/v1/devices`` can connect in this server process."""
    return {
        "categories": {
            "eeg": [entry["name"] for entry in _eeg_entries() if entry["server_connectable"]],
            "ble": [],
        },
        "connect_through": "/api/v1/devices",
    }


@router_v3.get("/eeg/supported")
def eeg_supported(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List the catalogue's EEG devices with their integration status."""
    return {"devices": _eeg_entries()}


@router_v3.get("/ble/scan")
def ble_scan(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report that a Bluetooth scan finds nothing, with what one would need."""
    return {"devices": []} | _bridge_status()


@router_v3.post("/eeg/connect")
def eeg_connect(
    request: EEGConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse an EEG connection with 501; no device is created."""
    _refuse("Connecting an EEG device")


@router_v3.post("/ble/connect")
def ble_connect(
    request: BleConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a Bluetooth connection with 501; no device is created."""
    _refuse("Connecting a Bluetooth device")


@router_v3.post("/eeg/disconnect")
def eeg_disconnect(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Disconnect nothing: the caller has no EEG device here."""
    return {"disconnected": True, "count": 0}


@router_v3.post("/ble/disconnect")
def ble_disconnect(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Disconnect nothing: the caller has no Bluetooth device here."""
    return {"disconnected": True, "count": 0}


@router_v3.post("/disconnect-all")
def disconnect_all(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Disconnect nothing: the caller has no device here."""
    return {"disconnected_all": True, "count": 0}


@router_v3.post("/stream/start")
def stream_start_v3(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start nothing: a named device is 404 and the caller has no device here."""
    if request.device_id:
        _no_device()
    return {"streaming": False, "count": 0}


@router_v3.post("/stream/stop")
def stream_stop_v3(
    request: StreamControlRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Stop nothing: a named device is 404 and the caller has no device here."""
    if request.device_id:
        _no_device()
    return {"streaming": False, "count": 0}


@router_v3.get("/data/current")
def current_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse current samples with 501; no device supplies any here."""
    _refuse("Reading current device samples")


@router_v3.get("/data/eeg")
def eeg_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse EEG samples with 501; no device supplies any here."""
    _refuse("Reading EEG samples")


@router_v3.get("/data/hrv")
def hrv_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse HRV values with 501; no device supplies any here."""
    _refuse("Reading HRV values")


@router_v3.get("/data/heart-rate")
def heart_rate_data(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse heart rate with 501; no device supplies any here."""
    _refuse("Reading heart rate")


@router_v3.get("/status")
def status_v3(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report that no hardware bridge is available and the caller has no device here."""
    return {
        "service": "Hardware Bridge",
        "phase": 16,
        "available": False,
        "devices_total": 0,
        "devices_connected": 0,
        "devices_streaming": 0,
    } | _bridge_status()


@router_v3.post("/calibrate")
def calibrate_device(
    request: CalibrateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse calibration with 501; no baseline is produced."""
    _refuse("Calibrating a device")


@router_v3.get("/libraries/status")
def libraries_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report whether BrainFlow and bleak are installed in this server process."""
    libraries: dict[str, dict[str, Any]] = {}
    for name in _LIBRARIES:
        try:
            libraries[name] = {"installed": True, "version": metadata.version(name)}
        except metadata.PackageNotFoundError:
            libraries[name] = {"installed": False, "version": None}
    return {"libraries": libraries}


@router_v3.get("/serial-ports")
def serial_ports(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse a serial port listing with 501."""
    raise ProviderIntegrationUnavailable(
        BRIDGE_PROVIDER,
        "Listing serial ports",
        "Serial port listing is not integrated; a local installation passes the port to "
        "/api/v1/devices/connect.",
    )


router = router_v3  # Keep backward-compat single export
