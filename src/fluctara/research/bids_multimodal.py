# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS v1.11.1 Multimodal Physio Codec
"""BIDS v1.11.1 continuous physiological (``*_physio.tsv.gz``) records and codec.

Implements ``bids-standard/bids-specification`` tag ``v1.11.1`` (commit ``f7a04bc2``)
``src/schema/rules/entities.yaml`` (``run-<label>`` before ``recording-<label>``)
and ``src/schema/rules/files/raw/task.yaml``. Eye-tracking (``PhysioType: "eyetrack"``)
lives in :mod:`fluctara.research.bids_eyetrack` and is re-exported here.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from fluctara.research.bids_eyetrack import (
    EYETRACK_REQUIRED_INITIAL_COLUMNS,
    BidsEyetrackColumnSpec,
    BidsEyetrackRecording,
    BidsStimulusPresentation,
    RecordedEye,
    SampleCoordinateSystem,
    ScreenOriginCorner,
    read_bids_eyetrack,
    write_bids_eyetrack,
)
from fluctara.research.bids_model import LABEL_PATTERN
from fluctara.research.bids_multimodal_io import (
    BIDS_ENTITY_ORDER,
    MAX_DECOMPRESSED_TSV_BYTES,
    build_bids_entity_stem,
    read_bounded_gzip_text,
    resolve_modality_dir,
    validate_column_spec,
    write_deterministic_gzip,
)

__all__ = [
    "BIDS_ENTITY_ORDER",
    "EYETRACK_REQUIRED_INITIAL_COLUMNS",
    "MAX_DECOMPRESSED_TSV_BYTES",
    "BidsEyetrackColumnSpec",
    "BidsEyetrackRecording",
    "BidsPhysioChannelSpec",
    "BidsPhysioRecording",
    "BidsStimulusPresentation",
    "RecordedEye",
    "SampleCoordinateSystem",
    "ScreenOriginCorner",
    "build_bids_entity_stem",
    "read_bids_eyetrack",
    "read_bids_physio",
    "read_bounded_gzip_text",
    "write_bids_eyetrack",
    "write_bids_physio",
]


@dataclass(frozen=True)
class BidsPhysioChannelSpec:
    """Descriptor for one continuous physiological channel in ``*_physio.json``.

    Attributes
    ----------
    name : str
        Column identifier listed in ``Columns`` (for example ``cardiac``,
        ``respiratory``, ``eda``).
    units : str
        Physical measurement unit (for example ``mV``, ``uS``, ``bpm``).
    description : str
        Optional human-readable signal description.
    """

    name: str
    units: str
    description: str = ""

    def __post_init__(self) -> None:
        """Validate non-empty column name and measurement units."""
        validate_column_spec(self.name, self.units, kind="Physio")


@dataclass(frozen=True)
class BidsPhysioRecording:
    """One participant's continuous physiological recording (``*_physio.tsv.gz``).

    Attributes
    ----------
    participant_id : str
        Internal participant identifier (pseudonymised before write unless identified).
    task_name : str
        Alphanumeric BIDS task label.
    sampling_frequency_hz : float
        Nominal sampling rate in hertz.
    columns : tuple[BidsPhysioChannelSpec, ...]
        Ordered column descriptors matching ``samples`` columns.
    samples : tuple[tuple[float, ...], ...]
        Sample-major matrix ``[sample_index][column_index]`` of finite floats.
    start_time_s : float
        Offset in seconds relative to the primary task start (default ``0.0``).
    recording_label : str | None
        Optional alphanumeric BIDS ``recording-<label>`` entity.
    modality_dir : Literal["eeg", "beh"]
        Target BIDS modality subdirectory (``"eeg"`` or ``"beh"``).
    manufacturer : str
        Acquisition hardware manufacturer label.
    session_label : str | None
        Optional alphanumeric BIDS session label.
    acquisition_label : str | None
        Optional alphanumeric BIDS acquisition label.
    run_label : str | None
        Optional alphanumeric BIDS run label.
    extra_sidecar_metadata : dict[str, Any]
        Optional extra sidecar metadata keys (scanned for personal data).
    """

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    columns: tuple[BidsPhysioChannelSpec, ...]
    samples: tuple[tuple[float, ...], ...]
    start_time_s: float = 0.0
    recording_label: str | None = None
    modality_dir: Literal["eeg", "beh"] = "eeg"
    manufacturer: str = "Fluctara"
    session_label: str | None = None
    acquisition_label: str | None = None
    run_label: str | None = None
    extra_sidecar_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate BIDS labels, sampling rate, column uniqueness, and sample matrix."""
        if not self.participant_id.strip():
            raise ValueError("participant_id must be non-empty.")
        if not LABEL_PATTERN.match(self.task_name):
            raise ValueError("BIDS task_name must be strictly alphanumeric.")
        if self.session_label is not None and not LABEL_PATTERN.match(self.session_label):
            raise ValueError("BIDS session_label must be strictly alphanumeric.")
        if self.acquisition_label is not None and not LABEL_PATTERN.match(self.acquisition_label):
            raise ValueError("BIDS acquisition_label must be strictly alphanumeric.")
        if self.run_label is not None and not LABEL_PATTERN.match(self.run_label):
            raise ValueError("BIDS run_label must be strictly alphanumeric.")
        if self.recording_label is not None and not LABEL_PATTERN.match(self.recording_label):
            raise ValueError("BIDS recording_label must be strictly alphanumeric.")
        if self.modality_dir not in {"eeg", "beh"}:
            raise ValueError("modality_dir must be 'eeg' or 'beh'.")
        if not math.isfinite(self.sampling_frequency_hz) or self.sampling_frequency_hz <= 0:
            raise ValueError("sampling_frequency_hz must be positive and finite.")
        if not math.isfinite(self.start_time_s):
            raise ValueError("start_time_s must be finite.")
        if not self.columns:
            raise ValueError("At least one physiological column is required.")
        col_names = [col.name for col in self.columns]
        if len(set(col_names)) != len(col_names):
            raise ValueError("Physiological column names must be unique.")
        if not self.samples:
            raise ValueError("At least one physiological sample row is required.")
        width = len(self.columns)
        for row in self.samples:
            if len(row) != width:
                raise ValueError("Every physiological sample row must match the column count.")
            for val in row:
                if not math.isfinite(val):
                    raise ValueError("All physiological samples must be finite numbers.")


def write_bids_physio(
    staging_dir: Path,
    sub_id: str,
    recording: BidsPhysioRecording,
) -> list[str]:
    """Write ``*_physio.tsv.gz`` (headerless) and ``*_physio.json`` for one recording.

    Entity order obeys ``src/schema/rules/entities.yaml`` (``run-<label>`` precedes
    ``recording-<label>``).

    Parameters
    ----------
    staging_dir : Path
        Root directory of the staged BIDS dataset.
    sub_id : str
        BIDS subject label (``sub-<label>``).
    recording : BidsPhysioRecording
        Validated physiological recording.

    Returns
    -------
    list[str]
        Created file paths relative to ``staging_dir`` in POSIX form.
    """
    target_dir = resolve_modality_dir(
        staging_dir,
        sub_id,
        session_label=recording.session_label,
        modality_dir=recording.modality_dir,
    )
    stem = build_bids_entity_stem(
        sub_id,
        task_name=recording.task_name,
        session_label=recording.session_label,
        acquisition_label=recording.acquisition_label,
        run_label=recording.run_label,
        recording_label=recording.recording_label,
    )
    tsv_gz_path = target_dir / f"{stem}_physio.tsv.gz"
    tsv_lines = ["\t".join(f"{val:.6g}" for val in row) for row in recording.samples]
    write_deterministic_gzip(tsv_gz_path, "\n".join(tsv_lines) + "\n")

    sidecar: dict[str, Any] = {
        "PhysioType": "generic",
        "SamplingFrequency": recording.sampling_frequency_hz,
        "StartTime": recording.start_time_s,
        "Columns": [col.name for col in recording.columns],
        "Manufacturer": recording.manufacturer,
    }
    for col in recording.columns:
        entry: dict[str, str] = {"Units": col.units}
        if col.description.strip():
            entry["Description"] = col.description.strip()
        sidecar[col.name] = entry
    for extra_key, extra_val in recording.extra_sidecar_metadata.items():
        sidecar.setdefault(extra_key, extra_val)
    json_path = target_dir / f"{stem}_physio.json"
    json_path.write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")
    return [
        tsv_gz_path.relative_to(staging_dir).as_posix(),
        json_path.relative_to(staging_dir).as_posix(),
    ]


def read_bids_physio(
    tsv_gz_path: Path,
    *,
    max_bytes: int = MAX_DECOMPRESSED_TSV_BYTES,
) -> tuple[dict[str, Any], list[list[float]]]:
    """Read and validate a BIDS ``*_physio.tsv.gz`` and its matching ``*_physio.json``.

    Parameters
    ----------
    tsv_gz_path : Path
        Path to ``*_physio.tsv.gz``.
    max_bytes : int
        Maximum decompressed byte limit.

    Returns
    -------
    tuple[dict[str, Any], list[list[float]]]
        Parsed ``*_physio.json`` sidecar and numeric sample matrix.

    Raises
    ------
    ValueError
        When the sidecar is absent or invalid, decompression fails, or any row
        has the wrong column count or a non-finite value.
    """
    if not tsv_gz_path.name.endswith("_physio.tsv.gz"):
        raise ValueError(f"Expected a '*_physio.tsv.gz' file, got {tsv_gz_path.name!r}.")
    json_path = tsv_gz_path.with_name(tsv_gz_path.name[: -len(".tsv.gz")] + ".json")
    if not json_path.is_file():
        raise ValueError(f"Missing matching physiological sidecar {json_path.name!r}.")
    try:
        sidecar = json.loads(json_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"Physiological sidecar {json_path.name!r} is not valid JSON.") from exc
    columns = sidecar.get("Columns") if isinstance(sidecar, dict) else None
    if not isinstance(columns, list) or not columns or not all(isinstance(c, str) for c in columns):
        raise ValueError(f"{json_path.name} must define a non-empty string list 'Columns'.")

    text = read_bounded_gzip_text(tsv_gz_path, max_bytes=max_bytes)
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{tsv_gz_path.name} contains no physiological sample rows.")
    rows: list[list[float]] = []
    width = len(columns)
    for row_idx, line in enumerate(lines, start=1):
        parts = line.split("\t")
        if len(parts) != width:
            raise ValueError(
                f"{tsv_gz_path.name} row {row_idx} has {len(parts)} columns, expected {width}."
            )
        parsed_row: list[float] = []
        for raw_val in parts:
            try:
                num = float(raw_val)
            except ValueError as exc:
                raise ValueError(
                    f"{tsv_gz_path.name} row {row_idx} has non-numeric cell {raw_val!r}."
                ) from exc
            if not math.isfinite(num):
                raise ValueError(f"{tsv_gz_path.name} row {row_idx} has non-finite value.")
            parsed_row.append(num)
        rows.append(parsed_row)
    return sidecar, rows
