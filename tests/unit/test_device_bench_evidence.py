# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Published Evidence Loader Tests
"""Loading committed inventory entries and bench records from a directory."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from fluctara.devices.bench.evidence import load_published_evidence

FIXTURES = Path(__file__).parents[2] / "tests/fixtures"


def test_inventory_and_records_load_in_file_name_order(tmp_path: Path) -> None:
    """Inventory and records load in file name order."""
    shutil.copy(FIXTURES / "device_unit_inventory_v1.json", tmp_path / "a-inventory.json")
    shutil.copy(FIXTURES / "device_bench_record_v1.json", tmp_path / "b-record.json")
    (tmp_path / "README.txt").write_text("not evidence", encoding="utf-8")
    inventory, records = load_published_evidence(tmp_path)
    assert [entry.entry_id for entry in inventory] == ["fixture.inventory.cyton.0001"]
    assert [record.record_id for record in records] == ["fixture.record.cyton.0001"]


def test_an_empty_directory_holds_no_evidence(tmp_path: Path) -> None:
    """An empty directory holds no evidence."""
    assert load_published_evidence(tmp_path) == ((), ())


def test_a_raw_capture_is_never_published_evidence(tmp_path: Path) -> None:
    """A raw capture is never published evidence."""
    shutil.copy(FIXTURES / "device_session_capture_v1.json", tmp_path / "capture.json")
    with pytest.raises(ValueError, match="captures are not published evidence"):
        load_published_evidence(tmp_path)


def test_a_tampered_record_fails_its_seal(tmp_path: Path) -> None:
    """A tampered record fails its seal."""
    payload = json.loads((FIXTURES / "device_bench_record_v1.json").read_text("utf-8"))
    payload["operator_id"] = "someone.else"
    (tmp_path / "record.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValidationError, match="record digest is invalid"):
        load_published_evidence(tmp_path)


def test_a_missing_directory_is_refused(tmp_path: Path) -> None:
    """A missing directory is refused."""
    with pytest.raises(ValueError, match="not a directory"):
        load_published_evidence(tmp_path / "absent")
