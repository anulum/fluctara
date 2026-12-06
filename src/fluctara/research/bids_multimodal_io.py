# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared BIDS Multimodal Entity & Gzip I/O Helpers
"""Shared BIDS v1.11.1 entity-ordering and deterministic bounded gzip I/O helpers.

Entity order follows ``bids-standard/bids-specification`` tag ``v1.11.1``
(commit ``f7a04bc2``), ``src/schema/rules/entities.yaml``:
``sub`` -> ``ses`` -> ``task`` -> ``tracksys`` -> ``acq`` -> ``run`` ->
``recording`` -> ``desc`` (``run`` always precedes ``recording``).
"""

from __future__ import annotations

import gzip
import zlib
from pathlib import Path

from fluctara.research.bids_model import LABEL_PATTERN, SUBJECT_PATTERN

MAX_DECOMPRESSED_TSV_BYTES = 67_108_864
"""Hard 64 MiB decompression ceiling applied when reading BIDS ``.tsv.gz`` streams."""

_GZIP_CHUNK_BYTES = 65_536

BIDS_ENTITY_ORDER: tuple[str, ...] = (
    "sub",
    "ses",
    "task",
    "tracksys",
    "acq",
    "run",
    "recording",
    "desc",
)
"""Canonical BIDS filename entity key order (``src/schema/rules/entities.yaml``, v1.11.1)."""


def validate_column_spec(name: str, units: str, *, kind: str) -> None:
    """Refuse blank or whitespace-delimited column names and blank units.

    Parameters
    ----------
    name : str
        Candidate column identifier.
    units : str
        Physical or screen measurement unit string.
    kind : str
        Human-readable modality label used in error messages.

    Raises
    ------
    ValueError
        When ``name`` is blank or contains tab/newline characters, or ``units`` is blank.
    """
    if not name.strip() or any(ch in name for ch in ("\t", "\r", "\n")):
        raise ValueError(f"{kind} column name must be non-empty and single-line without tabs.")
    if not units.strip():
        raise ValueError(f"{kind} column units must be non-empty.")


def build_bids_entity_stem(
    sub_id: str,
    *,
    task_name: str,
    session_label: str | None = None,
    acquisition_label: str | None = None,
    run_label: str | None = None,
    recording_label: str | None = None,
) -> str:
    """Build a BIDS filename stem in strict ``src/schema/rules/entities.yaml`` order.

    ``run-<label>`` always precedes ``recording-<label>`` per BIDS v1.11.1.

    Parameters
    ----------
    sub_id : str
        BIDS subject identifier (``sub-<label>``).
    task_name : str
        Alphanumeric BIDS ``task`` label.
    session_label : str | None
        Optional alphanumeric BIDS ``ses`` label.
    acquisition_label : str | None
        Optional alphanumeric BIDS ``acq`` label.
    run_label : str | None
        Optional alphanumeric BIDS ``run`` label.
    recording_label : str | None
        Optional alphanumeric BIDS ``recording`` label.

    Returns
    -------
    str
        Canonical underscore-joined BIDS entity stem.

    Raises
    ------
    ValueError
        When ``sub_id`` or any provided entity label fails BIDS alphanumeric rules.
    """
    if not SUBJECT_PATTERN.match(sub_id):
        raise ValueError(f"Invalid BIDS subject identifier {sub_id!r}.")
    if not LABEL_PATTERN.match(task_name):
        raise ValueError("BIDS task_name must be strictly alphanumeric.")
    parts = [sub_id]
    if session_label is not None:
        if not LABEL_PATTERN.match(session_label):
            raise ValueError("BIDS session_label must be strictly alphanumeric.")
        parts.append(f"ses-{session_label}")
    parts.append(f"task-{task_name}")
    if acquisition_label is not None:
        if not LABEL_PATTERN.match(acquisition_label):
            raise ValueError("BIDS acquisition_label must be strictly alphanumeric.")
        parts.append(f"acq-{acquisition_label}")
    if run_label is not None:
        if not LABEL_PATTERN.match(run_label):
            raise ValueError("BIDS run_label must be strictly alphanumeric.")
        parts.append(f"run-{run_label}")
    if recording_label is not None:
        if not LABEL_PATTERN.match(recording_label):
            raise ValueError("BIDS recording_label must be strictly alphanumeric.")
        parts.append(f"recording-{recording_label}")
    return "_".join(parts)


def resolve_modality_dir(
    staging_dir: Path,
    sub_id: str,
    *,
    session_label: str | None,
    modality_dir: str,
) -> Path:
    """Resolve and create the BIDS modality directory under ``staging_dir``."""
    target_dir = staging_dir / sub_id
    if session_label is not None:
        target_dir = target_dir / f"ses-{session_label}"
    target_dir = target_dir / modality_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


def write_deterministic_gzip(path: Path, text: str) -> None:
    """Write UTF-8 text into a deterministic ``mtime=0`` gzip file."""
    with (
        path.open("wb") as raw_handle,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw_handle, mtime=0) as gz_handle,
    ):
        gz_handle.write(text.encode("utf-8"))


def read_bounded_gzip_text(path: Path, *, max_bytes: int = MAX_DECOMPRESSED_TSV_BYTES) -> str:
    """Decompress a ``.tsv.gz`` file as UTF-8 while enforcing an upper byte bound.

    Parameters
    ----------
    path : Path
        Path to the gzipped file.
    max_bytes : int
        Maximum permitted decompressed byte count.

    Returns
    -------
    str
        Decoded UTF-8 text.

    Raises
    ------
    ValueError
        When the stream is not valid gzip, exceeds ``max_bytes``, or is not valid UTF-8.
    """
    chunks: list[bytes] = []
    total = 0
    try:
        with gzip.open(path, "rb") as handle:
            while True:
                piece = handle.read(_GZIP_CHUNK_BYTES)
                if not piece:
                    break
                total += len(piece)
                if total > max_bytes:
                    raise ValueError(
                        f"Gzipped file {path.name} exceeds maximum decompressed size "
                        f"of {max_bytes} bytes."
                    )
                chunks.append(piece)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError(f"Gzipped file {path.name} is corrupt or unreadable: {exc}") from exc
    try:
        return b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Gzipped file {path.name} is not valid UTF-8: {exc}") from exc
