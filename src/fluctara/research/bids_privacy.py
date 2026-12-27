# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS dataset privacy checks
"""Check EEG export contents for personal data before a dataset can be published."""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Iterator, Sequence
from pathlib import Path

from fluctara.research.bids_multimodal_io import read_bounded_gzip_text

_EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}(?:[\s-]\d{2,4}){2,4}|(?:\(?\d{3}\)?[\s-])\d{3}[\s-]\d{4})(?!\d)"
)
_SCAN_TEXT_SUFFIXES = {".json", ".tsv", ".jsonl", ".vhdr", ".vmrk", ".md"}

_PARQUET_BATCH_ROWS = 2048
type _Identifier = tuple[str, re.Pattern[str]]


class _UnreadableFile(ValueError):
    """A dataset file could not be inspected completely."""


def _field_text(value: object) -> Iterator[str]:
    """Preserve literal strings in nested Parquet lists, maps and structs."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _field_text(child)
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _field_text(item)
    else:
        yield json.dumps(value)


def _parquet_blocks(path: Path, relative: str) -> Iterator[str]:
    """Read a bounded number of telemetry rows at a time, including their field names."""
    try:
        parquet = importlib.import_module("pyarrow.parquet")
        types = importlib.import_module("pyarrow.types")
    except ImportError as exc:
        raise _UnreadableFile(
            f"Parquet file {relative} could not be scanned without pyarrow."
        ) from exc
    try:
        with parquet.ParquetFile(path) as source:
            for batch in source.iter_batches(batch_size=_PARQUET_BATCH_ROWS, use_threads=False):
                # Check columns separately. Repeating every field name on every row
                # costs memory and would hide earlier columns with duplicate names.
                for name, column in zip(batch.column_names, batch.columns, strict=True):
                    yield name
                    if types.is_string(column.type) or types.is_large_string(column.type):
                        # Keep literal identifiers, including quotes and backslashes.
                        for text in column.unique().to_pylist():
                            if text is not None:
                                yield text
                    elif types.is_integer(column.type) or types.is_floating(column.type):
                        yield json.dumps(column.unique().to_pylist(), separators=(",", ":"))
                    else:
                        yield from _field_text(column.to_pylist())
    except (OSError, ValueError, TypeError, OverflowError, NotImplementedError) as exc:
        raise _UnreadableFile(f"Parquet file {relative} could not be scanned.") from exc


def _contents(path: Path, relative: str) -> Iterator[str]:
    """Read each supported format and identify failures without including source data."""
    if path.suffix in _SCAN_TEXT_SUFFIXES or path.name == "README":
        try:
            yield path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise _UnreadableFile(f"Text file {relative} could not be scanned.") from exc
    elif path.name.endswith(".tsv.gz"):
        try:
            yield read_bounded_gzip_text(path)
        except ValueError as exc:
            raise _UnreadableFile(
                f"Gzipped TSV file {relative} could not be scanned: {exc}"
            ) from exc
    elif path.suffix == ".parquet":
        yield from _parquet_blocks(path, relative)


def _file_findings(path: Path, relative: str, identifiers: Sequence[_Identifier]) -> list[str]:
    """Report each pattern once in a stable order, even when it spans multiple batches."""
    email = phone = forbidden = False
    incomplete = ""
    try:
        for text in _contents(path, relative):
            email = email or ("@" in text and _EMAIL_RE.search(text) is not None)
            phone = phone or _PHONE_RE.search(text) is not None
            forbidden = forbidden or any(
                raw in text and pattern.search(text) for raw, pattern in identifiers
            )
    except _UnreadableFile as exc:
        incomplete = str(exc)

    findings = []
    if email:
        findings.append(f"Email pattern detected in {relative}.")
    if phone:
        findings.append(f"Phone pattern detected in {relative}.")
    if forbidden:
        findings.append(f"Forbidden raw participant identifier leaked into {relative}.")
    if incomplete:
        findings.append(incomplete)
    return findings


def scan_for_personal_data(root: Path, forbidden_raw_ids: Sequence[str]) -> list[str]:
    """Check text, compressed TSV and Parquet contents for personal data.

    Parameters
    ----------
    root : Path
        Dataset directory.
    forbidden_raw_ids : Sequence[str]
        Raw participant identifiers that must never appear as whole tokens.

    Returns
    -------
    list[str]
        Findings for each file in path order, including incomplete scans.
    """
    identifiers = [
        (raw, re.compile(rf"(?<![A-Za-z0-9]){re.escape(raw)}(?![A-Za-z0-9])"))
        for raw in forbidden_raw_ids
        if raw.strip()
    ]
    findings = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            findings.extend(_file_findings(path, path.relative_to(root).as_posix(), identifiers))
    return findings
