# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Qualification Ladder Tests
"""The ladder is a pure function of committed inventory entries and bench records."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.device_bench import DeviceBenchRecord, DeviceUnitInventory
from fluctara.devices.bench.ladder import Rung, derive_ladder
from fluctara.devices.catalog import DeviceTransport, DeviceType

ROOT = Path(__file__).parents[2]
ZERO = "sha256:" + "0" * 64
UNIT = "sha256:" + hashlib.sha256(b"ladder-unit-0001").hexdigest()
CYTON_BF = (DeviceType.OPENBCI_CYTON, DeviceTransport.BRAINFLOW_LOCAL)
CYTON_SERIAL = (DeviceType.OPENBCI_CYTON, DeviceTransport.WEB_SERIAL)


def _seal(payload: dict[str, Any], field: str) -> dict[str, Any]:
    unsigned = dict(payload)
    unsigned[field] = ZERO
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload[field] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    return payload


def _fixture(name: str) -> dict[str, Any]:
    path = ROOT / "tests/fixtures" / name
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _inventory(device_type: str = "openbci_cyton", unit: str = UNIT) -> DeviceUnitInventory:
    payload = _fixture("device_unit_inventory_v1.json")
    payload.update(device_type=device_type, unit_serial_sha256=unit)
    return DeviceUnitInventory.model_validate(_seal(payload, "entry_sha256"))


def _record(
    *,
    passing: bool = True,
    authority: str = "live_hardware",
    tier: str = "signal_path",
    device_type: str = "openbci_cyton",
    transport: str = "brainflow_local",
) -> DeviceBenchRecord:
    payload = _fixture("device_bench_record_v1.json")
    payload["target"].update(device_type=device_type, transport=transport, unit_serial_sha256=UNIT)
    payload.update(capture_authority=authority, tier=tier)
    payload["checks"][1].update(
        threshold={
            "comparator": "le",
            "limit": 50_000,
            "scale_exponent": -9,
            "source_id": "ti.ads1299.oscillator",
        },
        outcome="pass",
    )
    if not passing:
        payload["checks"][0]["measured"]["value"] = 125
        payload["checks"][0]["outcome"] = "fail"
    live = authority == "live_hardware"
    payload["verdict"] = ("pass" if live else "incomplete") if passing else "fail"
    return DeviceBenchRecord.model_validate(_seal(payload, "record_sha256"))


def test_without_evidence_every_implemented_path_sits_on_the_first_rung() -> None:
    """Without evidence every implemented path sits on the first rung."""
    ladder = derive_ladder(inventory=(), records=())
    assert len(ladder) == 17
    assert {standing.rung for standing in ladder.values()} == {Rung.ADAPTER_IMPLEMENTED}
    assert (DeviceType.EMOTIV_EPOC_X, DeviceTransport.EMOTIV_CORTEX_LOCAL) not in ladder


def test_a_received_unit_lifts_every_path_of_its_device() -> None:
    """A received unit lifts every path of its device."""
    entry = _inventory()
    ladder = derive_ladder(inventory=(entry,), records=())
    assert ladder[CYTON_BF].rung is Rung.UNIT_RECEIVED
    assert ladder[CYTON_SERIAL].rung is Rung.UNIT_RECEIVED
    assert ladder[CYTON_BF].evidence == (entry.entry_sha256,)
    muse = (DeviceType.MUSE_2, DeviceTransport.BRAINFLOW_LOCAL)
    assert ladder[muse].rung is Rung.ADAPTER_IMPLEMENTED


def test_a_passing_live_record_qualifies_only_its_exact_path() -> None:
    """A passing live record qualifies only its exact path."""
    record = _record()
    ladder = derive_ladder(inventory=(_inventory(),), records=(record,))
    assert ladder[CYTON_BF].rung is Rung.SIGNAL_PATH_QUALIFIED
    assert ladder[CYTON_BF].evidence == (record.record_sha256,)
    assert ladder[CYTON_SERIAL].rung is Rung.UNIT_RECEIVED


def test_a_failing_record_is_published_but_does_not_qualify() -> None:
    """A failing record is published but does not qualify."""
    ladder = derive_ladder(inventory=(_inventory(),), records=(_record(passing=False),))
    assert ladder[CYTON_BF].rung is Rung.RECORD_PUBLISHED


def test_a_record_for_a_unit_never_received_is_a_skipped_rung() -> None:
    """A record for a unit never received is a skipped rung."""
    with pytest.raises(ValueError, match="skipped rung"):
        derive_ladder(inventory=(), records=(_record(),))
    with pytest.raises(ValueError, match="skipped rung"):
        derive_ladder(inventory=(_inventory(unit=ZERO),), records=(_record(),))


def test_the_on_body_rung_is_reserved_and_unreachable() -> None:
    """The on-body rung is reserved and unreachable."""
    assert Rung.ON_BODY_QUALIFIED.value == "on_body_qualified"
    with pytest.raises(ValueError, match="reserved"):
        derive_ladder(inventory=(_inventory(),), records=(_record(tier="on_body"),))


def test_synthetic_records_and_unadapted_paths_cannot_be_published() -> None:
    """Synthetic records and unadapted paths cannot be published."""
    with pytest.raises(ValueError, match="synthetic"):
        derive_ladder(inventory=(_inventory(),), records=(_record(authority="synthetic_fixture"),))
    with pytest.raises(ValueError, match="not a catalogue transport"):
        derive_ladder(inventory=(_inventory(),), records=(_record(transport="carrier_pigeon"),))
    with pytest.raises(ValueError, match="no adapter"):
        derive_ladder(
            inventory=(_inventory("emotiv_epoc_x"),),
            records=(_record(device_type="emotiv_epoc_x", transport="emotiv_cortex_local"),),
        )


def test_inventory_for_an_unknown_device_and_duplicate_evidence_are_refused() -> None:
    """Inventory for an unknown device and duplicate evidence are refused."""
    with pytest.raises(ValueError, match="not a catalogue device"):
        derive_ladder(inventory=(_inventory("not_a_device"),), records=())
    record = _record()
    with pytest.raises(ValueError, match="duplicate"):
        derive_ladder(inventory=(_inventory(),), records=(record, record))
