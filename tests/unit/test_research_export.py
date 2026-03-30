# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Research Export

from __future__ import annotations

from fluctara.research.export import ResearchExporter


def _sample_records():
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


def test_export_csv():
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="csv", study_id="study-001")
    assert result.format == "csv"
    assert result.record_count == 3
    assert result.byte_size > 0
    assert result.filename == "study-001.csv"
    text = result.content.decode("utf-8")
    assert "datapoint_id" in text
    assert "0.72" in text


def test_export_csv_empty():
    exporter = ResearchExporter()
    result = exporter.export([], fmt="csv", study_id="empty")
    assert result.record_count == 0
    assert result.byte_size == 0


def test_export_json():
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="json", study_id="study-002")
    assert result.format == "json"
    assert result.record_count == 3
    assert result.filename == "study-002.json"
    import json

    payload = json.loads(result.content.decode("utf-8"))
    assert payload["study_id"] == "study-002"
    assert len(payload["data"]) == 3


def test_export_metric_filter():
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="csv", metric="evs_avg")
    assert result.record_count == 2


def test_export_hdf5_or_fallback():
    exporter = ResearchExporter()
    result = exporter.export(_sample_records(), fmt="hdf5", study_id="study-003")
    assert result.format in ("hdf5", "hdf5_fallback")
    assert result.record_count == 3
    assert result.byte_size > 0


def test_available_formats():
    exporter = ResearchExporter()
    fmts = exporter.available_formats()
    assert "csv" in fmts
    assert "json" in fmts
    assert any(f.startswith("hdf5") for f in fmts)
