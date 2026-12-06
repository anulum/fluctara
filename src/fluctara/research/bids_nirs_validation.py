# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-NIRS v1.9.0 Validation and Personal-Data Scanning
"""Fail-closed BIDS-NIRS v1.9.0 dataset validator and SNIRF personal-data scanner.

References
----------
Brain Imaging Data Structure (``bids-specification``):

- ``src/schema/rules/files/raw/nirs.yaml``: ``nirs``, ``channels``, and ``events``
  entity order ``sub < ses < task < acq < run``.
- ``src/schema/rules/files/raw/channels.yaml``:

  - ``optodes`` (lines 113–123) allows ``sub``, ``ses``, and ``acq`` only (no
    ``task-`` and no ``run-``).
  - ``coordsystem`` (lines 41–52) allows ``sub``, ``ses``, ``task``, and ``acq``
    (no ``run-``).

- ``src/schema/objects/metadata.yaml``: ``NIRSCoordinateUnits`` allows case-sensitive
  ``"m"``, ``"cm"``, or ``"mm"``.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TypeGuard

from fluctara.devices.optical.snirf_reader import (
    SnirfHdf5UnavailableError,
    extract_snirf_metadata_strings,
    read_snirf,
)
from fluctara.research.bids_model import (
    BIDS_SPEC_VERSION,
    SUBJECT_PATTERN,
    BidsValidationReport,
)

VALID_BIDS_NIRS_COORDINATE_UNITS: frozenset[str] = frozenset({"m", "cm", "mm"})
"""Case-sensitive BIDS ``NIRSCoordinateUnits`` values permitted by schema."""

REQUIRED_OPTODE_COLS: tuple[str, ...] = ("name", "type", "x", "y", "z")
"""Mandatory columns for BIDS-NIRS ``*_optodes.tsv``."""

REQUIRED_NIRS_CHANNEL_COLS: tuple[str, ...] = (
    "name",
    "type",
    "source",
    "detector",
    "wavelength_nominal",
    "units",
)
"""Mandatory columns for BIDS-NIRS ``*_channels.tsv``."""

_REQUIRED_NIRS_JSON_KEYS: tuple[str, ...] = (
    "TaskName",
    "SamplingFrequency",
    "NIRSChannelCount",
    "NIRSSourceOptodeCount",
    "NIRSDetectorOptodeCount",
)
_OPTODES_ENTITY_ORDER: tuple[str, ...] = ("sub", "ses", "acq")
_COORDSYSTEM_ENTITY_ORDER: tuple[str, ...] = ("sub", "ses", "task", "acq")
_NIRS_RUN_ENTITY_ORDER: tuple[str, ...] = ("sub", "ses", "task", "acq", "run")

_EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}(?:[\s-]\d{2,4}){2,4}|(?:\(?\d{3}\)?[\s-])\d{3}[\s-]\d{4})(?!\d)"
)
_SCAN_TEXT_SUFFIXES = {".json", ".tsv", ".md"}


def _is_positive_number(value: Any) -> TypeGuard[int | float]:
    """Return True when ``value`` is a positive finite int or float (excluding bool)."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def _parse_entities(stem: str) -> list[tuple[str, str]] | None:
    """Parse ``key-value`` BIDS entities from an underscore-separated filename stem."""
    parsed: list[tuple[str, str]] = []
    for token in stem.split("_"):
        key, sep, val = token.partition("-")
        if not sep or not key or not val:
            return None
        parsed.append((key, val))
    return parsed


def _entities_follow_order(
    entities: Sequence[tuple[str, str]],
    allowed_order: tuple[str, ...],
) -> bool:
    """Return True iff entity keys are allowed, start with ``sub``, and follow schema order."""
    if not entities or entities[0][0] != "sub":
        return False
    prev_rank = -1
    for key, _val in entities:
        if key not in allowed_order:
            return False
        rank = allowed_order.index(key)
        if rank <= prev_rank:
            return False
        prev_rank = rank
    return True


def _validate_nirs_entity_filenames(root: Path, errors: list[str]) -> None:
    """Reject ``*_optodes.tsv`` or ``*_coordsystem.json`` carrying disallowed BIDS entities."""
    for optodes_path in sorted(root.glob("sub-*/**/nirs/*_optodes.tsv")):
        stem = optodes_path.name[: -len("_optodes.tsv")]
        entities = _parse_entities(stem)
        if entities is None or not _entities_follow_order(entities, _OPTODES_ENTITY_ORDER):
            errors.append(
                f"Invalid BIDS-NIRS optodes filename '{optodes_path.name}'; "
                "only sub, ses, and acq entities are permitted (no task or run)."
            )
    for coords_path in sorted(root.glob("sub-*/**/nirs/*_coordsystem.json")):
        stem = coords_path.name[: -len("_coordsystem.json")]
        entities = _parse_entities(stem)
        if entities is None or not _entities_follow_order(entities, _COORDSYSTEM_ENTITY_ORDER):
            errors.append(
                f"Invalid BIDS-NIRS coordsystem filename '{coords_path.name}'; "
                "only sub, ses, task, and acq entities are permitted (no run)."
            )


def _probe_stems_for_nirs_prefix(prefix: str) -> tuple[str, str] | None:
    """Return ``(probe_stem, task_probe_stem)`` for a valid ``*_nirs.json`` prefix."""
    entities = _parse_entities(prefix)
    if entities is None or not _entities_follow_order(entities, _NIRS_RUN_ENTITY_ORDER):
        return None
    by_key = dict(entities)
    if "task" not in by_key:
        return None
    probe_parts = [f"sub-{by_key['sub']}"]
    task_parts = [f"sub-{by_key['sub']}"]
    if "ses" in by_key:
        probe_parts.append(f"ses-{by_key['ses']}")
        task_parts.append(f"ses-{by_key['ses']}")
    task_parts.append(f"task-{by_key['task']}")
    if "acq" in by_key:
        probe_parts.append(f"acq-{by_key['acq']}")
        task_parts.append(f"acq-{by_key['acq']}")
    return "_".join(probe_parts), "_".join(task_parts)


def scan_nirs_pii(root: Path, forbidden_raw_ids: Sequence[str]) -> list[str]:
    """Scan all text files and SNIRF HDF5 metadata tags for e-mail, phone, and raw IDs."""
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
        elif file_path.suffix == ".snirf":
            try:
                tags = extract_snirf_metadata_strings(file_path)
            except (SnirfHdf5UnavailableError, ValueError) as exc:
                findings.append(f"SNIRF file {rel} could not be scanned: {exc}")
                continue
            content = json.dumps(tags, separators=(",", ":"))
        else:
            continue
        if _EMAIL_RE.search(content):
            findings.append(f"Email pattern detected in {rel}.")
        if _PHONE_RE.search(content):
            findings.append(f"Phone pattern detected in {rel}.")
        if any(pat.search(content) for pat in patterns):
            findings.append(f"Forbidden raw participant identifier leaked into {rel}.")
    return findings


def _validate_top_level(root: Path, checked: list[str], errors: list[str]) -> set[str]:
    """Validate ``dataset_description.json`` and ``participants.tsv``; return listed subjects."""
    desc_path = root / "dataset_description.json"
    if not desc_path.is_file():
        errors.append("Missing required top-level dataset_description.json.")
    else:
        checked.append("dataset_description.json")
        try:
            desc = json.loads(desc_path.read_text(encoding="utf-8"))
        except ValueError:
            errors.append("dataset_description.json is not valid JSON.")
        else:
            if not isinstance(desc, dict):
                errors.append("dataset_description.json must contain a JSON object.")
            else:
                if desc.get("BIDSVersion") != BIDS_SPEC_VERSION:
                    errors.append(
                        f"dataset_description.json BIDSVersion must be {BIDS_SPEC_VERSION!r}."
                    )
                if not desc.get("Name"):
                    errors.append("dataset_description.json missing required 'Name'.")

    listed_subjects: set[str] = set()
    participants_path = root / "participants.tsv"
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
                        listed_subjects.add(pid)
                    else:
                        errors.append(f"Invalid BIDS subject label in participants.tsv: {pid!r}.")
    return listed_subjects


def _validate_nirs_companions(
    root: Path,
    nirs_json: Path,
    checked: list[str],
    errors: list[str],
) -> None:
    """Validate SNIRF, optodes TSV, coordsystem JSON, and channels TSV for one NIRS run."""
    prefix = nirs_json.name[: -len("_nirs.json")]
    stems = _probe_stems_for_nirs_prefix(prefix)
    if stems is None:
        errors.append(f"Invalid BIDS-NIRS recording filename '{nirs_json.name}'.")
        return
    probe_stem, task_probe_stem = stems

    snirf_path = nirs_json.with_name(f"{prefix}_nirs.snirf")
    if not snirf_path.is_file():
        errors.append(f"Missing matching SNIRF file '{snirf_path.name}'.")
    else:
        checked.append(snirf_path.relative_to(root).as_posix())
        try:
            read_snirf(snirf_path)
        except (SnirfHdf5UnavailableError, ValueError) as exc:
            errors.append(f"Invalid SNIRF file '{snirf_path.name}': {exc}")

    optodes_path = nirs_json.with_name(f"{probe_stem}_optodes.tsv")
    if not optodes_path.is_file():
        errors.append(f"Missing matching optodes TSV '{optodes_path.name}'.")
    else:
        checked.append(optodes_path.relative_to(root).as_posix())
        with optodes_path.open("r", encoding="utf-8", newline="") as handle:
            opt_reader = csv.DictReader(handle, delimiter="\t")
            opt_fields = set(opt_reader.fieldnames or ())
            for col in REQUIRED_OPTODE_COLS:
                if col not in opt_fields:
                    errors.append(f"{optodes_path.name} missing required column '{col}'.")

    probe_coords = nirs_json.with_name(f"{probe_stem}_coordsystem.json")
    task_coords = nirs_json.with_name(f"{task_probe_stem}_coordsystem.json")
    coords_path = probe_coords if probe_coords.is_file() else task_coords
    if not coords_path.is_file():
        errors.append(f"Missing matching coordsystem JSON '{probe_coords.name}'.")
    else:
        checked.append(coords_path.relative_to(root).as_posix())
        try:
            coords = json.loads(coords_path.read_text(encoding="utf-8"))
        except ValueError:
            errors.append(f"{coords_path.name} is not valid JSON.")
        else:
            if not isinstance(coords, dict) or not coords.get("NIRSCoordinateSystem"):
                errors.append(f"{coords_path.name} missing required 'NIRSCoordinateSystem'.")
            elif coords.get("NIRSCoordinateUnits") not in VALID_BIDS_NIRS_COORDINATE_UNITS:
                errors.append(
                    f"{coords_path.name} NIRSCoordinateUnits must be one of "
                    f"{sorted(VALID_BIDS_NIRS_COORDINATE_UNITS)}."
                )

    channels_path = nirs_json.with_name(f"{prefix}_channels.tsv")
    if not channels_path.is_file():
        errors.append(f"Missing matching channels TSV '{channels_path.name}'.")
    else:
        checked.append(channels_path.relative_to(root).as_posix())
        with channels_path.open("r", encoding="utf-8", newline="") as handle:
            ch_reader = csv.DictReader(handle, delimiter="\t")
            ch_fields = set(ch_reader.fieldnames or ())
            for col in REQUIRED_NIRS_CHANNEL_COLS:
                if col not in ch_fields:
                    errors.append(f"{channels_path.name} missing required column '{col}'.")


def validate_bids_nirs_dataset(
    root: Path,
    *,
    forbidden_raw_ids: Sequence[str] = (),
) -> BidsValidationReport:
    """Validate a BIDS-NIRS v1.9.0 dataset fail closed across schema, SNIRF, and PII.

    Parameters
    ----------
    root : Path
        Dataset root directory.
    forbidden_raw_ids : Sequence[str]
        Raw participant identifiers forbidden across every text and ``.snirf`` file.

    Returns
    -------
    BidsValidationReport
        Validation status, checked paths, schema errors, and PII findings.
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
    listed_subjects = _validate_top_level(root, checked, errors)
    _validate_nirs_entity_filenames(root, errors)

    nirs_json_files = sorted(root.glob("sub-*/**/nirs/*_nirs.json"))
    if not nirs_json_files:
        errors.append("Dataset contains no BIDS-NIRS '*_nirs.json' sidecar files.")

    for nirs_json in nirs_json_files:
        rel_json = nirs_json.relative_to(root).as_posix()
        checked.append(rel_json)
        sub_dir = nirs_json.relative_to(root).parts[0]
        if listed_subjects and sub_dir not in listed_subjects:
            errors.append(f"Subject directory {sub_dir!r} is absent from participants.tsv.")
        try:
            meta = json.loads(nirs_json.read_text(encoding="utf-8"))
        except ValueError:
            errors.append(f"{rel_json} is not valid JSON.")
            continue
        if not isinstance(meta, dict):
            errors.append(f"{rel_json} must contain a JSON object.")
            continue
        for key in _REQUIRED_NIRS_JSON_KEYS:
            if key not in meta:
                errors.append(f"{rel_json} missing required BIDS-NIRS key '{key}'.")
        if not _is_positive_number(meta.get("SamplingFrequency")):
            errors.append(f"{rel_json} SamplingFrequency must be a positive finite number.")
        _validate_nirs_companions(root, nirs_json, checked, errors)

    pii_findings = scan_nirs_pii(root, forbidden_raw_ids)
    return BidsValidationReport(
        valid=(not errors and not pii_findings),
        bids_version=BIDS_SPEC_VERSION,
        checked_files=tuple(sorted(set(checked))),
        errors=tuple(errors),
        pii_findings=tuple(pii_findings),
    )
