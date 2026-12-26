# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local BrainFlow recording availability
"""Resolve recording IDs without making file support a live device capability."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fluctara.devices.catalog import DeviceInfo, DeviceType
from fluctara.devices.neuro.brainflow_adapter import (
    AUDITED_BRAINFLOW_VERSION,
    HAS_BRAINFLOW,
    INSTALLED_BRAINFLOW_VERSION,
    PINNED_HARDWARE_IDS,
    describe_brainflow_presets,
    require_brainflow_runtime,
)
from fluctara.devices.neuro.brainflow_recordings import RECORDING_BOARDS, RecordedBoard

# Sources and unit decisions are recorded in docs/manual/api/devices.md.
_NOTION = "The OSC guide does not establish the amplitude unit for this Notion model."
_MISSING_UNITS = {
    13: ("NotionOSC1", _NOTION),
    14: ("NotionOSC2", _NOTION),
    40: ("BrainAlive", "The reference voltage unit and motion scales are unverified."),
}


def recording_sources(
    catalog: Mapping[DeviceType, DeviceInfo],
) -> dict[int, DeviceInfo | RecordedBoard]:
    """Index local profiles without treating synthetic or unrelated transports as boards."""
    return {
        **{
            info.board_id: info
            for info in catalog.values()
            if info.board_id in PINNED_HARDWARE_IDS and info.board_id not in _MISSING_UNITS
        },
        **RECORDING_BOARDS,
    }


def _playback_refusal(installed_version: str | None) -> str | None:
    """Identify the common driver requirement once, without loading an unaudited release."""
    requirement = f"Playback requires {AUDITED_BRAINFLOW_VERSION}."
    if HAS_BRAINFLOW and installed_version != AUDITED_BRAINFLOW_VERSION:
        if not installed_version:
            return f"The installed BrainFlow version is unknown. {requirement}"
        return f"BrainFlow {installed_version} is installed. {requirement}"
    try:
        require_brainflow_runtime("BrainFlow is unavailable.")
    except RuntimeError:
        return f"BrainFlow is unavailable. {requirement}"
    return None


def recording_inventory(
    catalog: Mapping[DeviceType, DeviceInfo],
    *,
    installed_version: str | None = INSTALLED_BRAINFLOW_VERSION,
) -> list[dict[str, Any]]:
    """Report each pinned hardware ID once, with the usable file presets or a refusal."""
    sources = recording_sources(catalog)
    refusal = _playback_refusal(installed_version)
    entries = []
    for board in sorted(PINNED_HARDWARE_IDS):
        info = sources.get(board)
        reason: str | None = None
        presets: list[int] = []
        if info is None:
            name, reason = _MISSING_UNITS.get(
                board, (f"Board {board}", "Absent from this device catalogue.")
            )
        else:
            name = info.display_name
            if isinstance(info, DeviceInfo) and not info.brainflow_replayable:
                reason = " ".join(path.requirement for path in info.paths)
            elif refusal is not None:
                reason = refusal
            else:
                presets = [layout.preset for layout in describe_brainflow_presets(board)]
                if 0 not in presets:
                    presets = []
                    reason = f"No audited default for BrainFlow {AUDITED_BRAINFLOW_VERSION}."
        entries.append(
            {
                "board_id": board,
                "device_type": info.device_type.value if isinstance(info, DeviceInfo) else None,
                "display_name": name,
                "presets": presets,
                "reason": reason,
            }
        )
    return entries
