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

import csv
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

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
        violations found.
    """
    uses_hed = False
    errors: list[str] = []

    with events_tsv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        fields = set(reader.fieldnames or ())
        tsv_rows = list(reader)
        if "HED" in fields:
            uses_hed = True
            for row_idx, row in enumerate(tsv_rows, start=2):
                raw_hed = (row.get("HED") or "").strip()
                if not raw_hed or raw_hed == "n/a":
                    continue
                try:
                    validate_hed_string(raw_hed, allow_placeholder=False)
                except ValueError as exc:
                    errors.append(f"{events_tsv_path.name} row {row_idx} invalid HED: {exc}")

    if events_json_path is not None and events_json_path.is_file():
        try:
            sidecar = json.loads(events_json_path.read_text(encoding="utf-8"))
        except ValueError:
            errors.append(f"{events_json_path.name} is not valid JSON.")
            return uses_hed, errors
        if not isinstance(sidecar, dict):
            errors.append(f"{events_json_path.name} must contain a JSON object.")
            return uses_hed, errors
        for reserved_key in ("HED", "n/a"):
            if reserved_key in sidecar:
                errors.append(
                    f"{events_json_path.name} must not use reserved key {reserved_key!r} "
                    "at top level (HED-BIDS SIDECAR_INVALID)."
                )
        categorical_maps: dict[str, dict[str, str]] = {}
        for col_name, col_meta in sidecar.items():
            if not isinstance(col_meta, dict) or "HED" not in col_meta:
                continue
            uses_hed = True
            hed_spec = col_meta["HED"]
            if isinstance(hed_spec, str):
                try:
                    validate_hed_string(hed_spec, allow_placeholder=True)
                except ValueError as exc:
                    errors.append(f"{events_json_path.name} column '{col_name}' invalid HED: {exc}")
            elif isinstance(hed_spec, dict) and hed_spec:
                valid_levels: dict[str, str] = {}
                for level, tag_value in hed_spec.items():
                    if not level.strip():
                        errors.append(
                            f"{events_json_path.name} column '{col_name}' has blank HED level key."
                        )
                        continue
                    if not isinstance(tag_value, str):
                        errors.append(
                            f"{events_json_path.name} column '{col_name}' HED level "
                            f"{level!r} must be a string."
                        )
                        continue
                    try:
                        valid_levels[level] = validate_hed_string(
                            tag_value, allow_placeholder=False
                        )
                    except ValueError as exc:
                        errors.append(
                            f"{events_json_path.name} column '{col_name}' HED level "
                            f"{level!r} invalid: {exc}"
                        )
                if col_name in fields:
                    categorical_maps[col_name] = valid_levels
            else:
                errors.append(
                    f"{events_json_path.name} column '{col_name}' HED entry must be a string "
                    "or a non-empty mapping."
                )

        for col_name, level_map in categorical_maps.items():
            for row_idx, row in enumerate(tsv_rows, start=2):
                cell = (row.get(col_name) or "").strip()
                if not cell or cell == "n/a":
                    continue
                mapped_tag = level_map.get(cell)
                if mapped_tag is None:
                    errors.append(
                        f"{events_tsv_path.name} row {row_idx} column '{col_name}' value "
                        f"{cell!r} missing from {events_json_path.name} HED sidecar "
                        "(SIDECAR_KEY_MISSING)."
                    )
                    continue
                if "HED" in fields:
                    raw_hed = (row.get("HED") or "").strip()
                    if raw_hed and raw_hed != "n/a" and raw_hed == mapped_tag:
                        errors.append(
                            f"{events_tsv_path.name} row {row_idx} repeats sidecar HED tag "
                            f"{raw_hed!r} for column '{col_name}' value {cell!r} "
                            "(TAG_EXPRESSION_REPEATED)."
                        )

    return uses_hed, errors
