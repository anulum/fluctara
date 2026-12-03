# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG telemetry companion tests
"""The typed Parquet telemetry companion and its optional-dependency guards."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

from fluctara.research import (
    BidsExportPolicy,
    export_bids_eeg_dataset,
    read_telemetry_parquet,
)
from tests.bids_support import sample_recording as _sample_recording


def test_bids_parquet_typed_roundtrip_and_missing_dependency_guards(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify typed Parquet round-trip and fail-closed optional dependency guards."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    rec = _sample_recording("parquet-subj-1")

    # Deterministic missing-pyarrow & missing-h5py guards (work even when installed)
    real_import = importlib.import_module

    def _block_optional(name: str, package: str | None = None) -> Any:
        if name in {"pyarrow", "pyarrow.parquet", "h5py"}:
            raise ImportError(f"blocked {name}")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", _block_optional)
    with pytest.raises(RuntimeError, match="pyarrow"):
        export_bids_eeg_dataset(
            [rec],
            tmp_path / "no_pa",
            policy=BidsExportPolicy(study_name="No Parquet"),
            consent_checker=lambda _pid: True,
            telemetry_format="parquet",
        )
    with pytest.raises(RuntimeError, match="pyarrow"):
        read_telemetry_parquet(tmp_path / "missing.parquet")
    with pytest.raises(RuntimeError, match="h5py"):
        export_bids_eeg_dataset(
            [rec],
            tmp_path / "no_h5",
            policy=BidsExportPolicy(study_name="No HDF5"),
            consent_checker=lambda _pid: True,
            telemetry_format="hdf5",
        )
    monkeypatch.setattr(importlib, "import_module", real_import)

    # Real typed Parquet round-trip when pyarrow is installed in the test environment
    try:
        importlib.import_module("pyarrow")
        has_pyarrow = True
    except ImportError:
        has_pyarrow = False

    if has_pyarrow:
        out_pq = tmp_path / "bids_parquet"
        manifest = export_bids_eeg_dataset(
            [rec],
            out_pq,
            policy=BidsExportPolicy(study_name="Parquet Typed Study"),
            consent_checker=lambda _pid: True,
            telemetry_format="parquet",
        )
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
        assert len(rows) == 6
        assert rows[0]["participant_id"] == manifest.exported_subjects[0]
        assert rows[0]["channel"] == "Fp1"
        assert rows[0]["value_uv"] == pytest.approx(12.5)
        assert rows[1]["channel"] == "O1"
        assert rows[1]["value_uv"] == pytest.approx(-8.25)

    # Real HDF5 round-trip when h5py is installed in the test environment
    try:
        h5py: Any = importlib.import_module("h5py")
        has_h5py = True
    except ImportError:
        has_h5py = False

    if has_h5py:
        out_h5 = tmp_path / "bids_h5"
        manifest_h5 = export_bids_eeg_dataset(
            [rec],
            out_h5,
            policy=BidsExportPolicy(study_name="HDF5 Study"),
            consent_checker=lambda _pid: True,
            telemetry_format="hdf5",
        )
        assert manifest_h5.validation.valid
        assert manifest_h5.telemetry_format == "hdf5"
        with h5py.File(out_h5 / manifest_h5.telemetry_path, "r") as handle:
            assert handle.attrs["bids_version"] == "1.9.0"
            groups = list(handle.keys())
            assert len(groups) == 1
            assert handle[groups[0]].attrs["participant_id"] == manifest_h5.exported_subjects[0]
            assert handle[groups[0]]["eeg_uv"].shape == (3, 2)
