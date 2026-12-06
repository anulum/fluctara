# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS v1.11.1 Eye-Tracking Codec (PhysioType: "eyetrack")
"""BIDS v1.11.1 eye-tracking records, deterministic gzip writer, and reader.

Implements the merged BIDS eye-tracking specification (``bids-standard/bids-specification``
tag ``v1.11.1``, commit ``f7a04bc2``):

* Eye-tracking continuous streams MUST use ``*_physio.tsv.gz`` and ``*_physio.json``
  pairs inside the associated datatype directory (``beh`` or ``eeg``), with
  ``PhysioType: "eyetrack"`` and a ``recording-<label>`` entity
  (``src/modality-specific-files/physiological-recordings.md``).
* Entity ordering places ``run-<label>`` before ``recording-<label>``
  (``src/schema/rules/entities.yaml``).
* Required initial columns are ``timestamp``, ``x_coordinate``, and ``y_coordinate``,
  with optional ``pupil_size`` (``src/schema/rules/tabular_data/physio.yaml``).
* ``RecordedEye`` uses lowercase ``"left"``, ``"right"``, or ``"cyclopean"``
  (``src/schema/objects/metadata.yaml``).
* ``SampleCoordinateSystem == "gaze-on-screen"`` requires an associated task-level
  ``*_events.json`` (without ``recording-``) carrying ``StimulusPresentation``
  (``ScreenDistance``, ``ScreenOrigin``, ``ScreenResolution``, ``ScreenSize``;
  ``src/schema/rules/checks/eyetrack.yaml``).

Raw ocular video is never persisted; blink-occluded gaze or pupil samples are
encoded as ``None`` in memory and written as BIDS ``"n/a"``.
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from fluctara.research.bids_hed import (
    build_events_sidecar,
    deduplicate_row_hed,
    resolve_trial_type_hed,
    validate_hed_string,
)
from fluctara.research.bids_model import LABEL_PATTERN, BidsEventRecord
from fluctara.research.bids_multimodal_io import (
    MAX_DECOMPRESSED_TSV_BYTES,
    build_bids_entity_stem,
    read_bounded_gzip_text,
    resolve_modality_dir,
    validate_column_spec,
    write_deterministic_gzip,
)

EYETRACK_REQUIRED_INITIAL_COLUMNS: tuple[str, str, str] = (
    "timestamp",
    "x_coordinate",
    "y_coordinate",
)
"""Required initial column names for ``PhysioType == "eyetrack"`` (``physio.yaml``)."""

ScreenOriginCorner = Literal["top", "bottom", "left", "right", "center"]
_VALID_SCREEN_ORIGINS: frozenset[str] = frozenset({"top", "bottom", "left", "right", "center"})


class RecordedEye(StrEnum):
    """Eye tracked in a BIDS v1.11.1 eye-tracking ``*_physio.json`` sidecar."""

    LEFT = "left"
    RIGHT = "right"
    CYCLOPEAN = "cyclopean"


class SampleCoordinateSystem(StrEnum):
    """Coordinate system of gaze position samples in BIDS v1.11.1."""

    GAZE_ON_SCREEN = "gaze-on-screen"
    EYE_IN_HEAD = "eye-in-head"
    GAZE_IN_WORLD = "gaze-in-world"
    CUSTOM = "custom"


@dataclass(frozen=True)
class BidsStimulusPresentation:
    """Screen geometry written under ``StimulusPresentation`` in ``*_events.json``.

    Required by ``src/schema/rules/checks/eyetrack.yaml`` whenever an associated
    eye-tracking recording sets ``SampleCoordinateSystem`` to ``"gaze-on-screen"``.
    """

    screen_distance_m: float | tuple[float, float, float] = 0.60
    screen_origin: tuple[ScreenOriginCorner, ScreenOriginCorner] = ("top", "left")
    screen_resolution_px: tuple[int, int] = (1920, 1080)
    screen_size_m: tuple[float, float] = (0.527, 0.296)

    def __post_init__(self) -> None:
        """Validate positive finite screen dimensions, resolution, and origin tokens."""
        dist = self.screen_distance_m
        if isinstance(dist, tuple):
            if len(dist) != 3 or not all(
                not isinstance(v, bool) and math.isfinite(v) for v in dist
            ):
                raise ValueError("screen_distance_m vector must contain 3 finite numbers.")
        elif isinstance(dist, bool) or not math.isfinite(dist) or dist <= 0:
            raise ValueError("screen_distance_m must be a positive finite number.")
        if len(self.screen_origin) != 2 or any(
            item not in _VALID_SCREEN_ORIGINS for item in self.screen_origin
        ):
            raise ValueError(
                "screen_origin must be two tokens from "
                "{'top', 'bottom', 'left', 'right', 'center'}."
            )
        if len(self.screen_resolution_px) != 2 or any(
            isinstance(v, bool) or not isinstance(v, int) or v <= 0
            for v in self.screen_resolution_px
        ):
            raise ValueError("screen_resolution_px must contain two positive integers.")
        if len(self.screen_size_m) != 2 or any(
            isinstance(v, bool) or not math.isfinite(v) or v <= 0 for v in self.screen_size_m
        ):
            raise ValueError("screen_size_m must contain two positive finite numbers in metres.")

    def to_bids_dict(self) -> dict[str, Any]:
        """Serialise to the BIDS v1.11.1 ``StimulusPresentation`` JSON object."""
        distance_value: float | list[float] = (
            list(self.screen_distance_m)
            if isinstance(self.screen_distance_m, tuple)
            else self.screen_distance_m
        )
        return {
            "ScreenDistance": distance_value,
            "ScreenOrigin": list(self.screen_origin),
            "ScreenResolution": list(self.screen_resolution_px),
            "ScreenSize": list(self.screen_size_m),
        }


@dataclass(frozen=True)
class BidsEyetrackColumnSpec:
    """Descriptor for one continuous eye-tracking column in ``*_physio.json``.

    Attributes
    ----------
    name : str
        Column identifier listed in ``Columns`` (initial three must be
        ``timestamp``, ``x_coordinate``, ``y_coordinate``; optional ``pupil_size``).
    units : str
        Physical or screen measurement unit (for example ``s``, ``deg``, ``px``, ``mm``).
    description : str
        Human-readable column description (for ``pupil_size``, must identify
        ``"diameter"`` or ``"area"`` when supplied).
    """

    name: str
    units: str
    description: str = ""

    def __post_init__(self) -> None:
        """Validate non-empty column name and measurement units."""
        validate_column_spec(self.name, self.units, kind="Eye-tracking")


@dataclass(frozen=True)
class BidsEyetrackRecording:
    """One participant's numeric BIDS v1.11.1 eye-tracking recording (``*_physio.tsv.gz``).

    Raw ocular video is never persisted; only numeric timestamps, gaze
    coordinates, pupillometry, and blink-occluded ``None`` (exported as ``"n/a"``)
    cells are carried.
    """

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    columns: tuple[BidsEyetrackColumnSpec, ...]
    samples: tuple[tuple[float | None, ...], ...]
    start_time_s: float = 0.0
    recording_label: str = "eye1"
    modality_dir: Literal["beh", "eeg"] = "beh"
    recorded_eye: RecordedEye = RecordedEye.CYCLOPEAN
    sample_coordinate_system: SampleCoordinateSystem = SampleCoordinateSystem.EYE_IN_HEAD
    stimulus_presentation: BidsStimulusPresentation | None = None
    eye_tracking_method: str = "P-CR"
    manufacturer: str = "Fluctara"
    session_label: str | None = None
    acquisition_label: str | None = None
    run_label: str | None = None
    events: tuple[BidsEventRecord, ...] = ()
    trial_type_hed: dict[str, str] = field(default_factory=dict)
    extra_sidecar_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate BIDS v1.11.1 eye-tracking entities, columns, stimulus geometry, and samples."""
        if not self.participant_id.strip():
            raise ValueError("participant_id must be non-empty.")
        if not LABEL_PATTERN.match(self.task_name):
            raise ValueError("BIDS task_name must be strictly alphanumeric.")
        if not LABEL_PATTERN.match(self.recording_label):
            raise ValueError("BIDS recording_label must be non-empty and strictly alphanumeric.")
        if self.modality_dir not in {"beh", "eeg"}:
            raise ValueError("modality_dir must be 'beh' or 'eeg'.")
        if self.session_label is not None and not LABEL_PATTERN.match(self.session_label):
            raise ValueError("BIDS session_label must be strictly alphanumeric.")
        if self.acquisition_label is not None and not LABEL_PATTERN.match(self.acquisition_label):
            raise ValueError("BIDS acquisition_label must be strictly alphanumeric.")
        if self.run_label is not None and not LABEL_PATTERN.match(self.run_label):
            raise ValueError("BIDS run_label must be strictly alphanumeric.")
        if not math.isfinite(self.sampling_frequency_hz) or self.sampling_frequency_hz <= 0:
            raise ValueError("sampling_frequency_hz must be positive and finite.")
        if not math.isfinite(self.start_time_s):
            raise ValueError("start_time_s must be finite.")
        if not self.eye_tracking_method.strip():
            raise ValueError("eye_tracking_method must be non-empty.")
        if (
            self.sample_coordinate_system is SampleCoordinateSystem.GAZE_ON_SCREEN
            and self.stimulus_presentation is None
        ):
            raise ValueError(
                "SampleCoordinateSystem 'gaze-on-screen' requires stimulus_presentation "
                "(ScreenDistance, ScreenOrigin, ScreenResolution, ScreenSize)."
            )
        col_names = tuple(col.name for col in self.columns)
        if len(set(col_names)) != len(col_names):
            raise ValueError("Eye-tracking column names must be unique.")
        if col_names[:3] != EYETRACK_REQUIRED_INITIAL_COLUMNS:
            raise ValueError(
                "Eye-tracking initial columns must be "
                "('timestamp', 'x_coordinate', 'y_coordinate')."
            )
        for col in self.columns:
            if col.name == "pupil_size" and col.description.strip():
                desc_lower = col.description.lower()
                if "diameter" not in desc_lower and "area" not in desc_lower:
                    raise ValueError(
                        "pupil_size column description must state whether it measures "
                        "'area' or 'diameter'."
                    )
        if not self.samples:
            raise ValueError("At least one eye-tracking sample row is required.")
        width = len(self.columns)
        for row in self.samples:
            if len(row) != width:
                raise ValueError("Every eye-tracking sample row must match the column count.")
            if row[0] is None or not math.isfinite(row[0]):
                raise ValueError(
                    "Eye-tracking timestamp column (column 0) must be a finite number."
                )
            for val in row[1:]:
                if val is not None and not math.isfinite(val):
                    raise ValueError("Eye-tracking samples must be finite numbers or None.")
        for key, hed_value in self.trial_type_hed.items():
            if not key.strip():
                raise ValueError("trial_type_hed keys must be non-empty.")
            validate_hed_string(hed_value, allow_placeholder=False)


def _merge_task_events(
    target_dir: Path,
    task_stem: str,
    recording: BidsEyetrackRecording,
) -> list[Path]:
    """Write or merge task-level ``<task_stem>_events.tsv`` and ``<task_stem>_events.json``.

    Per ``src/schema/rules/files/raw/events.yaml``, ``_events`` files in ``beh`` and
    ``eeg`` do not carry a ``recording-`` entity. Merging lets co-recorded EEG and
    one or more eye-tracking ``recording-<label>`` streams share the task's events
    and ``StimulusPresentation`` metadata cleanly.
    """
    events_tsv = target_dir / f"{task_stem}_events.tsv"
    events_json = target_dir / f"{task_stem}_events.json"

    existing_rows: list[tuple[float, float, str, str, str | None]] = []
    existing_has_hed = False
    if events_tsv.is_file():
        with events_tsv.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            existing_has_hed = "HED" in (reader.fieldnames or ())
            for row in reader:
                raw_hed = (row.get("HED") or "").strip() if existing_has_hed else ""
                existing_rows.append(
                    (
                        float(row["onset"]),
                        float(row["duration"]),
                        row.get("trial_type") or "n/a",
                        row.get("value") or "n/a",
                        None if (not raw_hed or raw_hed == "n/a") else raw_hed,
                    )
                )

    existing_sidecar: dict[str, Any] = {}
    if events_json.is_file():
        loaded = json.loads(events_json.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing_sidecar = loaded

    merged_trial_type_hed: dict[str, str] = {}
    existing_tt = existing_sidecar.get("trial_type")
    if isinstance(existing_tt, dict) and isinstance(existing_tt.get("HED"), dict):
        for k, v in existing_tt["HED"].items():
            if isinstance(k, str) and isinstance(v, str):
                merged_trial_type_hed[k] = v
    merged_trial_type_hed.update(recording.trial_type_hed)

    combined_rows = list(existing_rows)
    for ev in recording.events:
        combined_rows.append((ev.onset_s, ev.duration_s, ev.trial_type, ev.value, ev.hed))
    combined_rows.sort(key=lambda item: item[0])

    resolved_trial_type_hed = resolve_trial_type_hed(
        (item[2] for item in combined_rows), merged_trial_type_hed
    )
    deduped_rows = [
        (
            onset_s,
            duration_s,
            trial_type,
            value,
            deduplicate_row_hed(trial_type, hed, resolved_trial_type_hed),
        )
        for onset_s, duration_s, trial_type, value, hed in combined_rows
    ]

    has_hed_col = any(item[4] is not None for item in deduped_rows)
    header = (
        ("onset", "duration", "trial_type", "value", "HED")
        if has_hed_col
        else ("onset", "duration", "trial_type", "value")
    )
    with events_tsv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        for onset_s, duration_s, trial_type, value, hed in deduped_rows:
            row_cells = [f"{onset_s:.6f}", f"{duration_s:.6f}", trial_type, value]
            if has_hed_col:
                row_cells.append(hed if hed is not None else "n/a")
            writer.writerow(row_cells)

    stim_pres: dict[str, Any] | None = (
        recording.stimulus_presentation.to_bids_dict()
        if recording.stimulus_presentation is not None
        else existing_sidecar.get("StimulusPresentation")
    )
    sidecar = build_events_sidecar(
        trial_type_hed=resolved_trial_type_hed or None,
        has_hed_column=has_hed_col,
        stimulus_presentation=stim_pres,
    )
    for key, val in existing_sidecar.items():
        if key not in sidecar:
            sidecar[key] = val
    events_json.write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")
    return [events_tsv, events_json]


def write_bids_eyetrack(
    staging_dir: Path,
    sub_id: str,
    recording: BidsEyetrackRecording,
) -> list[str]:
    """Write BIDS v1.11.1 eye-tracking ``*_physio.tsv.gz``, ``*_physio.json``, and task events.

    Parameters
    ----------
    staging_dir : Path
        Root directory of the staged BIDS dataset.
    sub_id : str
        BIDS subject label (``sub-<label>``).
    recording : BidsEyetrackRecording
        Validated eye-tracking recording.

    Returns
    -------
    list[str]
        Created or updated file paths relative to ``staging_dir`` in POSIX form.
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
    tsv_lines = [
        "\t".join("n/a" if val is None else f"{val:.6g}" for val in row)
        for row in recording.samples
    ]
    write_deterministic_gzip(tsv_gz_path, "\n".join(tsv_lines) + "\n")

    sidecar: dict[str, Any] = {
        "PhysioType": "eyetrack",
        "SamplingFrequency": recording.sampling_frequency_hz,
        "StartTime": recording.start_time_s,
        "Columns": [col.name for col in recording.columns],
        "RecordedEye": recording.recorded_eye.value,
        "SampleCoordinateSystem": recording.sample_coordinate_system.value,
        "EyeTrackingMethod": recording.eye_tracking_method,
        "Manufacturer": recording.manufacturer,
    }
    for col in recording.columns:
        entry: dict[str, str] = {"Units": col.units}
        if col.description.strip():
            entry["Description"] = col.description.strip()
        elif col.name == "pupil_size":
            entry["Description"] = "Pupil diameter"
        sidecar[col.name] = entry
    for extra_key, extra_val in recording.extra_sidecar_metadata.items():
        sidecar.setdefault(extra_key, extra_val)
    json_path = target_dir / f"{stem}_physio.json"
    json_path.write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")
    created = [
        tsv_gz_path.relative_to(staging_dir).as_posix(),
        json_path.relative_to(staging_dir).as_posix(),
    ]

    if recording.events or recording.trial_type_hed or recording.stimulus_presentation is not None:
        task_stem = build_bids_entity_stem(
            sub_id,
            task_name=recording.task_name,
            session_label=recording.session_label,
            acquisition_label=recording.acquisition_label,
            run_label=recording.run_label,
            recording_label=None,
        )
        event_paths = _merge_task_events(target_dir, task_stem, recording)
        created.extend(path.relative_to(staging_dir).as_posix() for path in event_paths)

    return created


def read_bids_eyetrack(
    tsv_gz_path: Path,
    *,
    max_bytes: int = MAX_DECOMPRESSED_TSV_BYTES,
) -> tuple[dict[str, Any], list[list[float | None]]]:
    """Read and validate a BIDS v1.11.1 eye-tracking ``*_physio.tsv.gz`` and ``*_physio.json``.

    Parameters
    ----------
    tsv_gz_path : Path
        Path to ``*_recording-<label>_physio.tsv.gz``.
    max_bytes : int
        Maximum decompressed byte limit.

    Returns
    -------
    tuple[dict[str, Any], list[list[float | None]]]
        Parsed ``*_physio.json`` sidecar and sample rows with ``None`` for ``"n/a"``.

    Raises
    ------
    ValueError
        When the filename lacks ``_physio.tsv.gz`` or ``recording-``, the sidecar
        lacks ``PhysioType == "eyetrack"`` or required initial columns, decompression
        fails, or any row violates the numeric/``"n/a"`` contract.
    """
    if not tsv_gz_path.name.endswith("_physio.tsv.gz"):
        raise ValueError(f"Expected a '*_physio.tsv.gz' file, got {tsv_gz_path.name!r}.")
    if "_recording-" not in tsv_gz_path.name:
        raise ValueError(
            f"Eye-tracking recording {tsv_gz_path.name!r} must include a "
            "'recording-<label>' entity."
        )
    json_path = tsv_gz_path.with_name(tsv_gz_path.name[: -len(".tsv.gz")] + ".json")
    if not json_path.is_file():
        raise ValueError(f"Missing matching eye-tracking sidecar {json_path.name!r}.")
    try:
        sidecar = json.loads(json_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"Eye-tracking sidecar {json_path.name!r} is not valid JSON.") from exc
    if not isinstance(sidecar, dict) or sidecar.get("PhysioType") != "eyetrack":
        raise ValueError(f"{json_path.name} must declare PhysioType 'eyetrack'.")
    columns = sidecar.get("Columns")
    if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
        raise ValueError(f"{json_path.name} must define a string list 'Columns'.")
    if tuple(columns[:3]) != EYETRACK_REQUIRED_INITIAL_COLUMNS:
        raise ValueError(
            f"{json_path.name} Columns must begin with "
            "['timestamp', 'x_coordinate', 'y_coordinate']."
        )

    text = read_bounded_gzip_text(tsv_gz_path, max_bytes=max_bytes)
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{tsv_gz_path.name} contains no eye-tracking sample rows.")
    rows: list[list[float | None]] = []
    width = len(columns)
    for row_idx, line in enumerate(lines, start=1):
        parts = line.split("\t")
        if len(parts) != width:
            raise ValueError(
                f"{tsv_gz_path.name} row {row_idx} has {len(parts)} columns, expected {width}."
            )
        parsed_row: list[float | None] = []
        for col_idx, raw_val in enumerate(parts):
            if raw_val == "n/a":
                if col_idx == 0:
                    raise ValueError(
                        f"{tsv_gz_path.name} row {row_idx} timestamp column must not be 'n/a'."
                    )
                parsed_row.append(None)
                continue
            try:
                num = float(raw_val)
            except ValueError as exc:
                raise ValueError(
                    f"{tsv_gz_path.name} row {row_idx} has invalid cell {raw_val!r}."
                ) from exc
            if not math.isfinite(num):
                raise ValueError(f"{tsv_gz_path.name} row {row_idx} has non-finite value.")
            parsed_row.append(num)
        rows.append(parsed_row)
    return sidecar, rows
