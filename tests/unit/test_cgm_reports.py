# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test CGM Reports
"""Tests for the CGM report builder (glucose summary, hourly profile, CSV export).

Covers ``summarize`` with the empty short-circuit, the full statistics
(mean/min/max, GMI, coefficient of variation and its zero-mean guard) and every
time-in-range band (below/in/above); ``hourly_profile`` bucketing by hour with
the skip of timestamps without a valid hour and the null empty hour; and ``export_csv`` for
the header-only empty case, populated rows, quoting and formula neutralisation.

This is the dedicated per-module test surface for
``devices/metabolic/cgm_reports.py`` — before this the engine had only
incidental coverage from test_spaceweather.py (which left the invalid-timestamp
branch uncovered). Relocated from the dissolved test_spaceweather_extended.py
bucket and extended to standalone 100%.
"""

from __future__ import annotations

import pytest

from fluctara.devices.metabolic.cgm_reports import (
    TARGET_HIGH,
    TARGET_LOW,
    CGMReportBuilder,
    GlucoseReading,
)


def _readings(values: list[float]) -> list[GlucoseReading]:
    return [GlucoseReading(v, f"2026-03-31T{h:02d}:00:00Z") for h, v in enumerate(values)]


class TestSummarize:
    """Glucose statistics over readings."""

    def test_empty_returns_none(self) -> None:
        """No readings give no summary."""
        assert CGMReportBuilder().summarize([]) is None

    def test_computes_statistics(self) -> None:
        """Mean, extremes, GMI, variation and period are computed."""
        eng = CGMReportBuilder()
        s = eng.summarize(_readings([100.0, 120.0, 140.0]))
        assert s is not None
        assert s.readings_count == 3
        assert s.mean_mg_dl == 120.0
        assert s.min_mg_dl == 100.0
        assert s.max_mg_dl == 140.0
        assert s.gmi == round(3.31 + 0.02392 * 120.0, 2)
        assert s.cv_pct > 0.0
        assert s.period_start.endswith("Z")

    def test_all_in_range(self) -> None:
        """Readings at both range limits count as in range."""
        s = CGMReportBuilder().summarize(_readings([TARGET_LOW, 100.0, TARGET_HIGH]))
        assert s is not None
        assert s.time_in_range_pct == 100.0
        assert s.time_below_pct == 0.0
        assert s.time_above_pct == 0.0

    def test_all_below_range(self) -> None:
        """Readings below 70 mg/dL count as below range."""
        s = CGMReportBuilder().summarize(_readings([60.0, 55.0, 50.0]))
        assert s is not None
        assert s.time_below_pct == 100.0
        assert s.time_in_range_pct == 0.0

    def test_all_above_range(self) -> None:
        """Readings above 180 mg/dL count as above range."""
        s = CGMReportBuilder().summarize(_readings([200.0, 220.0, 260.0]))
        assert s is not None
        assert s.time_above_pct == 100.0
        assert s.time_in_range_pct == 0.0

    def test_zero_mean_cv_is_zero(self) -> None:
        """A zero mean gives a zero coefficient of variation."""
        # All-zero readings drive the mean to 0, so the coefficient of variation
        # takes the guarded zero branch rather than dividing by zero.
        s = CGMReportBuilder().summarize(_readings([0.0, 0.0, 0.0]))
        assert s is not None
        assert s.mean_mg_dl == 0.0
        assert s.cv_pct == 0.0


class TestHourlyProfile:
    """Hourly averaging by the hour in the timestamp."""

    def test_buckets_by_hour_with_empty_hours_null(self) -> None:
        """Readings average within their hour; an hour without readings is None."""
        eng = CGMReportBuilder()
        readings = [
            GlucoseReading(100.0, "2026-03-31T08:00:00Z"),
            GlucoseReading(140.0, "2026-03-31T08:30:00Z"),
            GlucoseReading(90.0, "2026-03-31T20:00:00Z"),
        ]
        profile = eng.hourly_profile(readings)
        assert len(profile) == 24
        assert profile[8] == 120.0  # mean of the two 08:00 readings
        assert profile[20] == 90.0
        assert profile[0] is None  # no reading, no average

    @pytest.mark.parametrize(
        "timestamp",
        ["invalid_ts", "2026-03-31T24:00:00Z", "2026-03-31T99:00:00Z", "2026-03-31T²3:00", ""],
    )
    def test_skips_timestamps_without_a_valid_hour(self, timestamp: str) -> None:
        """A timestamp without an hour 00–23 is skipped instead of raising."""
        profile = CGMReportBuilder().hourly_profile([GlucoseReading(100.0, timestamp)])
        assert len(profile) == 24
        assert all(v is None for v in profile.values())


class TestExportCsv:
    """CSV export with quoting and formula neutralisation."""

    def test_empty_is_header_only(self) -> None:
        """No readings export only the header."""
        assert CGMReportBuilder().export_csv([]) == "timestamp,value_mg_dl,device"

    def test_text_cells_are_quoted_and_formulas_neutralised(self) -> None:
        """Commas are quoted and cells starting like a formula get an apostrophe."""
        csv_text = CGMReportBuilder().export_csv(
            [
                GlucoseReading(100.0, '=HYPERLINK("x")', device="a,b"),
                GlucoseReading(101.0, "2026-03-31T02:00:00Z", device="@SUM(1)"),
            ]
        )
        lines = csv_text.split("\n")
        assert lines[1] == '"\'=HYPERLINK(""x"")",100.0,"a,b"'
        assert lines[2] == "2026-03-31T02:00:00Z,101.0,'@SUM(1)"

    def test_with_readings_appends_rows(self) -> None:
        """Plain readings export one unquoted row each."""
        eng = CGMReportBuilder()
        csv = eng.export_csv(
            [
                GlucoseReading(100.0, "2026-03-31T01:00:00Z", device="dexcom"),
                GlucoseReading(120.0, "2026-03-31T02:00:00Z"),
            ]
        )
        lines = csv.split("\n")
        assert lines[0] == "timestamp,value_mg_dl,device"
        assert lines[1] == "2026-03-31T01:00:00Z,100.0,dexcom"
        assert lines[2] == "2026-03-31T02:00:00Z,120.0,unknown"
