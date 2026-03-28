# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for device management."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

if TYPE_CHECKING:
    from fluctara.devices.manager import DeviceManager

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])

_manager: DeviceManager | None = None


def _lazy_manager() -> DeviceManager:
    global _manager
    if _manager is None:
        from fluctara.devices.manager import DeviceManager

        _manager = DeviceManager()
    return _manager


class ConnectRequest(BaseModel):
    device_type: str
    serial_port: str | None = None
    mac_address: str | None = None
    eeg_frequency_hz: float | None = None
    hr_bpm: float | None = None


class DisconnectRequest(BaseModel):
    device_id: str


@router.get("/catalog")
def get_catalog() -> Any:
    return {"devices": _lazy_manager().list_catalog()}


@router.post("/connect")
def connect_device(req: ConnectRequest) -> Any:
    from fluctara.devices.catalog import DeviceType
    from fluctara.devices.neuro.synthetic import SyntheticEEGConfig, SyntheticHRConfig

    try:
        dt = DeviceType(req.device_type)
    except ValueError:
        raise HTTPException(400, f"Unknown device type: {req.device_type}") from None

    eeg_cfg = None
    if req.eeg_frequency_hz is not None:
        eeg_cfg = SyntheticEEGConfig(frequency_hz=req.eeg_frequency_hz)

    hr_cfg = None
    if req.hr_bpm is not None:
        hr_cfg = SyntheticHRConfig(bpm=req.hr_bpm)

    try:
        result = _lazy_manager().connect(
            device_type=dt,
            serial_port=req.serial_port,
            mac_address=req.mac_address,
            eeg_config=eeg_cfg,
            hr_config=hr_cfg,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from None
    return result


@router.post("/disconnect")
def disconnect_device(req: DisconnectRequest) -> Any:
    try:
        _lazy_manager().disconnect(req.device_id)
    except KeyError:
        raise HTTPException(404, f"Device not found: {req.device_id}") from None
    return {"status": "disconnected"}


@router.get("/status")
def get_status() -> Any:
    return _lazy_manager().status()


@router.get("/data")
def get_data() -> Any:
    data = _lazy_manager().latest_data()
    if data is None:
        return {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}
    return data
