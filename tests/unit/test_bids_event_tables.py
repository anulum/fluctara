# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Behavioural and EEG event tables
"""Validate real BIDS event files through the dataset and annotation interfaces."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from fluctara.research import (
    BidsExportPolicy,
    export_bids_eeg_dataset,
    validate_bids_multimodal_dataset,
    validate_events_hed_files,
)
from fluctara.research.bids_multimodal_validation import check_physio_and_eyetrack_files
from tests.bids_support import dataset_snapshot, sample_recording


@pytest.fixture
def behaviour(tmp_path: Path) -> tuple[Path, Path]:
    """Add a behavioural run to an exported EEG study."""
    study = tmp_path / "events"
    receipt = export_bids_eeg_dataset(
        [sample_recording("lab")],
        study,
        policy=BidsExportPolicy(study_name="Annotation review"),
        consent_checker={"lab"}.__contains__,
    )
    assert receipt.validation.valid
    (original,) = study.rglob("*_events.tsv")
    path = original.parent.parent / "beh" / original.name
    path.parent.mkdir()
    path.write_bytes(original.read_bytes())
    assert validate_bids_multimodal_dataset(study).valid
    return study, path


@pytest.mark.parametrize("encoding_error", [True, False])
def test_unreadable_behaviour_does_not_cancel_remaining_checks(
    behaviour: tuple[Path, Path], encoding_error: bool
) -> None:
    """Report a bad table, its sidecar and a separate recording with invalid timing."""
    study, path = behaviour
    path.write_bytes(b"\xff" if encoding_error else b"x" * (csv.field_size_limit() + 1))
    path.with_suffix(".json").write_text('{"trial_type":{"HED":[]}}', encoding="utf-8")
    other = path.with_name(path.name.replace("_events.tsv", "_run-02_events.tsv"))
    other.write_text("onset\tduration\ttrial_type\n0\tNaN\tcue\n", encoding="utf-8")
    before = dataset_snapshot(study)
    report = validate_bids_multimodal_dataset(study)
    assert not report.valid
    assert report.checked_files.count(path.relative_to(study).as_posix()) == 1
    assert report.checked_files.count(other.relative_to(study).as_posix()) == 1
    assert f"{path.name} could not be read as a UTF-8 TSV." in report.errors
    assert any("HED entry" in error for error in report.errors)
    assert any("HEDVersion" in error for error in report.errors)
    assert f"{other.name} contains non-finite onset or duration." in report.errors
    assert dataset_snapshot(study) == before


@pytest.mark.parametrize("cause", ["missing", "encoding", "field-size"])
def test_hed_reports_table_errors_alongside_sidecar_errors(tmp_path: Path, cause: str) -> None:
    """The annotation API can still detect declared HED without readable event rows."""
    path = tmp_path / "sub-01_task-cue_events.tsv"
    sidecar = path.with_suffix(".json")
    sidecar.write_text('{"trial_type":{"HED":"Bad/"}}', encoding="utf-8")
    if cause == "encoding":
        path.write_bytes(b"\xff")
    elif cause == "field-size":
        path.write_bytes(b"x" * (csv.field_size_limit() + 1))
    uses, errors = validate_events_hed_files(path, sidecar)
    assert uses and len(errors) == 2
    assert errors[0] == f"{path.name} could not be read as a UTF-8 TSV."
    assert errors[1].startswith(f"{sidecar.name} column 'trial_type' invalid HED")


def test_present_unreadable_sidecar_is_not_treated_as_absent(tmp_path: Path) -> None:
    """A directory at the sidecar path must produce a diagnostic."""
    path = tmp_path / "sub-01_task-stim_events.tsv"
    path.write_text("HED\n(Unclosed\n", encoding="utf-8")
    sidecar = path.with_suffix(".json")
    sidecar.mkdir()
    uses, errors = validate_events_hed_files(path, sidecar)
    assert uses and len(errors) == 2
    assert "row 2 invalid HED" in errors[0]
    assert sidecar.name in errors[1] and "could not be read" in errors[1]


def test_annotation_diagnostics_remain_in_file_then_column_order(tmp_path: Path) -> None:
    """Keep standalone checks annotation-only, including an empty HED table."""
    path = tmp_path / "sub-01_task-stim_events.tsv"
    path.write_text("onset\tduration\ttrial_type\tvalue\tHED\n", encoding="utf-8")
    assert validate_events_hed_files(path, None) == (True, [])
    sidecar = path.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "n/a": "reserved",
                "value": {"HED": {"1": "Cue"}},
                "trial_type": {"HED": {"blink": "Action"}},
            }
        ),
        encoding="utf-8",
    )
    with path.open("a", encoding="utf-8") as handle:
        handle.write("bad\tNaN\tother\t1\tCue\n0\t0\tblink\t2\tBad/\n")
    uses, errors = validate_events_hed_files(path, sidecar)
    assert uses and len(errors) == 5
    assert "row 3 invalid HED" in errors[0]
    assert "SIDECAR_INVALID" in errors[1]
    assert "row 2 repeats" in errors[2] and "TAG_EXPRESSION_REPEATED" in errors[2]
    assert "row 3 column 'value'" in errors[3] and "SIDECAR_KEY_MISSING" in errors[3]
    assert "row 2 column 'trial_type'" in errors[4] and "SIDECAR_KEY_MISSING" in errors[4]


def test_missing_timing_does_not_mask_behaviour_annotations(behaviour: tuple[Path, Path]) -> None:
    """Keep checking all files and all declarations when a required column is absent."""
    study, path = behaviour
    path.write_text("duration\ttrial_type\tHED\n0\tfoo\tBad/\n", encoding="utf-8")
    report = validate_bids_multimodal_dataset(study)
    assert not report.valid
    assert f"{path.name} missing required column 'onset'." in report.errors
    assert any("row 2 invalid HED" in error for error in report.errors)
    assert any("HEDVersion" in error for error in report.errors)


def test_custom_behaviour_policy_runs_with_annotation_validation(
    behaviour: tuple[Path, Path],
) -> None:
    """A caller can apply study-specific rules and still receive HED diagnostics."""
    study, path = behaviour
    path.write_text("trial_type\tHED\ncue\tBad/\n", encoding="utf-8")

    def require_stimulus(root: Path, table: Path, errors: list[str], checked: list[str]) -> None:
        """Require an explicit stimulus reference for every task."""
        checked.append(table.relative_to(root).as_posix())
        with table.open(encoding="utf-8") as handle:
            if "stim_file" not in next(handle).strip().split("\t"):
                errors.append(f"Missing stimulus reference in {table.name}")

    messages: list[str] = []
    files: list[str] = []
    counts = check_physio_and_eyetrack_files(
        study, set(), messages, files, check_events_fn=require_stimulus
    )
    assert counts == (0, 0, True)
    assert files == [path.relative_to(study).as_posix()]
    assert len(messages) == 2
    assert messages[0] == f"Missing stimulus reference in {path.name}"
    assert "row 2 invalid HED" in messages[1]


def test_quoted_cells_and_short_rows_keep_logical_record_numbers(tmp_path: Path) -> None:
    """Ignore blank lines and surplus cells without moving annotation columns."""
    path = tmp_path / "sub-01_task-steps_events.tsv"
    path.write_text(
        'value\tHED\ttrial_type\r\n\r\n"two\tparts"\tn/a\tcue\r\n'
        '"line\nbreak"\tBlink\tend\textra\r\n'
        "known\r\nother\tBad/\r\n",
        encoding="utf-8",
        newline="",
    )
    sidecar = path.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "value": {"HED": {"two\tparts": "Action", "line\nbreak": "Blink", "known": "Cue"}},
                "trial_type": {"HED": {"cue": "Cue", "end": "Label/End"}},
                "absent": {"HED": {"x": "Action"}},
            }
        ),
        encoding="utf-8",
    )
    uses, errors = validate_events_hed_files(path, sidecar)
    assert uses and len(errors) == 3
    assert "row 5 invalid HED" in errors[0]
    assert "row 3 repeats sidecar HED tag 'Blink'" in errors[1]
    assert "row 5 column 'value' value 'other'" in errors[2]


def test_late_field_overflow_preserves_previous_hed_findings(tmp_path: Path) -> None:
    """Keep declarations and earlier invalid tags when a later row exceeds the CSV limit."""
    path = tmp_path / "sub-01_task-long_events.tsv"
    path.write_text("HED\nBad/\n" + "x" * (csv.field_size_limit() + 1), encoding="utf-8")
    uses, errors = validate_events_hed_files(path, None)
    assert uses and len(errors) == 2
    assert errors[0] == f"{path.name} could not be read as a UTF-8 TSV."
    assert "row 2 invalid HED" in errors[1]
