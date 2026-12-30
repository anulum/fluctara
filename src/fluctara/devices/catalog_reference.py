# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device catalogue reference and recording support
"""Publish dated access notes without loading drivers or discovering devices.

These rows describe shipped software. The installed SDK and the account's current
consent are checked again locally when a recording is opened.
"""

from __future__ import annotations

from typing import TypedDict

from fluctara.devices._catalog_sources import BOARD_SOURCE as BOARD_SOURCE
from fluctara.devices._catalog_sources import PROFILES as PROFILES
from fluctara.devices._catalog_sources import REVIEWED_ON as REVIEWED_ON
from fluctara.devices.catalog import DEVICE_CATALOG

SCHEMA = "fluctara.device-reference.v1"
BRAINFLOW_VERSION = "5.24.0"

# The other board IDs have no DeviceType. Keep the dated names and file decisions
# explicit for the dependency-free site. The native inventory test compares every
# ID with DeviceOrchestrator.list_brainflow_recordings() in the reviewed release.
_EXTRA_BOARDS = (
    (3, "Galea", True),
    (4, "GanglionWifi", True),
    (5, "CytonWifi", True),
    (6, "CytonDaisyWifi", True),
    (13, "NotionOSC1", False),
    (14, "NotionOSC2", False),
    (40, "BrainAlive", False),
    (50, "NtlWifi", True),
    (53, "AAVAA V3", True),
    (64, "BioListener", True),
    (67, "MuseAthena", True),
)


class BoardReference(TypedDict):
    """Separate a software adapter from a local reader for an existing file."""

    board_id: int
    display_name: str
    device_type: str | None
    local_adapter: bool
    file_replay: bool


def board_references() -> list[BoardReference]:
    """List each reviewed hardware ID, including profiles with neither path."""
    rows = [
        BoardReference(
            board_id=device.board_id,
            display_name=device.display_name,
            device_type=device.device_type.value,
            local_adapter=device.brainflow_connectable,
            file_replay=device.brainflow_replayable,
        )
        for device in DEVICE_CATALOG.values()
        if device.board_id >= 0
    ]
    rows.extend(
        BoardReference(
            board_id=board,
            display_name=name,
            device_type=None,
            local_adapter=False,
            file_replay=replay,
        )
        for board, name, replay in _EXTRA_BOARDS
    )
    return sorted(rows, key=lambda row: row["board_id"])


def device_reference() -> dict[str, object]:
    """Return JSON-compatible references with no transport or permission changes."""
    return {
        "schema": SCHEMA,
        "checked_on": REVIEWED_ON,
        "profiles": [
            {
                "title": profile.title,
                "devices": list(profile.devices),
                "protocol": profile.protocol,
                "account": profile.account,
                "terms": profile.terms,
                "availability": profile.availability,
                "regions": profile.regions,
                "sources": dict(profile.sources),
            }
            for profile in PROFILES
        ],
        "brainflow": {
            "version": BRAINFLOW_VERSION,
            "source": BOARD_SOURCE,
            "boards": board_references(),
        },
    }
