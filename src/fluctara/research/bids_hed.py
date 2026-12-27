# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS Hierarchical Event Descriptors (HED)
"""Hierarchical Event Descriptors (HED v8.3.0) helpers and validation for BIDS events.

Provides deterministic fail-closed syntax validation for HED tag strings in
``*_events.tsv`` and ``*_events.json`` sidecars alongside canonical mappings for
Fluctara experimental event categories.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from fluctara.research.bids_event_table import scan_event_table

DEFAULT_HED_VERSION = "8.3.0"
"""Default HED schema version recorded in ``dataset_description.json``."""

FLUCTARA_TRIAL_TYPE_HED: Mapping[str, str] = MappingProxyType(
    {
        "session_start": "Experiment-structure, Label/session-start",
        "session_end": "Experiment-structure, Label/session-end",
        "stimulus_onset": "Sensory-event, Experimental-stimulus",
        "phase_lock": "Experiment-control, Time-sync",
        "lsl_marker": "Experiment-control, Label/lsl-marker",
        "breath_cue": "Sensory-event, Cue",
        "artefact_veto": "Data-feature, Data-artifact",
        "blink": "Action, Blink",
    }
)
"""Canonical HED v8.3.0 annotations (verified against ``HED8.3.0.xml``) for trial types."""


def resolve_trial_type_hed(
    trial_types: Iterable[str],
    explicit_trial_type_hed: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Resolve sidecar ``trial_type`` HED mappings without leaving canonical events unmapped.

    Parameters
    ----------
    trial_types : Iterable[str]
        ``trial_type`` values appearing in the companion ``*_events.tsv``.
    explicit_trial_type_hed : Mapping[str, str] | None
        Caller-provided ``trial_type`` to HED v8.3.0 mapping. When empty or
        ``None``, no categorical ``trial_type`` sidecar block is introduced so
        non-HED or row-only exports remain unchanged.

    Returns
    -------
    dict[str, str]
        Merged ``trial_type`` HED mapping with explicit entries preserved and
        any known canonical Fluctara ``trial_type`` values present in
        ``trial_types`` populated from :data:`FLUCTARA_TRIAL_TYPE_HED`.
    """
    if not explicit_trial_type_hed:
        return {}
    resolved = dict(explicit_trial_type_hed)
    for raw_tt in trial_types:
        tt = raw_tt.strip()
        if tt and tt != "n/a" and tt not in resolved and tt in FLUCTARA_TRIAL_TYPE_HED:
            resolved[tt] = FLUCTARA_TRIAL_TYPE_HED[tt]
    return resolved


def deduplicate_row_hed(
    trial_type: str,
    row_hed: str | None,
    trial_type_hed: Mapping[str, str],
) -> str | None:
    """Drop a row-level HED expression when it duplicates the ``trial_type`` sidecar mapping.

    Parameters
    ----------
    trial_type : str
        Row ``trial_type`` label.
    row_hed : str | None
        Optional row-level HED string.
    trial_type_hed : Mapping[str, str]
        Active sidecar ``trial_type`` HED mapping.

    Returns
    -------
    str | None
        ``None`` when ``row_hed`` repeats ``trial_type_hed[trial_type]`` exactly
        (preventing ``@hed/validator`` ``TAG_EXPRESSION_REPEATED``), otherwise
        ``row_hed``.
    """
    if row_hed is None:
        return None
    sidecar_tag = trial_type_hed.get(trial_type.strip())
    if sidecar_tag is not None and sidecar_tag.strip() == row_hed.strip():
        return None
    return row_hed


def _validate_hed_token(token: str, *, allow_placeholder: bool) -> None:
    """Validate one atomic HED tag token between commas and parentheses."""
    stripped = token.strip()
    if stripped.startswith("/") or stripped.endswith("/"):
        raise ValueError(f"HED tag {stripped!r} must not begin or end with '/'.")
    segments = stripped.split("/")
    if any(not segment.strip() for segment in segments):
        raise ValueError(f"HED tag {stripped!r} contains an empty path segment.")
    placeholder_count = stripped.count("#")
    if placeholder_count > 1:
        raise ValueError(f"HED tag {stripped!r} contains more than one '#' placeholder.")
    if placeholder_count == 1 and not allow_placeholder:
        raise ValueError(f"HED tag {stripped!r} must not contain an unexpanded '#' placeholder.")


def validate_hed_string(hed: str, *, allow_placeholder: bool = False) -> str:
    """Validate a HED v8.x tag string fail closed and return the trimmed text.

    Parameters
    ----------
    hed : str
        Candidate Hierarchical Event Descriptors tag string.
    allow_placeholder : bool
        When ``True``, permits a single ``#`` value placeholder inside a sidecar
        value-template tag. Must be ``False`` for resolved event rows and
        categorical level mappings.

    Returns
    -------
    str
        The stripped, syntactically valid HED string.

    Raises
    ------
    ValueError
        When ``hed`` is blank, contains control characters, has unbalanced or
        empty parentheses, has empty comma/slash segments, or misuses ``#``.
    """
    text = hed.strip()
    if not text:
        raise ValueError("HED annotation must be non-empty.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError("HED annotation must not contain control characters.")

    depth = 0
    token_chars: list[str] = []
    expect_item = True
    just_closed_group = False

    for ch in text:
        if ch == "(":
            if token_chars or just_closed_group:
                raise ValueError("HED opening parenthesis must follow the start, '(' or a comma.")
            depth += 1
            expect_item = True
        elif ch == ")":
            if depth == 0:
                raise ValueError("HED annotation has an unmatched closing parenthesis.")
            if token_chars:
                _validate_hed_token("".join(token_chars), allow_placeholder=allow_placeholder)
                token_chars.clear()
                expect_item = False
            elif expect_item:
                raise ValueError("HED annotation contains an empty group or trailing comma.")
            depth -= 1
            just_closed_group = True
        elif ch == ",":
            if token_chars:
                _validate_hed_token("".join(token_chars), allow_placeholder=allow_placeholder)
                token_chars.clear()
            elif not just_closed_group:
                raise ValueError("HED annotation contains an empty comma-separated item.")
            expect_item = True
            just_closed_group = False
        elif ch.isspace():
            if token_chars:
                token_chars.append(ch)
        else:
            if just_closed_group:
                raise ValueError("HED tag after ')' must be separated by a comma.")
            token_chars.append(ch)
            expect_item = False

    if depth != 0:
        raise ValueError("HED annotation has an unclosed opening parenthesis.")
    if token_chars:
        _validate_hed_token("".join(token_chars), allow_placeholder=allow_placeholder)
    elif expect_item:
        raise ValueError("HED annotation must not end with a trailing comma.")
    return text


def build_events_sidecar(
    *,
    trial_type_hed: Mapping[str, str] | None = None,
    has_hed_column: bool = False,
    extra_columns: Mapping[str, Mapping[str, Any]] | None = None,
    stimulus_presentation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a BIDS ``*_events.json`` sidecar with optional HED and stimulus metadata.

    Parameters
    ----------
    trial_type_hed : Mapping[str, str] | None
        Optional mapping from ``trial_type`` values to validated HED v8.3.0
        tag strings.
    has_hed_column : bool
        When ``True``, includes a top-level ``HED`` column description.
    extra_columns : Mapping[str, Mapping[str, Any]] | None
        Optional additional column metadata entries merged into the sidecar.
    stimulus_presentation : Mapping[str, Any] | None
        Optional BIDS ``StimulusPresentation`` metadata block (required by
        BIDS v1.11.1 when associated eye-tracking uses ``"gaze-on-screen"``).

    Returns
    -------
    dict[str, Any]
        JSON-serialisable ``*_events.json`` payload.

    Raises
    ------
    ValueError
        When any ``trial_type`` key is blank or any HED string is invalid.
    """
    sidecar: dict[str, Any] = {
        "value": {"Description": "Optional event parameter or stimulus tag."},
    }
    # Per HED-BIDS specification (SIDECAR_INVALID), the reserved column name "HED"
    # must never appear as a top-level key in *_events.json even when *_events.tsv
    # contains a row-level HED column.
    _ = has_hed_column
    if trial_type_hed:
        validated_map: dict[str, str] = {}
        for key, value in sorted(trial_type_hed.items()):
            clean_key = key.strip()
            if not clean_key:
                raise ValueError("trial_type_hed keys must be non-empty.")
            validated_map[clean_key] = validate_hed_string(value, allow_placeholder=False)
        sidecar["trial_type"] = {
            "Description": "Experimental event category.",
            "HED": validated_map,
        }
    if extra_columns:
        for col, meta in extra_columns.items():
            sidecar.setdefault(col, dict(meta))
    if stimulus_presentation is not None:
        sidecar["StimulusPresentation"] = dict(stimulus_presentation)
    return sidecar


def validate_events_hed_files(
    events_tsv_path: Path,
    events_json_path: Path | None,
) -> tuple[bool, list[str]]:
    """Validate HED annotations in an ``*_events.tsv`` and companion ``*_events.json``.

    Parameters
    ----------
    events_tsv_path : Path
        Path to ``*_events.tsv``.
    events_json_path : Path | None
        Path to companion ``*_events.json``, or ``None`` when absent.

    Returns
    -------
    tuple[bool, list[str]]
        ``(uses_hed, errors)``, where ``uses_hed`` is ``True`` whenever either
        file declares HED annotations and ``errors`` lists all syntax or schema
        violations found. Unreadable files produce diagnostics. This check
        does not impose the recording timing or trial label rules.
    """
    return _validate_events(events_tsv_path, events_json_path, check_timing=False)


def check_recording_events(
    root: Path, events_path: Path, errors: list[str], checked: list[str]
) -> bool:
    """Check timing and HED declarations for one EEG or behavioural recording.

    Parameters
    ----------
    root : Path
        Dataset root.
    events_path : Path
        Recording event table.
    errors : list[str]
        Receives timing, file and annotation errors.
    checked : list[str]
        Receives the relative path of the inspected event table.

    Returns
    -------
    bool
        Whether the table or its JSON sidecar declares HED.
    """
    if not events_path.is_file():
        errors.append(f"Missing matching events TSV for {events_path.name}.")
        return False
    checked.append(events_path.relative_to(root).as_posix())
    uses_hed, issues = _validate_events(
        events_path, events_path.with_suffix(".json"), check_timing=True
    )
    errors.extend(issues)
    return uses_hed


def _read_sidecar(path: Path | None, errors: list[str]) -> dict[str, Any]:
    """Read optional HED metadata, distinguishing an absent file from a broken one."""
    if path is None:
        return {}
    try:
        sidecar = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except OSError:
        errors.append(f"{path.name} could not be read as a JSON sidecar.")
        return {}
    except ValueError:
        errors.append(f"{path.name} is not valid JSON.")
        return {}
    if not isinstance(sidecar, dict):
        errors.append(f"{path.name} must contain a JSON object.")
        return {}
    for key in ("HED", "n/a"):
        if key in sidecar:
            errors.append(
                f"{path.name} must not use reserved key {key!r} "
                "at top level (HED-BIDS SIDECAR_INVALID)."
            )
    return sidecar


def _levels(spec: dict[str, Any], column: str, errors: list[str]) -> dict[str, str]:
    """Collect only valid level annotations, retaining all diagnostics."""
    levels: dict[str, str] = {}
    for level, value in spec.items():
        if not level.strip():
            errors.append(f"{column} has blank HED level key.")
        elif not isinstance(value, str):
            errors.append(f"{column} HED level {level!r} must be a string.")
        else:
            try:
                levels[level] = validate_hed_string(value, allow_placeholder=False)
            except ValueError as exc:
                errors.append(f"{column} HED level {level!r} invalid: {exc}")
    return levels


def _hed_columns(
    sidecar: dict[str, Any], name: str, errors: list[str]
) -> tuple[bool, dict[str, dict[str, str]]]:
    """Validate annotation templates once and prepare categorical lookups."""
    uses_hed = False
    maps: dict[str, dict[str, str]] = {}
    for column, meta in sidecar.items():
        if not isinstance(meta, dict) or "HED" not in meta:
            continue
        uses_hed = True
        spec = meta["HED"]
        label = f"{name} column '{column}'"
        if isinstance(spec, str):
            try:
                validate_hed_string(spec, allow_placeholder=True)
            except ValueError as exc:
                errors.append(f"{label} invalid HED: {exc}")
        elif isinstance(spec, dict) and spec:
            maps[column] = _levels(spec, label, errors)
        else:
            errors.append(f"{label} HED entry must be a string or a non-empty mapping.")
    return uses_hed, maps


def _validate_events(
    path: Path, sidecar: Path | None, *, check_timing: bool
) -> tuple[bool, list[str]]:
    """Stream event rows and preserve diagnostic order by file and sidecar column."""
    name = path.name
    json_name = sidecar.name if sidecar is not None else ""
    errors: list[str] = []
    row_errors: list[str] = []
    sidecar_errors: list[str] = []
    metadata = _read_sidecar(sidecar, sidecar_errors)
    uses_hed, maps = _hed_columns(metadata, json_name, sidecar_errors)
    column_errors: dict[str, list[str]] = {column: [] for column in maps}

    def inspect_rows(columns: Mapping[str, int], rows: Iterable[tuple[int, list[str]]]) -> None:
        """Resolve the column positions once and check every row, including timing failures."""
        hed = columns.get("HED")
        categorical = [
            (key, columns[key], levels) for key, levels in maps.items() if key in columns
        ]
        for index, row in rows:
            raw_hed = row[hed].strip() if hed is not None else ""
            annotated = raw_hed not in ("", "n/a")
            if annotated:
                try:
                    validate_hed_string(raw_hed, allow_placeholder=False)
                except ValueError as exc:
                    row_errors.append(f"{name} row {index} invalid HED: {exc}")
            for column, position, levels in categorical:
                cell = row[position].strip()
                if not cell or cell == "n/a":
                    continue
                mapped = levels.get(cell)
                if mapped is None:
                    column_errors[column].append(
                        f"{name} row {index} column '{column}' value {cell!r} missing from "
                        f"{json_name} HED sidecar (SIDECAR_KEY_MISSING)."
                    )
                elif annotated and raw_hed == mapped:
                    column_errors[column].append(
                        f"{name} row {index} repeats sidecar HED tag {raw_hed!r} "
                        f"for column '{column}' value {cell!r} (TAG_EXPRESSION_REPEATED)."
                    )

    fields = scan_event_table(path, errors, inspect_rows, check_timing=check_timing)
    errors.extend(row_errors)
    errors.extend(sidecar_errors)
    for issues in column_errors.values():
        errors.extend(issues)
    return uses_hed or "HED" in fields, errors
