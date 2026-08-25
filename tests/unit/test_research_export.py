# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Research Export

from __future__ import annotations

import io
import json
import math
from importlib.util import find_spec
from typing import Any

import pytest

from fluctara.research.export import ResearchExporter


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
    exporter = ResearchExporter()
    result = exporter.export([], fmt="csv", study_id="empty")
    assert result.record_count == 0
    assert result.byte_size == 0


def test_export_json() -> None:
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="json", study_id="study-002")
    assert result.format == "json"
    assert result.record_count == 3
    assert result.filename == "study-002.json"
    payload = json.loads(result.content.decode("utf-8"))
    assert payload["study_id"] == "study-002"
    assert len(payload["data"]) == 3


def test_export_metric_filter() -> None:
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="csv", metric="evs_avg")
    assert result.record_count == 2


@pytest.mark.skipif(find_spec("h5py") is not None, reason="requires the real Python-only runtime")
def test_hdf5_export_falls_back_to_json_when_dependency_is_absent() -> None:
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="hdf5", study_id="study-003")

    assert result.format == "hdf5_fallback"
    assert result.record_count == 3
    assert result.filename == "study-003.h5.json"
    payload = json.loads(result.content.decode("utf-8"))
    assert payload["study_id"] == "study-003"
    assert payload["record_count"] == 3


@pytest.mark.skipif(find_spec("h5py") is not None, reason="requires the real Python-only runtime")
def test_available_formats_reports_hdf5_fallback_when_dependency_is_absent() -> None:
    exporter = ResearchExporter()
    fmts = exporter.available_formats()

    assert fmts == ["csv", "json", "hdf5_fallback"]


# ---------------------------------------------------------------------------
# HDF5 real path + h5py-absent fallback (dedicated coverage for _to_hdf5 /
# _to_hdf5_fallback / available_formats). Relocated from the coverage bucket.
# ---------------------------------------------------------------------------


def _hdf5_records() -> list[dict[str, Any]]:
    return [
        {"id": "d1", "metric": "evs", "value": 0.72, "label": "good"},
        {"id": "d2", "metric": "evs", "value": 0.85, "label": "great"},
        {"id": "d3", "metric": "hrv", "value": 42.0, "label": None},
    ]


def test_export_hdf5_with_h5py() -> None:
    """Real HDF5 write when h5py is installed — numeric + string datasets."""
    h5py = pytest.importorskip("h5py")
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
    h5py = pytest.importorskip("h5py")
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
    h5py = pytest.importorskip("h5py")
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
    h5py = pytest.importorskip("h5py")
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
    pytest.importorskip("h5py")
    exporter = ResearchExporter()

    assert exporter.available_formats() == ["csv", "json", "hdf5"]
