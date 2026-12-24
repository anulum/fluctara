# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Qualification Ladder
"""Derive each implemented device path's qualification rung from committed evidence.

The ladder is a pure function of sealed inventory entries and sealed bench
records; nothing sets a rung by hand, and the catalogue's integration status is
left untouched. Each rung needs its predecessor and its own evidence:

1. ``adapter_implemented``: the catalogue lists an implemented adapter path.
2. ``unit_received``: an inventory entry for a unit of the device.
3. ``record_published``: a live bench record for the exact path, made with a
   unit that has an inventory entry.
4. ``signal_path_qualified``: such a record on the signal-path tier with a
   passing verdict.

``on_body_qualified`` is reserved: no on-body evidence is accepted until the
owner decides where raw on-body captures are kept.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from fluctara.contracts.device_bench import (
    BenchVerdict,
    CaptureAuthority,
    DeviceBenchRecord,
    DeviceUnitInventory,
    EvidenceTier,
)
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceInfo,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)


class Rung(StrEnum):
    """Qualification rung of one device path, lowest first."""

    ADAPTER_IMPLEMENTED = "adapter_implemented"
    UNIT_RECEIVED = "unit_received"
    RECORD_PUBLISHED = "record_published"
    SIGNAL_PATH_QUALIFIED = "signal_path_qualified"
    ON_BODY_QUALIFIED = "on_body_qualified"


@dataclass(frozen=True)
class PathStanding:
    """The rung of one implemented device path and the evidence that earns it.

    Attributes
    ----------
    device_type : DeviceType
        The catalogue path.
    transport : DeviceTransport
        The catalogue path.
    rung : Rung
        The highest rung its evidence supports.
    evidence : tuple[str, ...]
        Digests of the inventory entries or bench records behind the rung.
    """

    device_type: DeviceType
    transport: DeviceTransport
    rung: Rung
    evidence: tuple[str, ...]


Path = tuple[DeviceType, DeviceTransport]


def derive_ladder(
    *,
    inventory: Sequence[DeviceUnitInventory],
    records: Sequence[DeviceBenchRecord],
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
) -> dict[Path, PathStanding]:
    """Return the standing of every implemented catalogue path.

    Parameters
    ----------
    inventory : Sequence[DeviceUnitInventory]
        Committed inventory entries.
    records : Sequence[DeviceBenchRecord]
        Committed bench records.
    catalog : Mapping[DeviceType, DeviceInfo]
        The device catalogue.

    Returns
    -------
    dict[Path, PathStanding]
        Standing per implemented ``(device_type, transport)`` path.

    Raises
    ------
    ValueError
        When evidence is duplicated, names an unknown device or a path without
        an adapter, is synthetic or on-body, or belongs to a unit with no
        inventory entry (a skipped rung).
    """
    implemented = {
        (info.device_type, path.transport)
        for info in catalog.values()
        for path in info.paths
        if path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    }
    digests = [entry.entry_sha256 for entry in inventory] + [
        record.record_sha256 for record in records
    ]
    if len(digests) != len(set(digests)):
        raise ValueError("duplicate evidence")
    received: dict[DeviceType, list[DeviceUnitInventory]] = {}
    for entry in inventory:
        device = _device(entry.device_type)
        received.setdefault(device, []).append(entry)
    published: dict[Path, list[DeviceBenchRecord]] = {}
    for record in records:
        path = (_device(record.target.device_type), _transport(record.target.transport))
        if path not in implemented:
            raise ValueError(f"record {record.record_id} names a path with no adapter")
        if record.capture_authority is not CaptureAuthority.LIVE_HARDWARE:
            raise ValueError(f"synthetic records cannot be published: {record.record_id}")
        if record.tier is EvidenceTier.ON_BODY:
            raise ValueError("on_body evidence is reserved until the owner decides custody")
        units = {entry.unit_serial_sha256 for entry in received.get(path[0], [])}
        if record.target.unit_serial_sha256 not in units:
            raise ValueError(f"skipped rung: record {record.record_id} has no inventory entry")
        published.setdefault(path, []).append(record)
    ordered = sorted(implemented, key=lambda path: (path[0].value, path[1].value))
    return {path: _standing(path, received, published) for path in ordered}


def _standing(
    path: Path,
    received: Mapping[DeviceType, Sequence[DeviceUnitInventory]],
    published: Mapping[Path, Sequence[DeviceBenchRecord]],
) -> PathStanding:
    """Determine a device and transport pair’s qualification level and supporting evidence."""
    device, transport = path
    records = published.get(path, ())
    passing = [record for record in records if record.verdict is BenchVerdict.PASS]
    if passing:
        rung, evidence = Rung.SIGNAL_PATH_QUALIFIED, [r.record_sha256 for r in passing]
    elif records:
        rung, evidence = Rung.RECORD_PUBLISHED, [r.record_sha256 for r in records]
    elif device in received:
        rung, evidence = Rung.UNIT_RECEIVED, [e.entry_sha256 for e in received[device]]
    else:
        rung, evidence = Rung.ADAPTER_IMPLEMENTED, []
    return PathStanding(
        device_type=device, transport=transport, rung=rung, evidence=tuple(evidence)
    )


def _device(value: str) -> DeviceType:
    """Parse a catalogue device identifier for the qualification ladder."""
    try:
        return DeviceType(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a catalogue device") from None


def _transport(value: str) -> DeviceTransport:
    """Parse a catalogue transport identifier for the qualification ladder."""
    try:
        return DeviceTransport(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a catalogue transport") from None
