# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SNIRF v1.1 HDF5 Reader and Writer
"""Shared Near Infrared Spectroscopy Format (SNIRF v1.1) HDF5 codec.

References
----------
Society for Functional Near Infrared Spectroscopy, *SNIRF Specification v1.1*
(``https://github.com/fNIRS/snirf/blob/v1.1/snirf_specification.md``):

- ``/formatVersion``: required string ``"1.1"``.
- ``/nirs/metaDataTags``: all six required string datasets (``SubjectID``,
  ``MeasurementDate``, ``MeasurementTime``, ``LengthUnit``, ``TimeUnit``,
  ``FrequencyUnit``). Missing tags, invalid ISO date/time strings, or wrong-case
  / cross-dimension units are refused fail closed.
- ``/nirs/probe``: ``wavelengths``, ``sourcePos3D``, ``detectorPos3D``,
  ``sourceLabels``, ``detectorLabels``.
- ``/nirs/data1``: ``time``, ``dataTimeSeries``, and 1-based
  ``measurementList{k}`` groups (``dataType = 1`` = CW amplitude).
- ``/nirs/stim{m}``: optional experimental stimulus blocks.

Notes
-----
``h5py`` is an optional extra and is imported lazily inside HDF5 I/O calls so
application startup and non-HDF5 routes succeed when ``h5py`` is absent.
"""

from __future__ import annotations

import datetime
import importlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

SNIRF_FORMAT_VERSION = "1.1"
"""SNIRF specification format version written to ``/formatVersion``."""

REQUIRED_SNIRF_METADATA_TAGS: tuple[str, ...] = (
    "SubjectID",
    "MeasurementDate",
    "MeasurementTime",
    "LengthUnit",
    "TimeUnit",
    "FrequencyUnit",
)
"""Six mandatory SNIRF v1.1 datasets under ``/nirs/metaDataTags``."""

VALID_SNIRF_LENGTH_UNITS: frozenset[str] = frozenset({"mm", "cm", "m", "um"})
"""Case-sensitive SI/UCUM length unit symbols accepted for ``LengthUnit``."""

VALID_SNIRF_TIME_UNITS: frozenset[str] = frozenset({"s", "ms", "us"})
"""Case-sensitive SI/UCUM time unit symbols accepted for ``TimeUnit``."""

VALID_SNIRF_FREQUENCY_UNITS: frozenset[str] = frozenset({"Hz", "kHz", "MHz"})
"""Case-sensitive SI/UCUM frequency unit symbols accepted for ``FrequencyUnit``."""

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_TIME_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?$")


class SnirfHdf5UnavailableError(RuntimeError):
    """Raised when SNIRF v1.1 HDF5 I/O is requested without optional ``h5py`` installed."""


def _require_h5py() -> Any:
    """Import ``h5py`` lazily or raise :class:`SnirfHdf5UnavailableError`."""
    try:
        return importlib.import_module("h5py")
    except ImportError as exc:
        raise SnirfHdf5UnavailableError(
            "SNIRF v1.1 HDF5 support requires optional dependency 'h5py', which is not installed."
        ) from exc


def _validate_metadata_tags(tags: dict[str, str]) -> None:
    """Validate all six required SNIRF v1.1 ``/nirs/metaDataTags`` and case-sensitive units."""
    for required in REQUIRED_SNIRF_METADATA_TAGS:
        raw_val = tags.get(required)
        if not isinstance(raw_val, str) or not raw_val.strip():
            raise ValueError(f"SNIRF v1.1 requires non-empty '/nirs/metaDataTags/{required}'.")

    date_str = tags["MeasurementDate"].strip()
    if not _ISO_DATE_RE.match(date_str):
        raise ValueError("SNIRF MeasurementDate must follow YYYY-MM-DD format.")
    try:
        datetime.date.fromisoformat(date_str)
    except ValueError as exc:
        raise ValueError("SNIRF MeasurementDate is not a valid calendar date.") from exc

    time_str = tags["MeasurementTime"].strip()
    match = _ISO_TIME_RE.match(time_str)
    if match is None:
        raise ValueError("SNIRF MeasurementTime must follow hh:mm:ss[.fff][Z|±hh:mm] format.")
    hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if hour > 23 or minute > 59 or second > 59:
        raise ValueError("SNIRF MeasurementTime contains out-of-range clock components.")

    length_unit = tags["LengthUnit"].strip()
    if length_unit not in VALID_SNIRF_LENGTH_UNITS:
        raise ValueError(
            f"SNIRF LengthUnit {length_unit!r} is unsupported; expected one of "
            f"{sorted(VALID_SNIRF_LENGTH_UNITS)} (case-sensitive)."
        )
    time_unit = tags["TimeUnit"].strip()
    if time_unit not in VALID_SNIRF_TIME_UNITS:
        raise ValueError(
            f"SNIRF TimeUnit {time_unit!r} is unsupported; expected one of "
            f"{sorted(VALID_SNIRF_TIME_UNITS)} (case-sensitive)."
        )
    freq_unit = tags["FrequencyUnit"].strip()
    if freq_unit not in VALID_SNIRF_FREQUENCY_UNITS:
        raise ValueError(
            f"SNIRF FrequencyUnit {freq_unit!r} is unsupported; expected one of "
            f"{sorted(VALID_SNIRF_FREQUENCY_UNITS)} (case-sensitive)."
        )


@dataclass(frozen=True)
class SnirfMeasurementChannel:
    """One optical source–detector–wavelength channel in ``/nirs/data1/measurementList*``.

    SNIRF uses 1-based indexing for ``source_index``, ``detector_index``, and
    ``wavelength_index``.

    Attributes
    ----------
    source_index : int
        1-based index into ``probe/sourcePos3D``.
    detector_index : int
        1-based index into ``probe/detectorPos3D``.
    wavelength_index : int
        1-based index into ``probe/wavelengths``.
    data_type : int
        SNIRF data type code (``1`` = CW amplitude).
    data_type_index : int
        SNIRF data type sub-index (default ``1``).
    """

    source_index: int
    detector_index: int
    wavelength_index: int
    data_type: int = 1
    data_type_index: int = 1

    def __post_init__(self) -> None:
        """Validate 1-based positive SNIRF channel indices."""
        if self.source_index < 1 or self.detector_index < 1 or self.wavelength_index < 1:
            raise ValueError("SNIRF source, detector, and wavelength indices must be >= 1.")
        if self.data_type < 1 or self.data_type_index < 1:
            raise ValueError("SNIRF data_type and data_type_index must be >= 1.")


@dataclass(frozen=True)
class SnirfStimulus:
    """One SNIRF stimulus event block under ``/nirs/stim*``.

    Attributes
    ----------
    name : str
        Non-empty stimulus condition name.
    data : tuple[tuple[float, float, float], ...]
        Rows of ``(onset_s, duration_s, amplitude)``.
    """

    name: str
    data: tuple[tuple[float, float, float], ...]

    def __post_init__(self) -> None:
        """Validate non-empty stimulus name and finite non-negative onset/duration rows."""
        if not self.name.strip():
            raise ValueError("SNIRF stimulus name must be non-empty.")
        if not self.data:
            raise ValueError("SNIRF stimulus data must contain at least one event row.")
        for onset_s, duration_s, amplitude in self.data:
            if (
                not math.isfinite(onset_s)
                or onset_s < 0.0
                or not math.isfinite(duration_s)
                or duration_s < 0.0
                or not math.isfinite(amplitude)
            ):
                raise ValueError(
                    "SNIRF stimulus rows must have finite non-negative onset/duration "
                    "and finite amplitude."
                )


@dataclass(frozen=True)
class SnirfRecording:
    """Validated in-memory representation of a SNIRF v1.1 ``/nirs`` recording.

    Attributes
    ----------
    metadata_tags : dict[str, str]
        Key–value metadata written under ``/nirs/metaDataTags``. Must include all
        six required SNIRF v1.1 datasets: ``SubjectID``, ``MeasurementDate``,
        ``MeasurementTime``, ``LengthUnit``, ``TimeUnit``, and ``FrequencyUnit``.
    wavelengths_nm : tuple[float, ...]
        Nominal optical wavelengths in nanometres.
    source_pos_3d : tuple[tuple[float, float, float], ...]
        3D source optode coordinates ``(x, y, z)``.
    detector_pos_3d : tuple[tuple[float, float, float], ...]
        3D detector optode coordinates ``(x, y, z)``.
    source_labels : tuple[str, ...]
        Source optode labels matching ``source_pos_3d``.
    detector_labels : tuple[str, ...]
        Detector optode labels matching ``detector_pos_3d``.
    time_s : tuple[float, ...]
        Strictly increasing sample timestamps in seconds.
    data_time_series : tuple[tuple[float, ...], ...]
        2D sample-major optical measurement matrix ``[time][channel]``.
    measurement_list : tuple[SnirfMeasurementChannel, ...]
        Ordered channel descriptors matching ``data_time_series`` columns.
    stimuli : tuple[SnirfStimulus, ...]
        Optional experimental stimulus blocks.
    """

    metadata_tags: dict[str, str]
    wavelengths_nm: tuple[float, ...]
    source_pos_3d: tuple[tuple[float, float, float], ...]
    detector_pos_3d: tuple[tuple[float, float, float], ...]
    source_labels: tuple[str, ...]
    detector_labels: tuple[str, ...]
    time_s: tuple[float, ...]
    data_time_series: tuple[tuple[float, ...], ...]
    measurement_list: tuple[SnirfMeasurementChannel, ...]
    stimuli: tuple[SnirfStimulus, ...] = ()

    def __post_init__(self) -> None:
        """Validate required metadata tags, probe geometry, monotonic time, and indices."""
        _validate_metadata_tags(self.metadata_tags)
        if not self.wavelengths_nm or any(
            not math.isfinite(w) or w <= 0.0 for w in self.wavelengths_nm
        ):
            raise ValueError("SNIRF wavelengths_nm must contain positive finite values.")
        if not self.source_pos_3d or len(self.source_labels) != len(self.source_pos_3d):
            raise ValueError("SNIRF source_pos_3d and source_labels must be non-empty and match.")
        if not self.detector_pos_3d or len(self.detector_labels) != len(self.detector_pos_3d):
            raise ValueError(
                "SNIRF detector_pos_3d and detector_labels must be non-empty and match."
            )
        for coords in (*self.source_pos_3d, *self.detector_pos_3d):
            if any(not math.isfinite(v) for v in coords):
                raise ValueError("SNIRF optode coordinates must be finite.")
        if len(self.time_s) < 2:
            raise ValueError("SNIRF time_s must contain at least two timestamps.")
        prev_t = -math.inf
        for t in self.time_s:
            if not math.isfinite(t) or t <= prev_t:
                raise ValueError("SNIRF time_s must be finite and strictly increasing.")
            prev_t = t
        if not self.measurement_list:
            raise ValueError("SNIRF measurement_list must contain at least one channel.")
        if len(self.data_time_series) != len(self.time_s):
            raise ValueError("SNIRF data_time_series row count must match len(time_s).")
        n_ch = len(self.measurement_list)
        for row in self.data_time_series:
            if len(row) != n_ch or any(not math.isfinite(v) for v in row):
                raise ValueError(
                    "SNIRF data_time_series rows must match channel count and be finite."
                )
        n_src = len(self.source_pos_3d)
        n_det = len(self.detector_pos_3d)
        n_wl = len(self.wavelengths_nm)
        for ch in self.measurement_list:
            if ch.source_index > n_src or ch.detector_index > n_det or ch.wavelength_index > n_wl:
                raise ValueError("SNIRF measurementList index exceeds probe dimensions.")


def _decode_scalar_str(raw: Any, dataset_type: type[Any]) -> str:
    """Decode an HDF5 string dataset scalar (bytes or str) to Python ``str``."""
    val = raw[()] if isinstance(raw, dataset_type) else raw
    if isinstance(val, bytes):
        return val.decode("utf-8")
    return str(val)


def write_snirf(path: Path, recording: SnirfRecording) -> Path:
    """Write a validated :class:`SnirfRecording` to a SNIRF v1.1 HDF5 file.

    Parameters
    ----------
    path : Path
        Output ``.snirf`` file path.
    recording : SnirfRecording
        Validated recording carrying all six required SNIRF v1.1 ``metaDataTags``.

    Returns
    -------
    Path
        Written ``.snirf`` file path.

    Notes
    -----
    ``SnirfHdf5UnavailableError`` — When optional dependency ``h5py`` is not
    installed.
    """
    h5py = _require_h5py()
    path.parent.mkdir(parents=True, exist_ok=True)
    str_dtype = h5py.string_dtype(encoding="utf-8")
    with h5py.File(path, "w") as handle:
        handle.create_dataset("formatVersion", data=SNIRF_FORMAT_VERSION, dtype=str_dtype)
        nirs = handle.create_group("nirs")

        meta = nirs.create_group("metaDataTags")
        for key, value in sorted(recording.metadata_tags.items()):
            meta.create_dataset(key, data=str(value), dtype=str_dtype)

        probe = nirs.create_group("probe")
        probe.create_dataset(
            "wavelengths", data=np.asarray(recording.wavelengths_nm, dtype=np.float64)
        )
        probe.create_dataset(
            "sourcePos3D", data=np.asarray(recording.source_pos_3d, dtype=np.float64)
        )
        probe.create_dataset(
            "detectorPos3D", data=np.asarray(recording.detector_pos_3d, dtype=np.float64)
        )
        probe.create_dataset(
            "sourceLabels",
            data=np.asarray(recording.source_labels, dtype=object),
            dtype=str_dtype,
        )
        probe.create_dataset(
            "detectorLabels",
            data=np.asarray(recording.detector_labels, dtype=object),
            dtype=str_dtype,
        )

        data1 = nirs.create_group("data1")
        data1.create_dataset("time", data=np.asarray(recording.time_s, dtype=np.float64))
        data1.create_dataset(
            "dataTimeSeries",
            data=np.asarray(recording.data_time_series, dtype=np.float64),
        )
        for idx, ch in enumerate(recording.measurement_list, start=1):
            ml = data1.create_group(f"measurementList{idx}")
            ml.create_dataset("sourceIndex", data=np.int64(ch.source_index))
            ml.create_dataset("detectorIndex", data=np.int64(ch.detector_index))
            ml.create_dataset("wavelengthIndex", data=np.int64(ch.wavelength_index))
            ml.create_dataset("dataType", data=np.int64(ch.data_type))
            ml.create_dataset("dataTypeIndex", data=np.int64(ch.data_type_index))

        for s_idx, stim in enumerate(recording.stimuli, start=1):
            sg = nirs.create_group(f"stim{s_idx}")
            sg.create_dataset("name", data=stim.name, dtype=str_dtype)
            sg.create_dataset("data", data=np.asarray(stim.data, dtype=np.float64))

    return path


def extract_snirf_metadata_strings(path: Path) -> dict[str, str]:
    """Read all string metadata tags from ``/nirs/metaDataTags`` in a ``.snirf`` file.

    Parameters
    ----------
    path : Path
        Path to the ``.snirf`` HDF5 file.

    Returns
    -------
    dict[str, str]
        Metadata key–value pairs decoded as UTF-8 strings.

    Raises
    ------
    ValueError
        When ``path`` is not a readable SNIRF HDF5 file or lacks ``/nirs/metaDataTags``.

    Notes
    -----
    ``SnirfHdf5UnavailableError`` — When optional dependency ``h5py`` is not
    installed.
    """
    h5py = _require_h5py()
    dataset_type: type[Any] = h5py.Dataset
    try:
        with h5py.File(path, "r") as handle:
            if "nirs" not in handle or "metaDataTags" not in handle["nirs"]:
                raise ValueError(f"{path.name} missing required '/nirs/metaDataTags' group.")
            meta_grp = handle["nirs"]["metaDataTags"]
            return {
                key: _decode_scalar_str(meta_grp[key], dataset_type)
                for key in sorted(meta_grp.keys())
            }
    except OSError as exc:
        raise ValueError(f"{path.name} is not a readable HDF5 SNIRF file: {exc}") from exc


def read_snirf(path: Path) -> SnirfRecording:
    """Read and strictly validate a SNIRF v1.1 HDF5 file.

    Parameters
    ----------
    path : Path
        Path to the ``.snirf`` file.

    Returns
    -------
    SnirfRecording
        Validated in-memory SNIRF recording.

    Raises
    ------
    ValueError
        When the file is corrupt, lacks required SNIRF v1.1 groups or mandatory
        ``metaDataTags``, or fails numerical/dimensional integrity checks.

    Notes
    -----
    ``SnirfHdf5UnavailableError`` — When optional dependency ``h5py`` is not
    installed.
    """
    h5py = _require_h5py()
    dataset_type: type[Any] = h5py.Dataset
    try:
        with h5py.File(path, "r") as handle:
            if "formatVersion" not in handle:
                raise ValueError(f"{path.name} missing required '/formatVersion'.")
            version = _decode_scalar_str(handle["formatVersion"], dataset_type).strip()
            if not version.startswith("1."):
                raise ValueError(f"Unsupported SNIRF formatVersion {version!r}; expected 1.x.")
            if "nirs" not in handle:
                raise ValueError(f"{path.name} missing required '/nirs' group.")
            nirs = handle["nirs"]
            for required in ("metaDataTags", "probe", "data1"):
                if required not in nirs:
                    raise ValueError(f"{path.name} missing required '/nirs/{required}' group.")

            meta_grp = nirs["metaDataTags"]
            metadata_tags = {
                key: _decode_scalar_str(meta_grp[key], dataset_type)
                for key in sorted(meta_grp.keys())
            }
            for req_tag in REQUIRED_SNIRF_METADATA_TAGS:
                if req_tag not in metadata_tags or not metadata_tags[req_tag].strip():
                    raise ValueError(
                        f"{path.name} missing required '/nirs/metaDataTags/{req_tag}'."
                    )

            probe = nirs["probe"]
            wavelengths = tuple(
                float(v) for v in np.asarray(probe["wavelengths"], dtype=np.float64)
            )
            src_arr = np.asarray(probe["sourcePos3D"], dtype=np.float64)
            det_arr = np.asarray(probe["detectorPos3D"], dtype=np.float64)
            if (
                src_arr.ndim != 2
                or src_arr.shape[1] != 3
                or det_arr.ndim != 2
                or det_arr.shape[1] != 3
            ):
                raise ValueError(f"{path.name} probe optode positions must have shape (N, 3).")
            source_pos = tuple((float(r[0]), float(r[1]), float(r[2])) for r in src_arr)
            detector_pos = tuple((float(r[0]), float(r[1]), float(r[2])) for r in det_arr)
            source_labels = tuple(
                _decode_scalar_str(item, dataset_type) for item in probe["sourceLabels"][()]
            )
            detector_labels = tuple(
                _decode_scalar_str(item, dataset_type) for item in probe["detectorLabels"][()]
            )

            data1 = nirs["data1"]
            time_s = tuple(float(v) for v in np.asarray(data1["time"], dtype=np.float64))
            series_arr = np.asarray(data1["dataTimeSeries"], dtype=np.float64)
            if series_arr.ndim != 2:
                raise ValueError(f"{path.name} dataTimeSeries must be a 2D array.")
            data_rows = tuple(tuple(float(v) for v in row) for row in series_arr)

            ml_keys = sorted(
                (k for k in data1 if k.startswith("measurementList")),
                key=lambda name: int(name.removeprefix("measurementList")),
            )
            channels: list[SnirfMeasurementChannel] = []
            for ml_key in ml_keys:
                ml = data1[ml_key]
                channels.append(
                    SnirfMeasurementChannel(
                        source_index=int(ml["sourceIndex"][()]),
                        detector_index=int(ml["detectorIndex"][()]),
                        wavelength_index=int(ml["wavelengthIndex"][()]),
                        data_type=int(ml["dataType"][()]) if "dataType" in ml else 1,
                        data_type_index=(
                            int(ml["dataTypeIndex"][()]) if "dataTypeIndex" in ml else 1
                        ),
                    )
                )

            stim_keys = sorted(
                (k for k in nirs if k.startswith("stim")),
                key=lambda name: int(name.removeprefix("stim")),
            )
            stimuli: list[SnirfStimulus] = []
            for skey in stim_keys:
                sg = nirs[skey]
                s_arr = np.asarray(sg["data"], dtype=np.float64)
                if s_arr.ndim != 2 or s_arr.shape[1] != 3:
                    raise ValueError(f"{path.name} {skey}/data must have shape (M, 3).")
                stimuli.append(
                    SnirfStimulus(
                        name=_decode_scalar_str(sg["name"], dataset_type),
                        data=tuple((float(r[0]), float(r[1]), float(r[2])) for r in s_arr),
                    )
                )
    except OSError as exc:
        raise ValueError(f"{path.name} is not a readable HDF5 SNIRF file: {exc}") from exc

    return SnirfRecording(
        metadata_tags=metadata_tags,
        wavelengths_nm=wavelengths,
        source_pos_3d=source_pos,
        detector_pos_3d=detector_pos,
        source_labels=source_labels,
        detector_labels=detector_labels,
        time_s=time_s,
        data_time_series=data_rows,
        measurement_list=tuple(channels),
        stimuli=tuple(stimuli),
    )
