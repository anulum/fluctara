# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Published Evidence
"""Committed bench evidence: unit inventory entries and bench records.

Every ``*.json`` file in an evidence directory is parsed and re-validated, seal
included, so a tampered file fails to load. Raw session captures are never
published evidence: they can hold large or personal signal data, and only the
records that cite their digests are committed. A unit serial is recorded only as
the digest :func:`unit_serial_digest` computes, so inventory entries and the
captures of the same unit agree.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fluctara.contracts.device_bench import (
    DEVICE_UNIT_INVENTORY_SCHEMA_V1,
    ZERO_DIGEST,
    DeviceBenchRecord,
    DeviceSessionCapture,
    DeviceUnitInventory,
    UnitAcquisition,
    device_unit_inventory_digest,
    parse_device_bench_contract,
)
from fluctara.devices.catalog import DeviceType


def unit_serial_digest(serial: str) -> str:
    """Return the digest that stands for a unit serial in bench evidence.

    Parameters
    ----------
    serial : str
        The serial exactly as printed on the unit.

    Returns
    -------
    str
        ``sha256:`` followed by the SHA-256 of the serial's UTF-8 bytes.

    Raises
    ------
    ValueError
        When the serial is empty or carries surrounding whitespace, which would
        give one unit two digests.
    """
    if not serial or serial != serial.strip():
        raise ValueError("unit serial must be non-empty without surrounding whitespace")
    return "sha256:" + hashlib.sha256(serial.encode("utf-8")).hexdigest()


def seal_inventory_entry(
    *,
    entry_id: str,
    device_type: DeviceType,
    unit_serial_sha256: str,
    received_on: str,
    acquisition: UnitAcquisition,
    supplier: str,
) -> DeviceUnitInventory:
    """Return a validated inventory entry sealed by its canonical digest.

    Parameters
    ----------
    entry_id : str
        Inventory entry identifier.
    device_type : DeviceType
        Catalogue device the unit is.
    unit_serial_sha256 : str
        The unit serial digest.
    received_on : str
        Receipt date, ISO ``YYYY-MM-DD``.
    acquisition : UnitAcquisition
        How the unit was obtained.
    supplier : str
        Who supplied the unit.

    Returns
    -------
    DeviceUnitInventory
        The sealed entry.

    Notes
    -----
    ``pydantic.ValidationError`` — When a field is malformed, for example a date not
    in the calendar.
    """
    fields: dict[str, Any] = {
        "entry_id": entry_id,
        "device_type": device_type.value,
        "unit_serial_sha256": unit_serial_sha256,
        "received_on": received_on,
        "acquisition": acquisition,
        "supplier": supplier,
    }
    unsealed = DeviceUnitInventory.model_construct(
        schema_id=DEVICE_UNIT_INVENTORY_SCHEMA_V1, entry_sha256=ZERO_DIGEST, **fields
    )
    return DeviceUnitInventory.model_validate(
        {
            **fields,
            "schema": DEVICE_UNIT_INVENTORY_SCHEMA_V1,
            "entry_sha256": device_unit_inventory_digest(unsealed),
        }
    )


def load_published_evidence(
    directory: Path,
) -> tuple[tuple[DeviceUnitInventory, ...], tuple[DeviceBenchRecord, ...]]:
    """Return the inventory entries and bench records in a directory, by file name.

    Parameters
    ----------
    directory : Path
        Directory of committed ``*.json`` evidence files.

    Returns
    -------
    tuple[DeviceUnitInventory, ...]
        Device inventory in file name order.
    tuple[DeviceBenchRecord, ...]
        Bench records in file name order.

    Raises
    ------
    ValueError
        When the directory does not exist, a file is a raw capture, or a file
        names an unsupported schema.

    Notes
    -----
    ``pydantic.ValidationError`` — When a file fails validation, including its seal.
    """
    if not directory.is_dir():
        raise ValueError(f"{directory} is not a directory")
    inventory: list[DeviceUnitInventory] = []
    records: list[DeviceBenchRecord] = []
    for path in sorted(directory.glob("*.json")):
        contract = parse_device_bench_contract(path.read_text(encoding="utf-8"))
        if isinstance(contract, DeviceSessionCapture):
            raise ValueError(f"captures are not published evidence: {path.name}")
        if isinstance(contract, DeviceUnitInventory):
            inventory.append(contract)
        else:
            records.append(contract)
    return tuple(inventory), tuple(records)
