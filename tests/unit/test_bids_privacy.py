# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS dataset privacy checks
"""Exercise privacy findings on disk through the public EEG dataset validator."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from fluctara.research import BidsExportPolicy, export_bids_eeg_dataset, validate_bids_eeg_dataset
from tests.bids_support import dataset_snapshot, sample_recording


@pytest.fixture
def study(tmp_path: Path) -> Path:
    """Publish and verify a complete Parquet dataset before changing any files."""
    output = tmp_path / "study"
    exported = export_bids_eeg_dataset(
        [sample_recording("raw-subject")],
        output,
        policy=BidsExportPolicy(study_name="EEG privacy checks"),
        consent_checker={"raw-subject"}.__contains__,
        telemetry_format="parquet",
    )
    assert exported.validation.valid
    return output


def _write_notes(path: Path, notes: list[str] | list[bytes]) -> None:
    """Store typed notes with the installed Parquet writer."""
    arrow = importlib.import_module("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    parquet.write_table(arrow.Table.from_pylist([{"note": note} for note in notes]), path)


@pytest.mark.parametrize("condition", ["truncated", "binary"])
def test_unreadable_parquet_blocks_validation_and_later_files_are_scanned(
    study: Path, condition: str
) -> None:
    """Return an invalid report for corrupt or unscannable rows and continue to the next file."""
    (companion,) = study.rglob("*.parquet")
    original = companion.read_bytes()
    if condition == "truncated":
        companion.write_bytes(original[:-3])
    else:
        _write_notes(companion, [b"private content"])
    last = study / "z.md"
    last.write_text("contact@example.invalid", encoding="utf-8")
    before = dataset_snapshot(study)
    report = validate_bids_eeg_dataset(study)
    assert not report.valid
    assert report.errors == ()
    relative = companion.relative_to(study).as_posix()
    assert report.pii_findings == (
        f"Parquet file {relative} could not be scanned.",
        "Email pattern detected in z.md.",
    )
    assert dataset_snapshot(study) == before
    companion.write_bytes(original)
    last.unlink()
    assert validate_bids_eeg_dataset(study).valid


def test_parquet_checks_every_batch_and_reports_each_pattern_once(study: Path) -> None:
    """Preserve finding order across distant rows and match non-ASCII source identifiers."""
    notes = ["unrelated"] * 8201
    notes[0] = notes[8199] = "555-123-4567"
    notes[4200] = "contact@example.invalid"
    notes[-1] = "subject účastník-7"
    _write_notes(study / "notes.parquet", notes)
    report = validate_bids_eeg_dataset(study, forbidden_raw_ids=("", "účastník-7"))
    assert not report.valid
    assert report.pii_findings == (
        "Email pattern detected in notes.parquet.",
        "Phone pattern detected in notes.parquet.",
        "Forbidden raw participant identifier leaked into notes.parquet.",
    )


def test_identifier_must_be_a_whole_token_in_text_and_parquet(study: Path) -> None:
    """Treat metacharacters literally and reject only whole identifiers."""
    source = study / "notes.parquet"
    text = study / "study.md"
    text.write_text("A12.7 and 12x7", encoding="utf-8")
    _write_notes(source, ["12.7B", "12x7"])
    assert validate_bids_eeg_dataset(study, forbidden_raw_ids=("12.7",)).valid
    text.write_text("12.7", encoding="utf-8")
    _write_notes(source, ["(12.7)"])
    report = validate_bids_eeg_dataset(study, forbidden_raw_ids=("12.7",))
    assert not report.valid
    assert report.pii_findings == (
        "Forbidden raw participant identifier leaked into notes.parquet.",
        "Forbidden raw participant identifier leaked into study.md.",
    )


def test_unreadable_text_blocks_validation_without_disclosing_its_contents(study: Path) -> None:
    """Name the unreadable file and withhold the bytes that could not be scanned."""
    (study / "notes.md").write_bytes(b"private content\xff")
    report = validate_bids_eeg_dataset(study)
    assert not report.valid
    assert report.pii_findings == ("Text file notes.md could not be scanned.",)


@pytest.mark.parametrize("identifier", ['person"74', r"pair\7", "line\n8"])
def test_parquet_scans_literal_identifiers_without_json_escaping(
    study: Path, identifier: str
) -> None:
    """Preserve quotes, backslashes and line breaks in text fields."""
    _write_notes(study / "notes.parquet", [identifier])
    report = validate_bids_eeg_dataset(study, forbidden_raw_ids=(identifier,))
    assert not report.valid
    assert report.pii_findings == (
        "Forbidden raw participant identifier leaked into notes.parquet.",
    )


def test_parquet_duplicate_columns_and_missing_strings(study: Path) -> None:
    """Inspect both columns with the same name even if the first contains a null."""
    arrow = importlib.import_module("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    table = arrow.Table.from_arrays(
        [
            arrow.array([None, "contact@example.invalid"], type=arrow.large_string()),
            arrow.array(["555-123-4567", "unrelated"]),
        ],
        names=["note", "note"],
    )
    parquet.write_table(table, study / "notes.parquet")
    report = validate_bids_eeg_dataset(study)
    assert not report.valid
    assert report.pii_findings == (
        "Email pattern detected in notes.parquet.",
        "Phone pattern detected in notes.parquet.",
    )


def test_incomplete_parquet_retains_earlier_findings(study: Path) -> None:
    """Keep a proven match when a later column cannot be examined."""
    arrow = importlib.import_module("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    table = arrow.Table.from_pylist([{"note": "raw-7", "attachment": b"private"}])
    parquet.write_table(table, study / "notes.parquet")
    report = validate_bids_eeg_dataset(study, forbidden_raw_ids=("raw-7",))
    assert not report.valid
    assert report.pii_findings == (
        "Forbidden raw participant identifier leaked into notes.parquet.",
        "Parquet file notes.parquet could not be scanned.",
    )


def test_unreadable_compressed_notes_are_a_finding(study: Path) -> None:
    """Keep the bounded gzip reader's diagnosis in the privacy report."""
    (study / "notes.tsv.gz").write_bytes(b"incomplete")
    report = validate_bids_eeg_dataset(study)
    assert not report.valid
    assert len(report.pii_findings) == 1
    assert report.pii_findings[0].startswith("Gzipped TSV file notes.tsv.gz could not be scanned: ")


def test_nested_parquet_scans_strings_without_escape_sequences(study: Path) -> None:
    """Inspect literal fields in structured Parquet metadata as well as flat EEG rows."""
    arrow = importlib.import_module("pyarrow")
    parquet = importlib.import_module("pyarrow.parquet")
    table = arrow.Table.from_pylist([{"visit": {"notes": [None, 'subject"7'], "quality": 8}}])
    parquet.write_table(table, study / "notes.parquet")
    report = validate_bids_eeg_dataset(study, forbidden_raw_ids=('subject"7',))
    assert not report.valid
    assert report.pii_findings == (
        "Forbidden raw participant identifier leaked into notes.parquet.",
    )
