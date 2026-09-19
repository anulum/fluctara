# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Feature availability aliases
"""Short availability aliases that report what this deployment actually serves.

A client probing these paths wants to know whether a capability is there. The answer is
derived, never declared:

- ``mounted`` says whether the named route prefix is part of this application, read from the
  running router table.
- The wearable alias adds each device's integration status and requirement straight from the
  device catalogue, so a device nothing can reach is not reported as available.

The paths keep their published epoch labels because standalone clients probe them; the
payload no longer carries a hand-written ``available`` flag or a feature list that nothing
measured.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from fastapi import APIRouter, Request

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.provider_integration import catalogue_requirement
from fluctara.ops.service_health import service_health_report

router = APIRouter(tags=["feature-availability"])

#: Route prefixes each alias stands for, in the order the client sees them.
_SURFACES: dict[str, tuple[str, ...]] = {
    "clinical_protocols": ("/api/v3/clinical-protocols",),
    "ai_voice": ("/api/v3/ai", "/api/v3/ai-voice", "/api/v3/voice"),
    "immersive": ("/api/v3/immersive", "/api/v3/spatial"),
    "sleep": ("/api/v1/sleep", "/api/v3/advanced-sleep"),
    "clinical_expansion": ("/api/v3/clinical-expansion",),
    "eeg": ("/api/v2/eeg",),
    "cgm": ("/api/v2/cgm",),
    "spatial_audio": ("/api/v3/spatial",),
    "natural_language": ("/api/v2/natural-language",),
    "wearables": ("/api/v2/wearables", "/api/v3/devices"),
}

#: Devices the wearable alias reports on; their status comes from the catalogue.
_WEARABLE_DEVICES: tuple[DeviceType, ...] = (
    DeviceType.GARMIN,
    DeviceType.WHOOP_BAND,
    DeviceType.APPLE_WATCH,
    DeviceType.FOCUSCALM,
    DeviceType.APOLLO_NEURO,
)


def _route_paths(routes: Iterable[Any]) -> Iterator[str]:
    """Yield the path of every route, descending into routers included in the application."""
    for route in routes:
        path = getattr(route, "path", None)
        if isinstance(path, str):
            yield path
        included = getattr(route, "original_router", None)
        if included is not None:
            yield from _route_paths(included.routes)


def _mounted(request: Request, prefix: str) -> bool:
    """Report whether any route of the running application starts with ``prefix``."""
    return any(path.startswith(prefix) for path in _route_paths(request.app.routes))


def _surface_report(request: Request, key: str) -> dict[str, Any]:
    """Return the mount state of every route prefix the alias ``key`` stands for."""
    return {
        "name": key,
        "basis": "route_mount",
        "surfaces": [
            {"prefix": prefix, "mounted": _mounted(request, prefix)} for prefix in _SURFACES[key]
        ],
    }


def _device_report(device_type: DeviceType) -> dict[str, Any]:
    """Return one device's catalogue integration status and what it would need."""
    info = DEVICE_CATALOG[device_type]
    return {
        "device": device_type.value,
        "display_name": info.display_name,
        "integration": info.integration.value,
        "requirement": catalogue_requirement(device_type),
    }


@router.get("/api/v3/status")
def global_status() -> dict[str, Any]:
    """Return the service's measured health: the API line, the database probe and the version."""
    return {"service": "fluctara", **service_health_report()}


@router.get("/api/v3/phases-36-40/status")
def grouped_status(request: Request) -> dict[str, Any]:
    """Return the mount state of the clinical, AI/voice, immersive and sleep surfaces."""
    return {
        key: _surface_report(request, key)
        for key in ("clinical_protocols", "ai_voice", "immersive", "sleep", "clinical_expansion")
    }


@router.get("/api/v3/phase6a/status")
def eeg_status(request: Request) -> dict[str, Any]:
    """Return the mount state of the EEG surface."""
    return _surface_report(request, "eeg")


@router.get("/api/v3/phase6b/status")
def cgm_status(request: Request) -> dict[str, Any]:
    """Return the mount state of the continuous-glucose surface."""
    return _surface_report(request, "cgm")


@router.get("/api/v3/phase6c/status")
def spatial_audio_status(request: Request) -> dict[str, Any]:
    """Return the mount state of the spatial-audio surface."""
    return _surface_report(request, "spatial_audio")


@router.get("/api/v3/phase6d/status")
def natural_language_status(request: Request) -> dict[str, Any]:
    """Return the mount state of the natural-language surface."""
    return _surface_report(request, "natural_language")


@router.get("/api/v3/phase13/status")
def wearable_status(request: Request) -> dict[str, Any]:
    """Return the wearable surfaces and each named device's catalogue integration status."""
    report = _surface_report(request, "wearables")
    report["basis"] = "route_mount + device_catalogue"
    report["devices"] = [_device_report(device) for device in _WEARABLE_DEVICES]
    return report
