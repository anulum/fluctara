# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS v1.11.1 Multimodal Entity, Physio & Eye-Tracking Validation
"""BIDS v1.11.1 entity-order, physiological, eye-tracking, and Deno report validation.

Checks conform to ``bids-standard/bids-specification`` tag ``v1.11.1``
(commit ``f7a04bc2``):

* Entity order: ``src/schema/rules/entities.yaml`` (``run`` before ``recording``).
* Eye tracking: ``src/modality-specific-files/physiological-recordings.md``,
  ``src/schema/rules/tabular_data/physio.yaml``,
  ``src/schema/rules/sidecars/continuous.yaml``, and
  ``src/schema/rules/checks/eyetrack.yaml``.
* Events files: ``src/schema/rules/files/raw/events.yaml`` (no ``recording-`` in
  ``beh`` or ``eeg``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeGuard

from fluctara.research.bids_eyetrack import (
    EYETRACK_REQUIRED_INITIAL_COLUMNS,
    RecordedEye,
    SampleCoordinateSystem,
    read_bids_eyetrack,
)
from fluctara.research.bids_hed import check_recording_events, validate_events_hed_files
from fluctara.research.bids_multimodal import read_bids_physio
from fluctara.research.bids_multimodal_io import BIDS_ENTITY_ORDER

_ENTITY_ORDER_INDEX: dict[str, int] = {key: idx for idx, key in enumerate(BIDS_ENTITY_ORDER)}
_VALID_RECORDED_EYES: frozenset[str] = frozenset(eye.value for eye in RecordedEye)
_VALID_COORD_SYSTEMS: frozenset[str] = frozenset(cs.value for cs in SampleCoordinateSystem)


def _is_finite_number(value: Any) -> TypeGuard[int | float]:
    """Return True when ``value`` is a finite int or float (excluding bool)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _strip_bids_extension(filename: str) -> str:
    """Remove ``.tsv.gz`` or the final single extension from a BIDS filename."""
    if filename.endswith(".tsv.gz"):
        return filename[: -len(".tsv.gz")]
    dot = filename.rfind(".")
    return filename[:dot] if dot > 0 else filename


def extract_official_validator_errors(payload: dict[str, Any]) -> list[str]:
    """Extract formatted error messages from legacy v1 or Deno v2/v3 validator JSON.

    Parameters
    ----------
    payload : dict[str, Any]
        Parsed JSON object returned by ``bids-validator --json``.

    Returns
    -------
    list[str]
        One formatted string per reported BIDS error (warnings are excluded).
    """
    issues = payload.get("issues", {})
    if not isinstance(issues, dict):
        return []
    formatted: list[str] = []
    legacy_errors = issues.get("errors")
    if isinstance(legacy_errors, list):
        for err in legacy_errors:
            if isinstance(err, dict):
                key = err.get("key", "BIDS_ERROR")
                reason = err.get("reason", "Official BIDS validation error.")
                formatted.append(f"Official bids-validator [{key}]: {reason}")
            else:
                formatted.append(f"Official bids-validator: {err}")

    schema_issues = issues.get("issues")
    code_messages = issues.get("codeMessages")
    code_msg_map = code_messages if isinstance(code_messages, dict) else {}
    if isinstance(schema_issues, list):
        for entry in schema_issues:
            if not isinstance(entry, dict):
                continue
            severity = entry.get("severity", "error")
            if severity != "error":
                continue
            code = str(entry.get("code") or "BIDS_ERROR")
            location = str(entry.get("location") or "").strip()
            detail = str(
                entry.get("issueMessage")
                or code_msg_map.get(code)
                or "Official BIDS validation error."
            ).strip()
            loc_prefix = f"{location}: " if location else ""
            formatted.append(f"Official bids-validator [{code}]: {loc_prefix}{detail}")
    return formatted


def extract_official_validator_hed_warnings(payload: dict[str, Any]) -> list[str]:
    """Extract formatted HED warnings from Deno v2/v3 validator JSON output.

    Parameters
    ----------
    payload : dict[str, Any]
        Parsed JSON object returned by ``bids-validator --json``.

    Returns
    -------
    list[str]
        One formatted string per reported ``HED_WARNING`` entry.
    """
    issues = payload.get("issues", {})
    if not isinstance(issues, dict):
        return []
    schema_issues = issues.get("issues")
    if not isinstance(schema_issues, list):
        return []
    formatted: list[str] = []
    for entry in schema_issues:
        if not isinstance(entry, dict) or entry.get("severity") != "warning":
            continue
        code = str(entry.get("code") or "")
        if code != "HED_WARNING":
            continue
        sub_code = str(entry.get("subCode") or "").strip()
        location = str(entry.get("location") or "").strip()
        detail = str(entry.get("issueMessage") or "Official BIDS HED warning.").strip()
        tag = f"{code}/{sub_code}" if sub_code else code
        loc_prefix = f"{location}: " if location else ""
        formatted.append(f"Official bids-validator [{tag}]: {loc_prefix}{detail}")
    return formatted


def validate_bids_filename_entities(root: Path, errors: list[str]) -> None:
    """Verify canonical BIDS v1.11.1 datatype directories, suffixes, and entity order.

    Parameters
    ----------
    root : Path
        Dataset root directory.
    errors : list[str]
        Receives every filename or directory violation found.
    """
    for bad_dir in sorted(root.glob("sub-*/**/eyetrack")):
        if bad_dir.is_dir():
            rel_dir = bad_dir.relative_to(root).as_posix()
            errors.append(
                f"Non-BIDS datatype directory '{rel_dir}'; BIDS v1.11.1 eye-tracking "
                "must use '*_physio' files inside 'beh' or 'eeg'."
            )

    for file_path in sorted(root.glob("sub-*/**/*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(root).as_posix()
        stem = _strip_bids_extension(file_path.name)
        tokens = stem.split("_")
        if len(tokens) < 2:
            continue
        suffix = tokens[-1]
        entity_tokens = tokens[:-1]
        if suffix == "eyetrack":
            errors.append(
                f"Non-BIDS suffix '_eyetrack' in '{rel}'; BIDS v1.11.1 requires "
                "'_physio' with PhysioType 'eyetrack'."
            )
        if (
            suffix == "events"
            and file_path.parent.name in {"beh", "eeg"}
            and any(tok.startswith("recording-") for tok in entity_tokens)
        ):
            errors.append(
                f"Non-BIDS entity 'recording-' on events file '{rel}'; "
                f"'_events' in '{file_path.parent.name}' must omit 'recording-'."
            )

        prev_idx = -1
        prev_key = ""
        for tok in entity_tokens:
            if "-" not in tok:
                continue
            key = tok.split("-", 1)[0]
            idx = _ENTITY_ORDER_INDEX.get(key)
            if idx is None:
                continue
            if idx <= prev_idx:
                errors.append(
                    f"Invalid BIDS entity order in '{rel}': '{key}' must not follow "
                    f"'{prev_key}' (src/schema/rules/entities.yaml)."
                )
            else:
                prev_idx = idx
                prev_key = key


def _check_stimulus_presentation(
    physio_json_path: Path,
    rel_json: str,
    errors: list[str],
) -> None:
    """Verify associated task ``*_events.json`` carries required ``StimulusPresentation``."""
    stem = physio_json_path.name[: -len("_physio.json")]
    task_tokens = [tok for tok in stem.split("_") if not tok.startswith("recording-")]
    task_events_json = physio_json_path.with_name(f"{'_'.join(task_tokens)}_events.json")
    if not task_events_json.is_file():
        errors.append(
            f"{rel_json} uses SampleCoordinateSystem 'gaze-on-screen' but associated "
            f"'{task_events_json.name}' with StimulusPresentation is missing."
        )
        return
    try:
        ev_meta = json.loads(task_events_json.read_text(encoding="utf-8"))
    except ValueError:
        errors.append(f"{task_events_json.name} is not valid JSON.")
        return
    stim = ev_meta.get("StimulusPresentation") if isinstance(ev_meta, dict) else None
    if not isinstance(stim, dict):
        errors.append(
            f"{task_events_json.name} missing required 'StimulusPresentation' for "
            f"'gaze-on-screen' eye-tracking ({rel_json})."
        )
        return
    for req_key in ("ScreenDistance", "ScreenOrigin", "ScreenResolution", "ScreenSize"):
        val = stim.get(req_key)
        if val is None or val == "n/a":
            errors.append(
                f"{task_events_json.name} StimulusPresentation missing required '{req_key}'."
            )


def _check_eyetrack_physio_sidecar(
    physio_json_path: Path,
    rel_json: str,
    meta: dict[str, Any],
    errors: list[str],
    checked: list[str],
) -> None:
    """Validate one ``PhysioType == "eyetrack"`` sidecar and matching ``*_physio.tsv.gz``."""
    if "_recording-" not in physio_json_path.name:
        errors.append(
            f"{rel_json} eye-tracking recording must include a 'recording-<label>' entity."
        )
    if meta.get("RecordedEye") not in _VALID_RECORDED_EYES:
        errors.append(f"{rel_json} RecordedEye must be one of 'left', 'right', or 'cyclopean'.")
    coord_sys = meta.get("SampleCoordinateSystem")
    if coord_sys not in _VALID_COORD_SYSTEMS:
        errors.append(
            f"{rel_json} SampleCoordinateSystem must be one of "
            "'gaze-on-screen', 'eye-in-head', 'gaze-in-world', or 'custom'."
        )
    cols = meta.get("Columns")
    if (
        not isinstance(cols, list)
        or not all(isinstance(c, str) for c in cols)
        or tuple(cols[:3]) != EYETRACK_REQUIRED_INITIAL_COLUMNS
    ):
        errors.append(
            f"{rel_json} eye-tracking Columns must begin with "
            "['timestamp', 'x_coordinate', 'y_coordinate']."
        )
    for req_col in ("x_coordinate", "y_coordinate"):
        col_meta = meta.get(req_col)
        if (
            not isinstance(col_meta, dict)
            or not isinstance(col_meta.get("Units"), str)
            or not col_meta["Units"].strip()
        ):
            errors.append(f"{rel_json} missing required Units metadata for column '{req_col}'.")

    if coord_sys == SampleCoordinateSystem.GAZE_ON_SCREEN.value:
        _check_stimulus_presentation(physio_json_path, rel_json, errors)

    tsv_gz = physio_json_path.with_name(physio_json_path.name[: -len(".json")] + ".tsv.gz")
    if not tsv_gz.is_file():
        errors.append(f"Missing matching eye-tracking recording '{tsv_gz.name}'.")
        return
    checked.append(
        tsv_gz.relative_to(physio_json_path.parents[len(Path(rel_json).parts) - 1]).as_posix()
    )
    try:
        read_bids_eyetrack(tsv_gz)
    except ValueError as exc:
        errors.append(f"Invalid eye-tracking recording '{tsv_gz.name}': {exc}")


def _check_physio_metadata(meta: dict[str, Any], rel_json: str, errors: list[str]) -> None:
    """Validate the sampling and column declarations shared by both recording types."""
    sfreq = meta.get("SamplingFrequency")
    if not _is_finite_number(sfreq) or float(sfreq) <= 0:
        errors.append(f"{rel_json} SamplingFrequency must be a positive finite number.")
    if not _is_finite_number(meta.get("StartTime")):
        errors.append(f"{rel_json} StartTime must be a finite number.")
    cols = meta.get("Columns")
    if not isinstance(cols, list) or not cols or not all(isinstance(c, str) for c in cols):
        errors.append(f"{rel_json} Columns must be a non-empty list of strings.")


def _check_behaviour_events(
    root: Path,
    errors: list[str],
    checked: list[str],
    check_events_fn: Callable[[Path, Path, list[str], list[str]], None] | None,
) -> bool:
    """Check every behavioural run and combine the HED declarations across runs."""
    uses_hed = False
    for table in sorted(root.glob("sub-*/**/beh/*_events.tsv")):
        if check_events_fn is None:
            declared = check_recording_events(root, table, errors, checked)
        else:
            check_events_fn(root, table, errors, checked)
            declared, issues = validate_events_hed_files(table, table.with_suffix(".json"))
            errors.extend(issues)
        uses_hed = uses_hed or declared
    return uses_hed


def check_physio_and_eyetrack_files(
    root: Path,
    listed_subjects: set[str],
    errors: list[str],
    checked: list[str],
    *,
    check_events_fn: Callable[[Path, Path, list[str], list[str]], None] | None = None,
) -> tuple[int, int, bool]:
    """Validate all ``*_physio.json`` (generic and eye-tracking) and standalone ``beh`` events.

    Parameters
    ----------
    root : Path
        Base directory for resolving file paths.
    listed_subjects : set[str]
        Participant identifiers declared by the dataset.
    errors : list[str]
        Collection to which validation failures are appended.
    checked : list[str]
        Records the files already visited by validation.
    check_events_fn : Callable[[Path, Path, list[str], list[str]], None] | None
        Optional custom event validator in place of the default timing checks.
        HED annotations are inspected with either policy.

    Returns
    -------
    tuple[int, int, bool]
        ``(generic_physio_count, eyetrack_count, uses_hed)``.
    """
    physio_files = sorted(root.glob("sub-*/**/*_physio.json"))
    generic_count = 0
    eyetrack_count = 0
    for physio_json_path in physio_files:
        rel_json = physio_json_path.relative_to(root).as_posix()
        checked.append(rel_json)
        sub_dir = physio_json_path.relative_to(root).parts[0]
        if listed_subjects and sub_dir not in listed_subjects:
            errors.append(f"Subject directory {sub_dir!r} is absent from participants.tsv.")
        try:
            meta = json.loads(physio_json_path.read_text(encoding="utf-8"))
        except ValueError:
            errors.append(f"{rel_json} is not valid JSON.")
            continue
        if not isinstance(meta, dict):
            errors.append(f"{rel_json} must contain a JSON object.")
            continue
        _check_physio_metadata(meta, rel_json, errors)

        physio_type = meta.get("PhysioType", "generic")
        if physio_type == "eyetrack":
            eyetrack_count += 1
            _check_eyetrack_physio_sidecar(physio_json_path, rel_json, meta, errors, checked)
        elif physio_type == "generic":
            generic_count += 1
            tsv_gz = physio_json_path.with_name(physio_json_path.name[: -len(".json")] + ".tsv.gz")
            if not tsv_gz.is_file():
                errors.append(f"Missing matching physiological recording '{tsv_gz.name}'.")
                continue
            checked.append(tsv_gz.relative_to(root).as_posix())
            try:
                read_bids_physio(tsv_gz)
            except ValueError as exc:
                errors.append(f"Invalid physiological recording '{tsv_gz.name}': {exc}")
        else:
            errors.append(
                f"{rel_json} PhysioType must be 'generic' or 'eyetrack', got {physio_type!r}."
            )

    uses_hed = _check_behaviour_events(root, errors, checked, check_events_fn)
    return generic_count, eyetrack_count, uses_hed
