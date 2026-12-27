# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG recording validation
"""Exercise structural refusals in complete, initially valid BIDS datasets."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from fluctara.research import BidsExportPolicy, export_bids_eeg_dataset, validate_bids_eeg_dataset
from tests.bids_support import dataset_snapshot, sample_recording


@pytest.fixture
def study(tmp_path: Path) -> Path:
    """Start with an actual two-channel recording and its generated metadata."""
    output = tmp_path / "study"
    receipt = export_bids_eeg_dataset(
        [sample_recording("participant-one")],
        output,
        policy=BidsExportPolicy(study_name="EEG event times"),
        consent_checker={"participant-one"}.__contains__,
    )
    assert receipt.validation.valid
    return output


def _assert_invalid(study: Path, needle: str) -> None:
    """Require a structural diagnosis without rewriting the dataset."""
    before = dataset_snapshot(study)
    report = validate_bids_eeg_dataset(study)
    assert not report.valid
    assert any(needle in error for error in report.errors), report.errors
    assert dataset_snapshot(study) == before


@pytest.mark.parametrize(
    "timing",
    ["nan\t0", "0\tNaN", "inf\t0", "0\t+inf", "-inf\t0", "1e999\t1", "1\t1e999"],
)
def test_event_times_must_be_finite(study: Path, timing: str) -> None:
    """Reject non-finite onset and duration even when floating-point conversion succeeds."""
    (events,) = study.rglob("*_events.tsv")
    events.write_text(f"trial_type\tonset\tduration\nstart\t{timing}\n", encoding="utf-8")
    _assert_invalid(study, f"{events.name} contains non-finite onset or duration.")


def test_invalid_event_does_not_hide_later_time_or_annotation_errors(study: Path) -> None:
    """Compare the next event with the last valid time and keep checking annotations."""
    (events,) = study.rglob("*_events.tsv")
    events.write_text(
        "onset\tduration\ttrial_type\tHED\n5\t0\tstart\tn/a\nnan\t0\tstim\tBad/\n2\t0\tend\tn/a\n",
        encoding="utf-8",
    )
    report = validate_bids_eeg_dataset(study)
    assert not report.valid
    assert any("non-finite" in message for message in report.errors)
    assert any("non-monotonic" in message for message in report.errors)
    assert any("row 3 invalid HED" in message for message in report.errors)
    assert any("HEDVersion" in message for message in report.errors)


@pytest.mark.parametrize(
    ("pattern", "rows", "diagnosis"),
    [
        (
            "*_events.tsv",
            "trial_type\tonset\tduration\nstart\t1\n",
            "non-numeric onset or duration",
        ),
        ("participants.tsv", "age\tparticipant_id\n31\n", "Invalid BIDS subject label"),
        ("*_channels.tsv", "name\ttype\tunits\nFp1\tEEG\nO1\tEEG\tuV\n", "missing cell"),
    ],
)
def test_incomplete_table_rows_are_reported(
    study: Path, pattern: str, rows: str, diagnosis: str
) -> None:
    """Diagnose missing cells regardless of their column position."""
    (table,) = study.rglob(pattern)
    table.write_text(rows, encoding="utf-8")
    _assert_invalid(study, diagnosis)


@pytest.mark.parametrize("pattern", ["*_events.tsv", "*_channels.tsv", "participants.tsv"])
@pytest.mark.parametrize("cause", ["encoding", "field-size"])
def test_unreadable_tables_are_reported(study: Path, pattern: str, cause: str) -> None:
    """Convert UTF-8 and tabular parsing faults into validation errors."""
    (table,) = study.rglob(pattern)
    content = b"\xff" if cause == "encoding" else b"x" * (csv.field_size_limit() + 1)
    table.write_bytes(content)
    _assert_invalid(study, f"{table.name} could not be read as a UTF-8 TSV.")


@pytest.mark.parametrize("bad", [None, [], True, "not an object"])
def test_sidecar_requires_a_json_object(study: Path, bad: object) -> None:
    """Return an invalid report for non-object JSON sidecars."""
    (sidecar,) = study.rglob("*_eeg.json")
    sidecar.write_text(json.dumps(bad), encoding="utf-8")
    _assert_invalid(study, f"{sidecar.name} must contain a JSON object.")


@pytest.mark.parametrize(
    ("file", "key", "bad"),
    [
        ("*_eeg.json", "SamplingFrequency", True),
        ("*_eeg.json", "SamplingFrequency", 10**400),
        ("*_eeg.json", "SamplingFrequency", float("inf")),
        ("*_eeg.json", "PowerLineFrequency", [50]),
        ("dataset_description.json", "DatasetType", {}),
        ("dataset_description.json", "Name", ["Study"]),
    ],
)
def test_metadata_checks_field_types(study: Path, file: str, key: str, bad: object) -> None:
    """Report invalid JSON field types and numbers outside the supported range."""
    path = study / file if not file.startswith("*") else next(study.rglob(file))
    fields = json.loads(path.read_bytes())
    fields[key] = bad
    path.write_text(json.dumps(fields), encoding="utf-8")
    _assert_invalid(study, key)


def test_zero_and_equal_event_times_remain_valid(study: Path) -> None:
    """Allow simultaneous events, zero duration and an ordinary fractional onset."""
    (events,) = study.rglob("*_events.tsv")
    events.write_text(
        "onset\tduration\ttrial_type\n0\t0\tstart\n0\t0.01\tstim\n0.1\t0\tend\n",
        encoding="utf-8",
    )
    assert validate_bids_eeg_dataset(study).valid


@pytest.mark.parametrize("last_cell", ["", "\t  "])
def test_missing_or_empty_trial_type_is_invalid(study: Path, last_cell: str) -> None:
    """Keep the nonempty trial type required when constructing a recorded event."""
    (events,) = study.rglob("*_events.tsv")
    events.write_text(f"onset\tduration\ttrial_type\n0\t0{last_cell}\n", encoding="utf-8")
    _assert_invalid(study, f"{events.name} row 2 has an empty trial_type.")


def test_negative_duration_does_not_advance_the_last_accepted_onset(study: Path) -> None:
    """Keep valid events comparable across a rejected row."""
    (events,) = study.rglob("*_events.tsv")
    events.write_text(
        "onset\tduration\ttrial_type\n1\t1\tstart\n10\t-1\tstim\n2\t0\tend\n",
        encoding="utf-8",
    )
    report = validate_bids_eeg_dataset(study)
    assert not report.valid
    assert report.errors.count(f"{events.name} contains non-monotonic or negative timing.") == 1
