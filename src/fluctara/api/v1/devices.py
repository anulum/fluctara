# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices
"""REST endpoints for device management."""

from __future__ import annotations

import logging
from threading import RLock
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.device_allowance import require_device_slot
from fluctara.api.v1.privacy import (
    biometric_choice_given,
    biometric_choice_refusal_reason,
    get_rights_store,
    require_processing_allowed,
)
from fluctara.contracts.exg_montage import BrainFlowExgMontage
from fluctara.db.deps import Session, get_db
from fluctara.privacy.registry import (
    PURPOSE_REGISTRY_VERSION,
    ProcessingAction,
    notice_version_for,
)
from fluctara.refusals import refusal_detail

if TYPE_CHECKING:
    from fluctara.devices.catalog import DeviceType
    from fluctara.devices.neuro.synthetic import SyntheticEEGConfig, SyntheticHRConfig
    from fluctara.devices.orchestrator import DeviceOrchestrator

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])
logger = logging.getLogger(__name__)

_MANAGER_LOCK = RLock()
_manager: DeviceOrchestrator | None = None


def _lazy_manager() -> DeviceOrchestrator:
    global _manager
    with _MANAGER_LOCK:
        if _manager is None:
            from fluctara.devices.orchestrator import DeviceOrchestrator

            _manager = DeviceOrchestrator(biometric_consent_checker=biometric_choice_given)
        return _manager


# The simulated EEG has 256 samples a second, so 128 Hz is the fastest rhythm it can carry.
_SyntheticEegHz = Annotated[StrictFloat, Field(gt=0, le=128)]
_SyntheticBpm = Annotated[StrictFloat, Field(gt=0, le=300)]


class ConnectRequest(BaseModel):
    """Validate REST and socket connections before opening hardware or starting a generator."""

    model_config = ConfigDict(allow_inf_nan=False)
    device_type: str
    serial_port: str | None = None
    mac_address: str | None = None
    eeg_frequency_hz: _SyntheticEegHz | None = None
    hr_bpm: _SyntheticBpm | None = None
    discovery_device_id: str | None = None
    allow_unqualified_device: StrictBool = False
    lsl_stream_type: str | None = None
    lsl_stream_name: str | None = None
    brainflow_exg_montage: BrainFlowExgMontage | None = None


class DisconnectRequest(BaseModel):
    """Disconnect one of the caller's devices."""

    device_id: str


@router.get("/catalog")
def get_catalog() -> Any:
    """List device paths and reviewed references without opening any hardware."""
    from fluctara.devices.catalog_reference import device_reference

    return {
        "authority": "catalogue_only",
        "negotiation_required_for_physical": True,
        "devices": _lazy_manager().list_catalog(),
        "reference": device_reference(),
    }


def _synthetic_configs(
    req: ConnectRequest,
) -> tuple[SyntheticEEGConfig | None, SyntheticHRConfig | None]:
    """Translate the requested synthetic signals without overriding absent defaults."""
    from fluctara.devices.neuro.synthetic import SyntheticEEGConfig, SyntheticHRConfig

    eeg_cfg = None
    if req.eeg_frequency_hz is not None:
        eeg_cfg = SyntheticEEGConfig(frequency_hz=req.eeg_frequency_hz)

    hr_cfg = None
    if req.hr_bpm is not None:
        hr_cfg = SyntheticHRConfig(bpm=req.hr_bpm)

    return eeg_cfg, hr_cfg


def _connection_descriptor(
    req: ConnectRequest, dt: DeviceType, user_id: str, db: Session
) -> str | None:
    """Require device consent and ownership before opening a physical adapter."""
    from fluctara.devices.catalog import DeviceType
    from fluctara.devices.errors import DeviceNotIntegratedError

    if dt in {DeviceType.SYNTHETIC_EEG, DeviceType.SYNTHETIC_HR}:
        return None
    from fluctara.devices.catalog import DEVICE_CATALOG

    info = DEVICE_CATALOG[dt]
    if not info.server_connectable:
        raise HTTPException(status_code=409, detail=str(DeviceNotIntegratedError(info)))
    require_device_slot(user_id, db)
    require_processing_allowed(
        user_id,
        "PUR-DEVICE",
        ProcessingAction.COLLECT,
        get_rights_store(),
    )
    from fluctara.devices.capability import (
        CapabilityDiscoveryService,
        CapabilityNotFoundError,
        CapabilityUnavailableError,
    )

    if req.discovery_device_id is None:
        raise HTTPException(
            status_code=409,
            detail="physical devices require a discovered capability descriptor",
        )
    try:
        descriptor = CapabilityDiscoveryService(db).require_connectable(
            user_id,
            req.discovery_device_id,
            dt.value,
            allow_unqualified_device=req.allow_unqualified_device,
        )
    except CapabilityNotFoundError:
        raise HTTPException(status_code=404, detail="capability device not found") from None
    except CapabilityUnavailableError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return descriptor.descriptor_id


@router.post("/connect")
def connect_device(
    req: ConnectRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Connect a synthetic source or a capability-discovered physical device."""
    from fluctara.devices.catalog import DeviceType
    from fluctara.devices.errors import (
        DEVICE_CONNECT_UNAVAILABLE,
        BiometricChoiceRequiredError,
        DeviceNotIntegratedError,
        LocalHardwareRuntimeRequiredError,
    )
    from fluctara.devices.neuro.brainflow_adapter import DEVICE_CONNECT_ERRORS

    try:
        dt = DeviceType(req.device_type)
    except ValueError:
        raise HTTPException(400, f"Unknown device type: {req.device_type}") from None

    capability_device_id = _connection_descriptor(req, dt, user_id, db)
    eeg_cfg, hr_cfg = _synthetic_configs(req)
    try:
        result = _lazy_manager().connect(
            device_type=dt,
            serial_port=req.serial_port,
            mac_address=req.mac_address,
            eeg_config=eeg_cfg,
            hr_config=hr_cfg,
            owner=user_id,
            capability_device_id=capability_device_id,
            lsl_stream_type=req.lsl_stream_type or "EEG",
            lsl_stream_name=req.lsl_stream_name,
            brainflow_exg_montage=req.brainflow_exg_montage,
        )
    except BiometricChoiceRequiredError:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "privacy_choice_required",
                "purpose": "PUR-BIOMETRIC",
                "message": "Allow biometric processing in Privacy settings to use this montage.",
                "reason": biometric_choice_refusal_reason(user_id) or "missing_grant",
                "registry_version": PURPOSE_REGISTRY_VERSION,
                "notice_version": notice_version_for("PUR-BIOMETRIC"),
            },
        ) from None
    except LocalHardwareRuntimeRequiredError as exc:
        # Authored: local hardware adapters are disabled on the hosted production service.
        raise HTTPException(409, str(exc)) from None
    except DeviceNotIntegratedError as exc:
        raise HTTPException(400, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, refusal_detail(exc, "Unable to connect this device")) from None
    except DEVICE_CONNECT_ERRORS as exc:
        # A missing driver or an unusable board names server setup; log it instead.
        logger.warning("device connect unavailable: %s", exc)
        raise HTTPException(503, DEVICE_CONNECT_UNAVAILABLE) from None
    return result


def physical_device_count(user_id: str) -> int:
    """Count the physical devices of an account that the REST interface has open.

    Parameters
    ----------
    user_id : str
        Account that connected them.

    Returns
    -------
    int
        Open connections without the synthetic sources.
    """
    return 0 if _manager is None else _manager.physical_count(user_id)


def disconnect_physical_devices(user_id: str) -> int:
    """Stop physical-device processing after a purpose withdrawal."""
    return _lazy_manager().disconnect_physical(user_id)


def forget_device_biometrics(user_id: str, db: Session) -> int:
    """Stop physical device streams and clear cached biometric frames for ``user_id``.

    Registered in :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`
    so withdrawing ``PUR-BIOMETRIC`` or erasing an account clears device caches.
    """
    del db
    with _MANAGER_LOCK:
        manager = _manager
    if manager is None:
        return 0
    return manager.forget_biometrics(user_id)


@router.post("/disconnect")
def disconnect_device(
    req: DisconnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Disconnect one owned device; a foreign or unknown id is 404."""
    try:
        _lazy_manager().disconnect(req.device_id, owner=user_id)
    except KeyError:
        raise HTTPException(404, f"Device not found: {req.device_id}") from None
    return {"status": "disconnected"}


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's connections."""
    return _lazy_manager().status(owner=user_id)


@router.get("/data")
def get_data(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the latest sample from the caller's devices, or empty fields."""
    data = _lazy_manager().latest_data(owner=user_id)
    if data is None:
        return {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}
    return data
