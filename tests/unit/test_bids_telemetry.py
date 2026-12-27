# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG telemetry companion tests
"""The typed Parquet telemetry companion and its optional-dependency guards."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal

import pytest

from fluctara.research import (
    BidsExportManifest,
    BidsExportPolicy,
    export_bids_eeg_dataset,
    read_telemetry_parquet,
)
from tests.bids_support import sample_recording as _sample_recording
from tests.device_driver_installation import absent_package_folder, check_installation


def _export(destination: Path, telemetry_format: str) -> BidsExportManifest:
    """Export the consented participant's two-channel EEG recording."""
    rec = _sample_recording("parquet-subj-1")
    return export_bids_eeg_dataset(
        [rec],
        destination,
        policy=BidsExportPolicy(study_name="EEG Telemetry"),
        consent_checker={rec.participant_id}.__contains__,
        telemetry_format=telemetry_format,
    )


def test_bids_parquet_typed_roundtrip(tmp_path: Path) -> None:
    """Recover typed samples and the exported subject from the Parquet companion."""
    out_pq = tmp_path / "bids_parquet"
    manifest = _export(out_pq, "parquet")
    assert manifest.validation.valid
    assert manifest.telemetry_format == "parquet"
    assert manifest.telemetry_path == "derivatives/fluctara-telemetry/telemetry.parquet"
    schema_types, rows = read_telemetry_parquet(out_pq / manifest.telemetry_path)
    assert schema_types == {
        "participant_id": "string",
        "task": "string",
        "session": "string",
        "run": "string",
        "sample_index": "int64",
        "sampling_frequency_hz": "double",
        "channel": "string",
        "value_uv": "double",
    }
    assert rows == [
        {
            "participant_id": manifest.exported_subjects[0],
            "task": "entrainment",
            "session": "01",
            "run": "01",
            "sample_index": index,
            "sampling_frequency_hz": 250.0,
            "channel": channel,
            "value_uv": value,
        }
        for index, pair in enumerate(((12.5, -8.25), (14.0, -7.5), (10.25, -9.0)))
        for channel, value in zip(("Fp1", "O1"), pair, strict=True)
    ]


def test_bids_hdf5_roundtrip(tmp_path: Path) -> None:
    """Recover the same participant and sample matrix from the HDF5 companion."""
    import h5py

    out_h5 = tmp_path / "bids_h5"
    manifest_h5 = _export(out_h5, "hdf5")
    assert manifest_h5.validation.valid
    assert manifest_h5.telemetry_format == "hdf5"
    with h5py.File(out_h5 / manifest_h5.telemetry_path, "r") as handle:
        assert handle.attrs["bids_version"] == "1.9.0"
        groups = list(handle.keys())
        assert len(groups) == 1
        group = handle[groups[0]]
        assert group.attrs["participant_id"] == manifest_h5.exported_subjects[0]
        assert group.attrs["task"] == "entrainment"
        assert group.attrs["sampling_frequency_hz"] == 250.0
        assert list(group.attrs["channel_names"]) == ["Fp1", "O1"]
        assert group["eeg_uv"].shape == (3, 2)
        assert group["eeg_uv"][:].tolist() == [
            [12.5, -8.25],
            [14.0, -7.5],
            [10.25, -9.0],
        ]


def _snapshot(folder: Path) -> dict[Path, bytes | None]:
    """Include empty directories to catch abandoned staging or backup paths."""
    return {
        path.relative_to(folder): path.read_bytes() if path.is_file() else None
        for path in folder.rglob("*")
    }


@pytest.mark.parametrize(("fmt", "driver"), [("parquet", "pyarrow"), ("hdf5", "h5py")])
def test_bids_telemetry_refuses_missing_writer(
    tmp_path: Path,
    fmt: str,
    driver: Literal["pyarrow", "h5py"],
) -> None:
    """Fail both new and replacement exports without disturbing a validated dataset."""
    exports = tmp_path / "exports"
    destination = exports / "study"
    installed = _export(destination, fmt)
    assert installed.validation.valid
    assert (destination / installed.telemetry_path).is_file()
    before = _snapshot(exports)
    check_installation(tmp_path, "absent", __file__, fmt, installed.telemetry_path, driver=driver)
    assert _snapshot(exports) == before


if __name__ == "__main__":
    telemetry, companion = sys.argv[3:]
    missing: Literal["pyarrow", "h5py"] = "pyarrow" if telemetry == "parquet" else "h5py"
    root = absent_package_folder(missing) / "exports"
    if telemetry == "parquet":
        for source in (root / "study" / companion, root / "missing.parquet"):
            with pytest.raises(RuntimeError, match="pyarrow"):
                read_telemetry_parquet(source)
    for target in ("new", "study"):
        with pytest.raises(RuntimeError, match=missing) as refusal:
            _export(root / target, telemetry)
        assert isinstance(refusal.value.__cause__, ModuleNotFoundError)
        assert refusal.value.__cause__.name == missing
