# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Research Export

"""Check research exports in installations with and without HDF5 support."""

from __future__ import annotations

import io
import json
import math
from pathlib import Path
from typing import Any

from fluctara.research.export import ResearchExporter
from tests.device_driver_installation import absent_package_folder, check_installation


def _sample_records() -> list[dict[str, Any]]:
    return [
        {
            "datapoint_id": "d1",
            "study_id": "s1",
            "participant_id": "p1",
            "metric": "evs_avg",
            "value": 0.72,
            "quality_score": 0.9,
            "recorded_at": "2026-03-01T10:00:00",
        },
        {
            "datapoint_id": "d2",
            "study_id": "s1",
            "participant_id": "p1",
            "metric": "evs_avg",
            "value": 0.81,
            "quality_score": 0.95,
            "recorded_at": "2026-03-02T10:00:00",
        },
        {
            "datapoint_id": "d3",
            "study_id": "s1",
            "participant_id": "p2",
            "metric": "reaction_time_ms",
            "value": 312.5,
            "quality_score": 1.0,
            "recorded_at": "2026-03-01T11:00:00",
        },
    ]


def test_export_csv() -> None:
    """Include the headers and a recorded value in a named CSV file."""
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="csv", study_id="study-001")
    assert result.format == "csv"
    assert result.record_count == 3
    assert result.byte_size > 0
    assert result.filename == "study-001.csv"
    text = result.content.decode("utf-8")
    assert "datapoint_id" in text
    assert "0.72" in text


def test_export_csv_empty() -> None:
    """Return a zero-byte CSV for an empty study."""
    exporter = ResearchExporter()
    result = exporter.export([], fmt="csv", study_id="empty")
    assert result.record_count == 0
    assert result.byte_size == 0


def test_export_json() -> None:
    """Retain the study identifier and every JSON record."""
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="json", study_id="study-002")
    assert result.format == "json"
    assert result.record_count == 3
    assert result.filename == "study-002.json"
    payload = json.loads(result.content.decode("utf-8"))
    assert payload["study_id"] == "study-002"
    assert len(payload["data"]) == 3


def test_export_metric_filter() -> None:
    """Count only the records for the requested metric."""
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="csv", metric="evs_avg")
    assert result.record_count == 2


def test_hdf5_export_falls_back_to_json_when_dependency_is_absent(tmp_path: Path) -> None:
    """Verify the advertised alternative and its complete payload without h5py."""
    check_installation(tmp_path, "absent", __file__, driver="h5py")


def _hdf5_records() -> list[dict[str, Any]]:
    return [
        {"id": "d1", "metric": "evs", "value": 0.72, "label": "good"},
        {"id": "d2", "metric": "evs", "value": 0.85, "label": "great"},
        {"id": "d3", "metric": "hrv", "value": 42.0, "label": None},
    ]


def test_export_hdf5_with_h5py() -> None:
    """Real HDF5 write — numeric + string datasets."""
    import h5py

    exporter = ResearchExporter()
    result = exporter.export(_hdf5_records(), fmt="hdf5", study_id="study_h5")

    assert result.format == "hdf5"
    assert result.record_count == 3
    assert result.byte_size > 0
    assert result.filename == "study_h5.h5"
    with h5py.File(io.BytesIO(result.content), "r") as hdf5_file:
        group = hdf5_file["study_h5"]
        assert int(group.attrs["record_count"]) == 3
        assert group["value"][:].tolist() == [0.72, 0.85, 42.0]
        assert group["label"].asstr()[:].tolist() == ["good", "great", ""]


def test_export_hdf5_empty_with_h5py() -> None:
    """An empty export remains a valid HDF5 file with an empty study group."""
    import h5py

    exporter = ResearchExporter()
    result = exporter.export([], fmt="hdf5", study_id="empty_h5")

    assert result.format == "hdf5"
    assert result.record_count == 0
    assert result.filename == "empty_h5.h5"
    with h5py.File(io.BytesIO(result.content), "r") as hdf5_file:
        assert int(hdf5_file["empty_h5"].attrs["record_count"]) == 0
        assert list(hdf5_file["empty_h5"].keys()) == []


def test_export_hdf5_string_columns_with_h5py() -> None:
    """All-string columns exercise the h5py string-dtype dataset branch."""
    import h5py

    exporter = ResearchExporter()
    records = [{"name": "Alice", "group": "A"}, {"name": "Bob", "group": "B"}]
    result = exporter.export(records, fmt="hdf5", study_id="strings")

    assert result.format == "hdf5"
    assert result.record_count == 2
    with h5py.File(io.BytesIO(result.content), "r") as hdf5_file:
        assert hdf5_file["strings/name"].asstr()[:].tolist() == ["Alice", "Bob"]
        assert hdf5_file["strings/group"].asstr()[:].tolist() == ["A", "B"]


def test_export_hdf5_none_values_numeric_with_h5py() -> None:
    """None entries in a numeric column are substituted with NaN."""
    import h5py

    exporter = ResearchExporter()
    records = [{"x": 1.0, "y": None}, {"x": None, "y": 3.0}]
    result = exporter.export(records, fmt="hdf5", study_id="nulls")

    assert result.format == "hdf5"
    assert result.record_count == 2
    with h5py.File(io.BytesIO(result.content), "r") as hdf5_file:
        assert hdf5_file["nulls/x"][0] == 1.0
        assert math.isnan(float(hdf5_file["nulls/x"][1]))
        assert math.isnan(float(hdf5_file["nulls/y"][0]))
        assert hdf5_file["nulls/y"][1] == 3.0


def test_available_formats_reports_real_hdf5_when_dependency_is_installed() -> None:
    """The real optional runtime advertises the binary HDF5 format."""
    exporter = ResearchExporter()

    assert exporter.available_formats() == ["csv", "json", "hdf5"]


if __name__ == "__main__":
    absent_package_folder("h5py")
    exporter = ResearchExporter()
    assert exporter.available_formats() == ["csv", "json", "hdf5_fallback"]
    records = _sample_records()
    result = exporter.export(records, fmt="hdf5", study_id="study-003")
    assert result.format == "hdf5_fallback"
    assert result.record_count == 3
    assert result.filename == "study-003.h5.json"
    assert result.byte_size == len(result.content)
    assert json.loads(result.content.decode("utf-8")) == {
        "study_id": "study-003",
        "record_count": 3,
        "data": _sample_records(),
    }
    assert result.content == exporter.export(records, fmt="json", study_id="study-003").content
