# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS event table ingestion
"""Read EEG and behavioural event tables once, with optional timing checks."""

from __future__ import annotations

import csv
import math
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path


def _check_timing(
    row: list[str],
    columns: Mapping[str, int],
    previous: float,
    name: str,
    index: int,
    errors: list[str],
) -> float:
    """Compare onsets using only accepted timing, even after a malformed row."""
    if "trial_type" not in columns or not row[columns["trial_type"]].strip():
        errors.append(f"{name} row {index} has an empty trial_type.")
    try:
        onset = float(row[columns["onset"]])
        duration = float(row[columns["duration"]])
    except ValueError:
        errors.append(f"{name} contains non-numeric onset or duration.")
        return previous
    if not math.isfinite(onset) or not math.isfinite(duration):
        errors.append(f"{name} contains non-finite onset or duration.")
        return previous
    if onset < previous or onset < 0 or duration < 0:
        errors.append(f"{name} contains non-monotonic or negative timing.")
        return previous
    return onset


def _event_rows(
    reader: Iterable[list[str]],
    width: int,
    columns: Mapping[str, int],
    name: str,
    errors: list[str],
    *,
    check_timing: bool,
) -> Iterator[tuple[int, list[str]]]:
    """Yield numbered records and pad missing trailing fields with empty cells."""
    if check_timing:
        for column in ("onset", "duration", "trial_type"):
            if column not in columns:
                errors.append(f"{name} missing required column '{column}'.")
    timed = check_timing and "onset" in columns and "duration" in columns
    previous = -1.0
    for index, row in enumerate((record for record in reader if record), start=2):
        if len(row) < width:
            row.extend([""] * (width - len(row)))
        if timed:
            previous = _check_timing(row, columns, previous, name, index, errors)
        yield index, row


def scan_event_table(
    path: Path,
    errors: list[str],
    inspect_rows: Callable[[Mapping[str, int], Iterable[tuple[int, list[str]]]], None],
    *,
    check_timing: bool,
) -> set[str]:
    """Visit each event once and optionally validate recording timing.

    Parameters
    ----------
    path : Path
        UTF-8 events TSV.
    errors : list[str]
        Receives read errors, missing columns and invalid event timing.
    inspect_rows : Callable[[Mapping[str, int], Iterable[tuple[int, list[str]]]], None]
        Consumes the numbered records using a single column index for the file.
        Rows with invalid timing are included.
    check_timing : bool
        Require the recording columns and check event times and trial labels.

    Returns
    -------
    set[str]
        Column names, even for a table with no events.
    """
    columns: dict[str, int] = {}
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, delimiter="\t")
            header = next(reader, [])
            columns = {column: index for index, column in enumerate(header)}
            rows = _event_rows(
                reader, len(header), columns, path.name, errors, check_timing=check_timing
            )
            inspect_rows(columns, rows)
    except csv.Error, OSError, UnicodeError:
        errors.append(f"{path.name} could not be read as a UTF-8 TSV.")
    return set(columns)
