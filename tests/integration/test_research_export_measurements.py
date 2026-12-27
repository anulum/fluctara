# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research measurements under full de-identification
"""Check the delivered measurements, flags and dates in authenticated research archives."""

from __future__ import annotations

import csv
import json
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.clinicalvalidation.research_export_compat import (
    DeidentificationLevel,
    Deidentifier,
)
from fluctara.research import read_brainvision_eeg
from tests.integration.test_research_export_selection import BASE, usage
from tests.integration.test_research_export_selection import owner as owner

pytestmark = pytest.mark.usefixtures("pro_members")

APRIL = "2026-04-01T00:00:00+00:00"
JANUARY = "1970-01-01T00:00:00+00:00"
EPOCH = 1775642400

MEASUREMENTS: dict[str, dict[str, float | int]] = {
    "sessions": {"duration_seconds": EPOCH, "beat_frequency": 7.5, "carrier_frequency": 220},
    "questionnaires": {"response_value": 0},
    "eeg": {
        "voltage": -1.25,
        "quality": 0.92,
        "delta_power": 1.5,
        "theta_power": 2,
        "alpha_power": 0.75,
        "beta_power": 0.125,
        "gamma_power": 3.0,
        "sampling_frequency_hz": 250,
        "sampling_rate_hz": 250,
        "sampling_frequency": 250,
        "sampling_rate": 250,
    },
    "biometrics": {
        "heart_rate": 72,
        "hrv_rmssd": 29.5,
        "hrv_sdnn": 21.0,
        "stress_index": 0.5,
        "coherence": 0.75,
    },
    "effectiveness": {
        "overall_score": 80,
        "biometric_score": 77.5,
        "subjective_score": 88.0,
        "entrainment_score": 78,
        "engagement_score": 96,
    },
    "audio_params": {
        "carrier_frequency": 440.0,
        "beat_frequency": 4,
        "modulation_depth": 0.23,
        "volume": 0.5,
    },
}


@pytest.mark.parametrize("kind", MEASUREMENTS)
@pytest.mark.parametrize("file_format", ["csv", "json"])
def test_full_preserves_only_the_tables_measurements_and_flags(
    client: TestClient, owner: str, kind: str, file_format: str
) -> None:
    """Exercise the same values as measurements, dates and unrecognised numbers."""
    wrong_table = "voltage" if kind == "biometrics" else "heart_rate"
    readings: dict[str, float | int | bool] = {
        **MEASUREMENTS[kind],
        "marker": True,
        "interpolated": False,
    }
    row = {
        **readings,
        "participant_id": "subject",
        "email": "drop",
        "timestamp": EPOCH,
        "start_time": "2026-04-08T10:00:00Z",
        "end_time": EPOCH,
        wrong_table: 72,
        "age": 34,
        "unknown": EPOCH,
    }
    response = client.post(
        f"{BASE}/export",
        json={
            "format": file_format,
            "deidentification_level": "full",
            "data_types": [kind],
            "data": {kind: [row]},
        },
    )
    assert response.status_code == 200
    assert usage(owner) == (0, 0, 1)
    expected: dict[str, object] = {
        **readings,
        "timestamp": APRIL,
        "start_time": APRIL,
        "end_time": APRIL,
        wrong_table: JANUARY,
        "age": JANUARY,
        "unknown": APRIL,
    }
    with ZipFile(BytesIO(response.content)) as archive:
        if file_format == "csv":
            (delivered,) = csv.DictReader(StringIO(archive.read(f"{kind}.csv").decode()))
            expected = {k: str(v) for k, v in expected.items()}
        else:
            (delivered,) = json.loads(archive.read("data.json"))["data"][kind]
    assert delivered.pop("participant_id").startswith("SUB_")
    assert delivered == expected
    assert {k: type(v) for k, v in delivered.items()} == {k: type(v) for k, v in expected.items()}


def test_standalone_full_distinguishes_time_fields_from_flags() -> None:
    """Standalone rows can use any declared measurement, including mixed-case keys."""
    deidentifier = Deidentifier()
    row = {
        "HEART_RATE": 72,
        "response_value": "2026-04-03",
        "quality": None,
        "flag": True,
        "Recorded_At": EPOCH,
        "date": True,
        "created_at": False,
        "custom": 7,
        "email": True,
        "session_id": False,
    }
    assert deidentifier.deidentify_record(row, DeidentificationLevel.FULL) == {
        "HEART_RATE": 72,
        "response_value": APRIL,
        "quality": None,
        "flag": True,
        "Recorded_At": APRIL,
        "date": JANUARY,
        "created_at": JANUARY,
        "custom": JANUARY,
        "session_id": JANUARY,
    }
    for level in (DeidentificationLevel.NONE, DeidentificationLevel.PSEUDONYMIZED):
        assert deidentifier.deidentify_record(row, level) == row


def test_nonfinite_reading_remains_invalid() -> None:
    """Reject an invalid sample before it can enter the delivered JSON."""
    with pytest.raises(ValueError):
        Deidentifier().deidentify_record({"voltage": float("nan")}, DeidentificationLevel.FULL)


def test_full_level_describes_month_precision_and_retained_values(
    client: TestClient, owner: str
) -> None:
    """The account can check the treatment of dates and readings before exporting."""
    response = client.get(f"{BASE}/deidentification-levels")
    assert response.status_code == 200
    (full,) = [item for item in response.json()["levels"] if item["id"] == "full"]
    for word in ("month", "measurements", "flags"):
        assert word in full["description"].lower()
    assert usage(owner) == (0, 0, 0)


def test_full_bids_keeps_plain_channel_voltage_and_sampling_rate(
    client: TestClient, owner: str, tmp_path: Path
) -> None:
    """Read a single real BrainVision sample whose rate cannot be inferred from timing."""
    sample = {
        "participant_id": "research-person-fz-235",
        "timestamp": EPOCH,
        "channel": "Fz",
        "voltage": -3.75,
        "sampling_rate_hz": 250,
    }
    response = client.post(
        f"{BASE}/export",
        json={
            "format": "bids",
            "deidentification_level": "full",
            "data_types": ["eeg"],
            "data": {"eeg": [sample]},
        },
    )
    assert response.status_code == 200
    assert usage(owner) == (0, 0, 1)
    with ZipFile(BytesIO(response.content)) as archive:
        archive.extractall(tmp_path)
    (header,) = tmp_path.rglob("*_eeg.vhdr")
    channels, rate, samples = read_brainvision_eeg(header)
    assert channels == ["Fz"]
    assert rate == 250
    assert list(samples) == [[-3.75]]
