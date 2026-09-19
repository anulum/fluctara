# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cgm Reports
"""CGM summaries, hourly glucose profiles and CSV export from supplied readings.

Nothing here reads a sensor: every function works on the readings it is given.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass


@dataclass
class GlucoseReading:
    """One glucose value with its timestamp and source label."""

    value_mg_dl: float
    timestamp: str
    device: str = "unknown"


@dataclass
class CGMSummary:
    """Glucose statistics over a set of readings."""

    readings_count: int
    mean_mg_dl: float
    min_mg_dl: float
    max_mg_dl: float
    time_in_range_pct: float
    time_below_pct: float
    time_above_pct: float
    gmi: float
    cv_pct: float
    period_start: str
    period_end: str


@dataclass
class GlucoseVisualization:
    """Hourly averages, daily ranges and AGP percentiles for charting."""

    hourly_averages: dict[int, float]
    daily_range: list[tuple[str, float, float]]
    agp_percentiles: dict[str, list[float]]


TARGET_LOW = 70.0
TARGET_HIGH = 180.0
URGENT_LOW = 54.0
URGENT_HIGH = 250.0


class CGMReportBuilder:
    """Builds CGM summaries, hourly glucose profiles and CSV exports."""

    def summarize(self, readings: list[GlucoseReading]) -> CGMSummary | None:
        """Summarise readings, or return ``None`` for none.

        The period runs from the first to the last reading as given.
        """
        if not readings:
            return None
        values = [r.value_mg_dl for r in readings]
        n = len(values)
        mean = sum(values) / n
        variance = sum((v - mean) ** 2 for v in values) / n
        sd = variance**0.5
        cv = (sd / mean * 100) if mean > 0 else 0.0

        in_range = sum(1 for v in values if TARGET_LOW <= v <= TARGET_HIGH)
        below = sum(1 for v in values if v < TARGET_LOW)
        above = sum(1 for v in values if v > TARGET_HIGH)

        gmi = 3.31 + 0.02392 * mean

        return CGMSummary(
            readings_count=n,
            mean_mg_dl=round(mean, 1),
            min_mg_dl=round(min(values), 1),
            max_mg_dl=round(max(values), 1),
            time_in_range_pct=round(in_range / n * 100, 1),
            time_below_pct=round(below / n * 100, 1),
            time_above_pct=round(above / n * 100, 1),
            gmi=round(gmi, 2),
            cv_pct=round(cv, 1),
            period_start=readings[0].timestamp,
            period_end=readings[-1].timestamp,
        )

    def hourly_profile(self, readings: list[GlucoseReading]) -> dict[int, float | None]:
        """Average readings by the hour in their ISO timestamp.

        An hour without readings is ``None``, not zero. A reading whose timestamp has no
        hour 00–23 at characters 11–12 is skipped.
        """
        buckets: dict[int, list[float]] = {h: [] for h in range(24)}
        for r in readings:
            hour_text = r.timestamp[11:13]
            if (
                len(hour_text) == 2
                and hour_text.isascii()
                and hour_text.isdigit()
                and int(hour_text) < 24
            ):
                buckets[int(hour_text)].append(r.value_mg_dl)
        return {h: round(sum(vals) / len(vals), 1) if vals else None for h, vals in buckets.items()}

    def export_csv(self, readings: list[GlucoseReading]) -> str:
        """Write readings as CSV with quoting, neutralising cells a spreadsheet would run."""
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["timestamp", "value_mg_dl", "device"])
        for r in readings:
            writer.writerow([_csv_text(r.timestamp), r.value_mg_dl, _csv_text(r.device)])
        return out.getvalue().rstrip("\n")


def _csv_text(value: str) -> str:
    """Prefix a text cell that a spreadsheet would treat as a formula with an apostrophe."""
    return f"'{value}" if value[:1] in {"=", "+", "-", "@", "\t", "\r"} else value
