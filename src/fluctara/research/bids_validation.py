# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG v1.9.0 dataset validation
"""Validate a BIDS-EEG v1.9.0 dataset and scan it for personal data.

:func:`validate_bids_eeg_dataset` checks the top-level description and participant table,
every ``*_eeg.json`` recording with its BrainVision files, channels and events, scans every
text and Parquet file for e-mail addresses, phone numbers and forbidden raw identifiers,
and runs the official ``bids-validator`` when one is installed or required.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fluctara.research.bids_hed import validate_events_hed_files
from fluctara.research.bids_model import (
    BIDS_SPEC_VERSION,
    SUBJECT_PATTERN,
    SUPPORTED_BIDS_SPEC_VERSIONS,
    BidsValidationReport,
)
from fluctara.research.bids_multimodal_io import read_bounded_gzip_text
from fluctara.research.bids_multimodal_validation import (
    check_physio_and_eyetrack_files,
    extract_official_validator_errors,
    validate_bids_filename_entities,
)
from fluctara.research.bids_telemetry import read_telemetry_parquet
from fluctara.research.brainvision import read_brainvision_eeg

_EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}(?:[\s-]\d{2,4}){2,4}|(?:\(?\d{3}\)?[\s-])\d{3}[\s-]\d{4})(?!\d)"
)
_REQUIRED_EEG_JSON_KEYS = (
    "TaskName",
    "SamplingFrequency",
    "PowerLineFrequency",
    "EEGReference",
    "RecordingType",
    "SoftwareFilters",
)
_REQUIRED_CHANNELS_COLS = ("name", "type", "units")
_REQUIRED_EVENTS_COLS = ("onset", "duration", "trial_type")
_SCAN_TEXT_SUFFIXES = {".json", ".tsv", ".jsonl", ".vhdr", ".vmrk", ".md"}
_VERSION_TIMEOUT_S = 15
_RUN_TIMEOUT_S = 60


def _parse_json_object_from_output(raw_output: str) -> dict[str, Any]:
    """Extract the JSON report from CLI output that may start with warnings.

    Parameters
    ----------
    raw_output : str
        Standard output, or standard error when the output is empty.

    Returns
    -------
    dict[str, Any]
        The first JSON object in the output that has an ``issues`` key.

    Raises
    ------
    ValueError
        When no such object is present.
    """
    for idx, ch in enumerate(raw_output):
        if ch != "{":
            continue
        try:
            parsed = json.loads(raw_output[idx:])
        except ValueError:
            continue
        if isinstance(parsed, dict) and "issues" in parsed:
            return parsed
    raise ValueError("Official bids-validator did not emit a parseable JSON report.")


def run_official_bids_validator(
    root: Path,
    *,
    validator_bin: str | None = None,
) -> tuple[bool, tuple[str, ...], str | None]:
    """Run the official ``bids-validator`` CLI on ``root`` when one is available.

    A validator that cannot start, times out, or prints no JSON report counts as a run
    with one error, so a required validation never passes by accident.

    Parameters
    ----------
    root : Path
        The dataset root.
    validator_bin : str | None
        Explicit executable; otherwise ``FLUCTARA_BIDS_VALIDATOR_BIN``, then
        ``bids-validator`` on ``PATH``.

    Returns
    -------
    tuple[bool, tuple[str, ...], str | None]
        Whether a validator ran, its errors, and the version it reported. With no
        executable at all: ``(False, (), None)``.
    """
    resolved = (
        validator_bin
        or os.environ.get("FLUCTARA_BIDS_VALIDATOR_BIN")
        or shutil.which("bids-validator")
    )
    if not resolved:
        return False, (), None

    version: str | None = None
    try:
        ver_proc = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=_VERSION_TIMEOUT_S,
        )
        proc = subprocess.run(
            [resolved, "--json", str(root)],
            capture_output=True,
            text=True,
            check=False,
            timeout=_RUN_TIMEOUT_S,
        )
    except OSError as exc:
        return True, (f"Official bids-validator failed to execute: {exc}",), None
    except subprocess.TimeoutExpired as exc:
        return True, (f"Official bids-validator timed out after {exc.timeout} s.",), None
    ver_text = (ver_proc.stdout or ver_proc.stderr).strip().splitlines()
    if ver_text:
        version = ver_text[-1].strip()

    combined = proc.stdout if proc.stdout.strip() else proc.stderr
    try:
        payload = _parse_json_object_from_output(combined)
    except ValueError as exc:
        return True, (f"Official bids-validator failed (rc={proc.returncode}): {exc}",), version

    formatted = extract_official_validator_errors(payload)
    return True, tuple(formatted), version


def _check_description(root: Path, errors: list[str], checked: list[str]) -> dict[str, Any] | None:
    """Check ``dataset_description.json`` for the version, name and dataset type.

    Parameters
    ----------
    root : Path
        The dataset root.
    errors : list[str]
        Receives every violation.
    checked : list[str]
        Receives the inspected path.

    Returns
    -------
    dict[str, Any] | None
        The parsed JSON document when valid JSON and a mapping, else ``None``.
    """
    desc_path = root / "dataset_description.json"
    if not desc_path.is_file():
        errors.append("Missing required top-level dataset_description.json.")
        return None
    checked.append("dataset_description.json")
    try:
        desc = json.loads(desc_path.read_text(encoding="utf-8"))
    except ValueError:
        errors.append("dataset_description.json is not valid JSON.")
        return None
    if not isinstance(desc, dict):
        errors.append("dataset_description.json must contain a JSON object.")
        return None
    if desc.get("BIDSVersion") not in SUPPORTED_BIDS_SPEC_VERSIONS:
        errors.append(
            f"dataset_description.json BIDSVersion must be one of "
            f"{SUPPORTED_BIDS_SPEC_VERSIONS}, got {desc.get('BIDSVersion')!r}."
        )
    if not desc.get("Name"):
        errors.append("dataset_description.json missing required 'Name'.")
    if desc.get("DatasetType") not in {"raw", "derivative"}:
        errors.append("dataset_description.json DatasetType must be 'raw' or 'derivative'.")
    return desc


def _check_participants(root: Path, errors: list[str], checked: list[str]) -> set[str]:
    """Check ``participants.tsv`` and that it lists exactly the subject directories.

    Parameters
    ----------
    root : Path
        The dataset root.
    errors : list[str]
        Receives every violation.
    checked : list[str]
        Receives the inspected path.

    Returns
    -------
    set[str]
        The valid subject identifiers the table lists.
    """
    participants_path = root / "participants.tsv"
    listed: set[str] = set()
    if not participants_path.is_file():
        errors.append("Missing required top-level participants.tsv.")
    else:
        checked.append("participants.tsv")
        with participants_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            if "participant_id" not in (reader.fieldnames or []):
                errors.append("participants.tsv missing required 'participant_id' column.")
            else:
                for row in reader:
                    pid = row.get("participant_id", "")
                    if SUBJECT_PATTERN.match(pid):
                        listed.add(pid)
                    else:
                        errors.append(f"Invalid BIDS subject label in participants.tsv: {pid!r}.")
    on_disk = {p.name for p in root.iterdir() if p.is_dir() and p.name.startswith("sub-")}
    if listed:
        for orphan in sorted(on_disk - listed):
            errors.append(f"Subject directory {orphan!r} is absent from participants.tsv.")
    for missing in sorted(listed - on_disk):
        errors.append(f"Subject {missing!r} in participants.tsv has no directory on disk.")
    return listed


def _check_sidecar(meta: dict[str, Any], rel_json: str, errors: list[str]) -> None:
    """Check the required keys and values of one ``*_eeg.json`` sidecar.

    Parameters
    ----------
    meta : dict[str, Any]
        The parsed sidecar.
    rel_json : str
        Its path relative to the dataset root, for messages.
    errors : list[str]
        Receives every violation.
    """
    for key in _REQUIRED_EEG_JSON_KEYS:
        if key not in meta:
            errors.append(f"{rel_json} missing required BIDS-EEG v1.9.0 key '{key}'.")
    sfreq = meta.get("SamplingFrequency")
    if not isinstance(sfreq, (int, float)) or not math.isfinite(sfreq) or sfreq <= 0:
        errors.append(f"{rel_json} SamplingFrequency must be a positive number.")
    if meta.get("PowerLineFrequency") not in {50, 60}:
        errors.append(f"{rel_json} PowerLineFrequency must be 50 or 60 Hz.")
    sw_filters = meta.get("SoftwareFilters")
    if sw_filters != "n/a" and not (isinstance(sw_filters, dict) and len(sw_filters) > 0):
        errors.append(f"{rel_json} SoftwareFilters must be 'n/a' or a non-empty filter object.")


def _check_primary_recording(
    root: Path, eeg_json_path: Path, prefix: str, errors: list[str], checked: list[str]
) -> list[str] | None:
    """Check the recording file that belongs to one sidecar.

    Parameters
    ----------
    root : Path
        The dataset root.
    eeg_json_path : Path
        The sidecar.
    prefix : str
        The sidecar's BIDS stem.
    errors : list[str]
        Receives every violation.
    checked : list[str]
        Receives the inspected paths.

    Returns
    -------
    list[str] | None
        The BrainVision channel names, when a readable BrainVision recording is present.
    """
    rel_json = eeg_json_path.relative_to(root).as_posix()
    legacy_tsv = eeg_json_path.with_name(f"{prefix}_eeg.tsv")
    if legacy_tsv.is_file():
        errors.append(
            f"Non-compliant BIDS-EEG primary recording '{legacy_tsv.name}' found; "
            "use BrainVision (.vhdr/.vmrk/.eeg), EDF, BDF, or EEGLAB (.set)."
        )
    vhdr_path = eeg_json_path.with_name(f"{prefix}_eeg.vhdr")
    if not vhdr_path.is_file():
        alternatives = ("edf", "bdf", "set")
        if not any(
            eeg_json_path.with_name(f"{prefix}_eeg.{ext}").is_file() for ext in alternatives
        ):
            errors.append(
                f"Missing BIDS-EEG v1.9.0 primary recording for {rel_json} "
                "(.vhdr/.vmrk/.eeg, .edf, .bdf, or .set)."
            )
        return None
    checked.append(vhdr_path.relative_to(root).as_posix())
    vmrk_path = eeg_json_path.with_name(f"{prefix}_eeg.vmrk")
    if vmrk_path.is_file():
        checked.append(vmrk_path.relative_to(root).as_posix())
    else:
        errors.append(f"Missing BrainVision marker file '{vmrk_path.name}'.")
    eeg_bin_path = eeg_json_path.with_name(f"{prefix}_eeg.eeg")
    if not eeg_bin_path.is_file():
        errors.append(f"Missing BrainVision binary file '{eeg_bin_path.name}'.")
        return None
    checked.append(eeg_bin_path.relative_to(root).as_posix())
    try:
        channels, _sfreq, _rows = read_brainvision_eeg(vhdr_path)
    except ValueError as exc:
        errors.append(f"Malformed BrainVision recording '{vhdr_path.name}': {exc}")
        return None
    return channels


def _check_channels(
    root: Path,
    channels_path: Path,
    bv_channels: list[str] | None,
    errors: list[str],
    checked: list[str],
) -> None:
    """Check a ``*_channels.tsv`` file's columns and that it matches the recording.

    Parameters
    ----------
    root : Path
        The dataset root.
    channels_path : Path
        The channels table.
    bv_channels : list[str] | None
        Channel names from the BrainVision header, when one was read.
    errors : list[str]
        Receives every violation.
    checked : list[str]
        Receives the inspected path.
    """
    if not channels_path.is_file():
        errors.append(f"Missing matching channels TSV for {channels_path.name}.")
        return
    checked.append(channels_path.relative_to(root).as_posix())
    with channels_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        fields = set(reader.fieldnames or ())
        for col in _REQUIRED_CHANNELS_COLS:
            if col not in fields:
                errors.append(f"{channels_path.name} missing required column '{col}'.")
        names = [row.get("name", "") for row in reader]
    if bv_channels is not None and "name" in fields and names != bv_channels:
        errors.append(
            f"{channels_path.name} channels {names!r} do not match "
            f"BrainVision header channels {bv_channels!r}."
        )


def _check_events(root: Path, events_path: Path, errors: list[str], checked: list[str]) -> None:
    """Check a ``*_events.tsv`` file's columns and that its timing is numeric and ordered.

    Parameters
    ----------
    root : Path
        The dataset root.
    events_path : Path
        The events table.
    errors : list[str]
        Receives every violation.
    checked : list[str]
        Receives the inspected path.
    """
    if not events_path.is_file():
        errors.append(f"Missing matching events TSV for {events_path.name}.")
        return
    checked.append(events_path.relative_to(root).as_posix())
    with events_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        fields = set(reader.fieldnames or ())
        for col in _REQUIRED_EVENTS_COLS:
            if col not in fields:
                errors.append(f"{events_path.name} missing required column '{col}'.")
        if not {"onset", "duration"} <= fields:
            return
        prev_onset = -1.0
        for row in reader:
            try:
                onset = float(row["onset"])
                duration = float(row["duration"])
            except ValueError:
                errors.append(f"{events_path.name} contains non-numeric onset or duration.")
                continue
            if onset < prev_onset or onset < 0 or duration < 0:
                errors.append(f"{events_path.name} contains non-monotonic or negative timing.")
            prev_onset = onset


def _scan_for_personal_data(root: Path, forbidden_raw_ids: Sequence[str]) -> list[str]:
    """Scan every text, gzipped TSV and Parquet file for e-mail, phone and forbidden identifiers.

    Parameters
    ----------
    root : Path
        The dataset root.
    forbidden_raw_ids : Sequence[str]
        Raw identifiers that must not appear as a whole token anywhere.

    Returns
    -------
    list[str]
        One finding per pattern and file.
    """
    patterns = [
        re.compile(rf"(?<![A-Za-z0-9]){re.escape(rid)}(?![A-Za-z0-9])")
        for rid in forbidden_raw_ids
        if rid.strip()
    ]
    findings: list[str] = []
    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(root).as_posix()
        if file_path.suffix in _SCAN_TEXT_SUFFIXES or file_path.name == "README":
            content = file_path.read_text(encoding="utf-8")
        elif file_path.name.endswith(".tsv.gz"):
            try:
                content = read_bounded_gzip_text(file_path)
            except ValueError as exc:
                findings.append(f"Gzipped TSV file {rel} could not be scanned: {exc}")
                continue
        elif file_path.suffix == ".parquet":
            try:
                _schema, rows = read_telemetry_parquet(file_path)
            except RuntimeError:
                findings.append(f"Parquet file {rel} could not be scanned without pyarrow.")
                continue
            content = json.dumps(rows, separators=(",", ":"))
        else:
            continue
        if _EMAIL_RE.search(content):
            findings.append(f"Email pattern detected in {rel}.")
        if _PHONE_RE.search(content):
            findings.append(f"Phone pattern detected in {rel}.")
        if any(pattern.search(content) for pattern in patterns):
            findings.append(f"Forbidden raw participant identifier leaked into {rel}.")
    return findings


def validate_bids_eeg_dataset(
    root: Path,
    *,
    forbidden_raw_ids: Sequence[str] = (),
    require_official_validator: bool = False,
    official_validator_bin: str | None = None,
    allow_non_eeg_modalities: bool = False,
) -> BidsValidationReport:
    """Validate a directory against BIDS v1.9.0 rules (EEG, physio, eye-tracking, HED) and PII.

    Parameters
    ----------
    root : Path
        Root directory of the BIDS dataset.
    forbidden_raw_ids : Sequence[str]
        Raw internal participant identifiers that must never appear in any exported text,
        TSV, gzipped TSV, JSON, BrainVision header or Parquet telemetry file.
    require_official_validator : bool
        When True (or when ``FLUCTARA_BIDS_REQUIRE_OFFICIAL_VALIDATOR=1``), fail closed if
        no official ``bids-validator`` executable is available.
    official_validator_bin : str | None
        Optional explicit path to the ``bids-validator`` executable.
    allow_non_eeg_modalities : bool
        When True, datasets containing ``*_physio.json`` or ``*_eyetrack.json``
        without ``*_eeg.json`` are accepted.

    Returns
    -------
    BidsValidationReport
        Checked files, BIDS errors, personal-data findings and the official validator's
        status. ``valid`` is true only with no error and no finding.
    """
    if not root.is_dir():
        return BidsValidationReport(
            valid=False,
            bids_version=BIDS_SPEC_VERSION,
            checked_files=(),
            errors=(f"Dataset root {root} is not a directory.",),
            pii_findings=(),
        )
    errors: list[str] = []
    checked: list[str] = []
    desc = _check_description(root, errors, checked)
    listed_subjects = _check_participants(root, errors, checked)

    uses_hed = False
    eeg_json_files = sorted(root.glob("sub-*/**/eeg/*_eeg.json"))
    for eeg_json_path in eeg_json_files:
        rel_json = eeg_json_path.relative_to(root).as_posix()
        checked.append(rel_json)
        sub_dir = eeg_json_path.relative_to(root).parts[0]
        if listed_subjects and sub_dir not in listed_subjects:
            errors.append(f"Subject directory {sub_dir!r} is absent from participants.tsv.")
        try:
            meta = json.loads(eeg_json_path.read_text(encoding="utf-8"))
        except ValueError:
            errors.append(f"{rel_json} is not valid JSON.")
            continue
        _check_sidecar(meta, rel_json, errors)
        prefix = eeg_json_path.name[: -len("_eeg.json")]
        bv_channels = _check_primary_recording(root, eeg_json_path, prefix, errors, checked)
        _check_channels(
            root, eeg_json_path.with_name(f"{prefix}_channels.tsv"), bv_channels, errors, checked
        )
        events_path = eeg_json_path.with_name(f"{prefix}_events.tsv")
        _check_events(root, events_path, errors, checked)
        if events_path.is_file():
            ev_uses_hed, hed_errors = validate_events_hed_files(
                events_path, eeg_json_path.with_name(f"{prefix}_events.json")
            )
            uses_hed = uses_hed or ev_uses_hed
            errors.extend(hed_errors)

    validate_bids_filename_entities(root, errors)
    physio_count, eyetrack_count, beh_uses_hed = check_physio_and_eyetrack_files(
        root,
        listed_subjects,
        errors,
        checked,
        check_events_fn=_check_events,
    )
    uses_hed = uses_hed or beh_uses_hed

    if eyetrack_count > 0 and desc is not None and desc.get("BIDSVersion") == "1.9.0":
        errors.append(
            "dataset_description.json BIDSVersion must be '1.11.0' or newer when "
            "eye-tracking recordings are present, got '1.9.0'."
        )

    if not eeg_json_files:
        if not allow_non_eeg_modalities:
            errors.append("Dataset contains no BIDS-EEG '*_eeg.json' sidecar files.")
        elif physio_count == 0 and eyetrack_count == 0:
            errors.append("Dataset contains no BIDS EEG, physio, or eye-tracking recordings.")

    if uses_hed and desc is not None:
        hed_ver = desc.get("HEDVersion")
        if not isinstance(hed_ver, str) or not hed_ver.strip():
            errors.append(
                "dataset_description.json missing required 'HEDVersion' for HED annotations."
            )

    pii_findings = _scan_for_personal_data(root, forbidden_raw_ids)

    must_run_official = require_official_validator or (
        os.environ.get("FLUCTARA_BIDS_REQUIRE_OFFICIAL_VALIDATOR", "").strip().lower()
        in {"1", "true", "yes"}
    )
    official_ran, official_errors, official_version = run_official_bids_validator(
        root, validator_bin=official_validator_bin
    )
    errors.extend(official_errors)
    if must_run_official and not official_ran:
        errors.append(
            "Official bids-validator is required but no executable was found on PATH "
            "or in FLUCTARA_BIDS_VALIDATOR_BIN."
        )

    raw_version = desc.get("BIDSVersion") if desc is not None else None
    declared_version = raw_version if isinstance(raw_version, str) else BIDS_SPEC_VERSION
    return BidsValidationReport(
        valid=(not errors and not pii_findings),
        bids_version=declared_version,
        checked_files=tuple(sorted(set(checked))),
        errors=tuple(errors),
        pii_findings=tuple(pii_findings),
        official_validator_ran=official_ran,
        official_validator_version=official_version,
    )


def validate_bids_multimodal_dataset(
    root: Path,
    *,
    forbidden_raw_ids: Sequence[str] = (),
    require_official_validator: bool = False,
    official_validator_bin: str | None = None,
) -> BidsValidationReport:
    """Validate a multimodal BIDS v1.11.1 dataset containing EEG, physio, and/or eye-tracking.

    Parameters
    ----------
    root : Path
        Root directory of the BIDS dataset.
    forbidden_raw_ids : Sequence[str]
        Raw internal participant identifiers forbidden across all exported files.
    require_official_validator : bool
        Fail closed when no official ``bids-validator`` executable is available.
    official_validator_bin : str | None
        Explicit path to ``bids-validator``.

    Returns
    -------
    BidsValidationReport
        Validation report across all detected modalities and personal-data scans.
    """
    return validate_bids_eeg_dataset(
        root,
        forbidden_raw_ids=forbidden_raw_ids,
        require_official_validator=require_official_validator,
        official_validator_bin=official_validator_bin,
        allow_non_eeg_modalities=True,
    )
