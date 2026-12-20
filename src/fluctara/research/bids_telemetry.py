# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG telemetry companion writers
"""Write and read the typed telemetry companion of a BIDS-EEG export.

The companion is a BIDS derivative under ``derivatives/fluctara-telemetry/`` that repeats
every exported sample in a query-friendly form: JSON Lines, Parquet (with ``pyarrow``) or
HDF5 (with ``h5py``). The optional libraries are imported only when their format is asked
for.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fluctara.research.bids_model import BIDS_SPEC_VERSION, BidsEegRecording

TELEMETRY_DERIVATIVE_DIR = Path("derivatives") / "fluctara-telemetry"
"""Directory of the telemetry companion, relative to the dataset root."""


def read_telemetry_parquet(path: Path) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Read a companion telemetry Parquet file.

    Parameters
    ----------
    path : Path
        The ``telemetry.parquet`` file.

    Returns
    -------
    tuple[dict[str, str], list[dict[str, Any]]]
        The column types by name, and the rows.

    Raises
    ------
    RuntimeError
        When ``pyarrow`` is not installed.
    """
    try:
        pq: Any = importlib.import_module("pyarrow.parquet")
    except ImportError as exc:
        raise RuntimeError(
            "Parquet inspection requested but pyarrow is not installed in this environment."
        ) from exc
    table = pq.read_table(path)
    schema_types = {field.name: str(field.type) for field in table.schema}
    return schema_types, list(table.to_pylist())


def _write_parquet(
    deriv_dir: Path, subject_recordings: Sequence[tuple[str, BidsEegRecording]]
) -> Path:
    """Write one typed row per sample and channel to ``telemetry.parquet``.

    Parameters
    ----------
    deriv_dir : Path
        The companion directory.
    subject_recordings : Sequence[tuple[str, BidsEegRecording]]
        Each recording with its BIDS subject identifier.

    Returns
    -------
    Path
        The written file.

    Raises
    ------
    RuntimeError
        When ``pyarrow`` is not installed.
    """
    try:
        pa: Any = importlib.import_module("pyarrow")
        pq: Any = importlib.import_module("pyarrow.parquet")
    except ImportError as exc:
        raise RuntimeError(
            "Parquet export requested but pyarrow is not installed in this environment."
        ) from exc
    schema = pa.schema(
        [
            ("participant_id", pa.string()),
            ("task", pa.string()),
            ("session", pa.string()),
            ("run", pa.string()),
            ("sample_index", pa.int64()),
            ("sampling_frequency_hz", pa.float64()),
            ("channel", pa.string()),
            ("value_uv", pa.float64()),
        ]
    )
    rows: list[dict[str, Any]] = []
    for sub_id, rec in subject_recordings:
        for s_idx, sample_row in enumerate(rec.samples_uv):
            for ch_spec, value_uv in zip(rec.channels, sample_row, strict=True):
                rows.append(
                    {
                        "participant_id": sub_id,
                        "task": rec.task_name,
                        "session": rec.session_label or "n/a",
                        "run": rec.run_label or "n/a",
                        "sample_index": int(s_idx),
                        "sampling_frequency_hz": float(rec.sampling_frequency_hz),
                        "channel": ch_spec.name,
                        "value_uv": float(value_uv),
                    }
                )
    out = deriv_dir / "telemetry.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), out)
    return out


def _write_hdf5(
    deriv_dir: Path,
    subject_recordings: Sequence[tuple[str, BidsEegRecording]],
    *,
    bids_version: str = BIDS_SPEC_VERSION,
) -> Path:
    """Write one HDF5 group per recording to ``telemetry.h5``.

    Parameters
    ----------
    deriv_dir : Path
        The companion directory.
    subject_recordings : Sequence[tuple[str, BidsEegRecording]]
        Each recording with its BIDS subject identifier.
    bids_version : str
        BIDS specification revision recorded in the export.

    Returns
    -------
    Path
        The written file.

    Raises
    ------
    RuntimeError
        When ``h5py`` or ``numpy`` is not installed.
    """
    try:
        h5py: Any = importlib.import_module("h5py")
        np: Any = importlib.import_module("numpy")
    except ImportError as exc:
        raise RuntimeError(
            "HDF5 export requested but h5py is not installed in this environment."
        ) from exc
    out = deriv_dir / "telemetry.h5"
    with h5py.File(out, "w") as handle:
        handle.attrs["bids_version"] = bids_version
        for idx, (sub_id, rec) in enumerate(subject_recordings):
            grp = handle.create_group(f"{sub_id}_{rec.task_name}_{idx}")
            grp.attrs["participant_id"] = sub_id
            grp.attrs["task"] = rec.task_name
            grp.attrs["sampling_frequency_hz"] = rec.sampling_frequency_hz
            grp.attrs["channel_names"] = [c.name for c in rec.channels]
            grp.create_dataset("eeg_uv", data=np.asarray(rec.samples_uv, dtype=np.float64))
    return out


def _write_jsonl(
    deriv_dir: Path, subject_recordings: Sequence[tuple[str, BidsEegRecording]]
) -> Path:
    """Write one JSON line per sample to ``telemetry.jsonl``.

    Parameters
    ----------
    deriv_dir : Path
        The companion directory.
    subject_recordings : Sequence[tuple[str, BidsEegRecording]]
        Each recording with its BIDS subject identifier.

    Returns
    -------
    Path
        The written file.
    """
    out = deriv_dir / "telemetry.jsonl"
    with out.open("w", encoding="utf-8") as handle:
        for sub_id, rec in subject_recordings:
            for s_idx, sample_row in enumerate(rec.samples_uv):
                record = {
                    "participant_id": sub_id,
                    "task": rec.task_name,
                    "session": rec.session_label or "n/a",
                    "run": rec.run_label or "n/a",
                    "sample_index": s_idx,
                    "sampling_frequency_hz": rec.sampling_frequency_hz,
                    "channels_uv": {
                        c.name: float(v) for c, v in zip(rec.channels, sample_row, strict=True)
                    },
                }
                handle.write(json.dumps(record, separators=(",", ":")) + "\n")
    return out


_WRITERS = {"parquet": _write_parquet, "hdf5": _write_hdf5, "jsonl": _write_jsonl}


def write_telemetry_companion(
    root: Path,
    subject_recordings: Sequence[tuple[str, BidsEegRecording]],
    telemetry_format: str,
    *,
    bids_version: str = BIDS_SPEC_VERSION,
) -> tuple[str, list[str]]:
    """Write the telemetry derivative under ``derivatives/fluctara-telemetry/``.

    Parameters
    ----------
    root : Path
        The dataset root.
    subject_recordings : Sequence[tuple[str, BidsEegRecording]]
        Each exported recording with its BIDS subject identifier.
    telemetry_format : str
        ``"jsonl"``, ``"parquet"`` or ``"hdf5"``.
    bids_version : str
        BIDS specification version recorded in the derivative metadata.

    Returns
    -------
    tuple[str, list[str]]
        The format written, and the created paths relative to ``root``; the telemetry
        file is the last one.

    Raises
    ------
    ValueError
        When the format is not one of the three.

    Notes
    -----
    ``RuntimeError`` — When the format's optional library is not installed.
    """
    writer = _WRITERS.get(telemetry_format)
    if writer is None:
        raise ValueError(f"Unsupported telemetry_format: {telemetry_format!r}")
    deriv_dir = root / TELEMETRY_DERIVATIVE_DIR
    deriv_dir.mkdir(parents=True, exist_ok=True)
    deriv_desc = deriv_dir / "dataset_description.json"
    deriv_desc.write_text(
        json.dumps(
            {
                "Name": "Fluctara Telemetry Companion",
                "BIDSVersion": bids_version,
                "DatasetType": "derivative",
                "GeneratedBy": [{"Name": "Fluctara", "Version": f"bids-exporter-{bids_version}"}],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    out = (
        _write_hdf5(deriv_dir, subject_recordings, bids_version=bids_version)
        if telemetry_format == "hdf5"
        else writer(deriv_dir, subject_recordings)
    )
    return telemetry_format, [
        deriv_desc.relative_to(root).as_posix(),
        out.relative_to(root).as_posix(),
    ]
