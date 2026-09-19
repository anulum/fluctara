# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Metric Registry and Trend Rule Tests
"""Tests for the predictive metric registry and the shared trend, forecast and risk rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fluctara.predictive.metrics import (
    METRICS,
    MetricDirection,
    metric_catalogue,
    metric_definition,
)
from fluctara.predictive.trends import (
    FORECAST_METHOD,
    RISK_BASIS,
    TrendDirection,
    classify_trend,
    fitted_change_pct,
    forecast_summary,
    least_squares_line,
    risk_from_trends,
    trend_summary,
)


def _readings(values: list[float], start: datetime, step: timedelta) -> list[dict[str, Any]]:
    """Return readings of ``values`` recorded ``step`` apart from ``start``."""
    return [
        {"value": value, "recorded_at": (start + step * i).isoformat()}
        for i, value in enumerate(values)
    ]


START = datetime(2026, 9, 1, 8, 0, tzinfo=UTC)


class TestRegistry:
    """The registered metrics and their wire records."""

    def test_catalogue_lists_every_metric_with_unit_and_direction(self) -> None:
        """Every registered metric appears once with its unit and direction."""
        catalogue = metric_catalogue()
        assert [record["id"] for record in catalogue] == list(METRICS)
        assert {record["id"]: record["unit"] for record in catalogue}["hrv_rmssd"] == "ms"
        directions = {record["id"]: record["direction"] for record in catalogue}
        assert directions["stress_index"] == "lower_is_better"
        assert directions["sleep_score"] == "higher_is_better"
        assert directions["session_duration"] == "neutral"

    def test_directions_follow_the_continuous_monitor(self) -> None:
        """Heart rate and stress improve downwards, HRV and coherence upwards."""
        assert METRICS["heart_rate"].direction is MetricDirection.LOWER_IS_BETTER
        assert METRICS["heart_rate"].significant_change_pct == 3.0
        assert METRICS["hrv_coherence"].direction is MetricDirection.HIGHER_IS_BETTER

    @pytest.mark.parametrize("metric_id", ["hrv", "evs", "custom", ""])
    def test_unknown_metric_is_refused_with_the_known_ones(self, metric_id: str) -> None:
        """An unregistered identifier raises and names the registered ones."""
        with pytest.raises(ValueError, match=f"Unknown metric type: {metric_id}. Known: evs_score"):
            metric_definition(metric_id)


class TestLeastSquares:
    """The least-squares line and the fitted percentage change."""

    def test_line_through_exact_points(self) -> None:
        """Points on y = 2x + 1 give slope 2 and intercept 1."""
        assert least_squares_line([0.0, 1.0, 2.0, 3.0], [1.0, 3.0, 5.0, 7.0]) == (2.0, 1.0)

    def test_line_with_one_distinct_x_is_flat_at_the_mean(self) -> None:
        """Identical x values give slope 0 and the mean as intercept."""
        assert least_squares_line([5.0, 5.0], [2.0, 4.0]) == (0.0, 3.0)

    def test_fitted_change_is_a_percentage_of_the_mean(self) -> None:
        """100 then 110 change by 10 around a mean of 105."""
        assert fitted_change_pct([100.0, 110.0]) == pytest.approx(10.0 / 105.0 * 100.0)

    @pytest.mark.parametrize("values", [[], [50.0], [-1.0, 1.0], [0.0, 0.0]])
    def test_no_percentage_without_two_values_or_with_a_zero_mean(
        self, values: list[float]
    ) -> None:
        """Fewer than two values or a zero mean give no percentage."""
        assert fitted_change_pct(values) is None


class TestClassifyTrend:
    """Direction-aware wording of a fitted change."""

    @pytest.mark.parametrize(
        ("metric_id", "values", "expected"),
        [
            ("hrv_rmssd", [40.0, 44.0, 48.0], TrendDirection.IMPROVING),
            ("hrv_rmssd", [48.0, 44.0, 40.0], TrendDirection.DECLINING),
            ("stress_index", [40.0, 50.0, 60.0], TrendDirection.DECLINING),
            ("stress_index", [60.0, 50.0, 40.0], TrendDirection.IMPROVING),
            ("pain_level", [6.0, 4.0, 2.0], TrendDirection.IMPROVING),
            ("session_duration", [600.0, 700.0], TrendDirection.RISING),
            ("session_duration", [700.0, 600.0], TrendDirection.FALLING),
            ("sleep_score", [80.0, 81.0, 82.0], TrendDirection.STABLE),
            ("heart_rate", [100.0, 104.0], TrendDirection.DECLINING),
            ("heart_rate", [100.0, 102.9], TrendDirection.STABLE),
            ("pain_level", [-1.0, 1.0], TrendDirection.DECLINING),
            ("mood_score", [0.0, 0.0, 0.0], TrendDirection.STABLE),
            ("mood_score", [5.0], TrendDirection.STABLE),
        ],
    )
    def test_wording(self, metric_id: str, values: list[float], expected: TrendDirection) -> None:
        """Each series is worded by its metric's direction and significant change."""
        assert classify_trend(METRICS[metric_id], values) is expected

    def test_threshold_is_inclusive(self) -> None:
        """A fitted change of exactly the significant percentage is a trend."""
        values = [95.0, 100.0, 105.0]
        assert fitted_change_pct(values) == pytest.approx(10.0)
        assert (
            classify_trend(METRICS["sleep_score"], [97.5, 100.0, 102.5]) is TrendDirection.IMPROVING
        )


class TestTrendSummary:
    """Trend summaries over a window of readings."""

    def test_summary_uses_the_last_window_readings(self) -> None:
        """Only the last ``window`` values are fitted and counted."""
        summary = trend_summary(METRICS["hrv_rmssd"], [90.0, 10.0, 40.0, 44.0, 48.0], window=3)
        assert summary == {
            "metric_type": "hrv_rmssd",
            "direction": "higher_is_better",
            "trend": "improving",
            "slope": 4.0,
            "change_pct": 18.18,
            "sample_size": 3,
        }

    def test_summary_of_one_reading(self) -> None:
        """One reading has no slope, no percentage and a stable trend."""
        summary = trend_summary(METRICS["stress_index"], [50.0])
        assert summary["slope"] == 0.0
        assert summary["change_pct"] is None
        assert summary["trend"] == "stable"
        assert summary["sample_size"] == 1


class TestForecast:
    """Per-day linear extrapolation over recorded time."""

    def test_daily_readings_extrapolate_per_day(self) -> None:
        """Readings rising 2 per day predict the next days on the same line."""
        readings = _readings([50.0, 52.0, 54.0, 56.0], START, timedelta(days=1))
        forecast = forecast_summary(METRICS["sleep_score"], readings, horizon_days=3)
        assert forecast["predicted_values"] == [58.0, 60.0, 62.0]
        assert forecast["slope_per_day"] == 2.0
        assert forecast["trend"] == "improving"
        assert forecast["samples_used"] == 4
        assert forecast["span_days"] == 3.0
        assert forecast["forecast_from"] == (START + timedelta(days=3)).isoformat()
        assert forecast["method"] == FORECAST_METHOD
        assert forecast["direction"] == "higher_is_better"

    def test_twice_daily_readings_are_placed_by_time_not_by_index(self) -> None:
        """Readings twelve hours apart rising 1 each predict 2 per day."""
        readings = _readings([10.0, 11.0, 12.0, 13.0], START, timedelta(hours=12))
        forecast = forecast_summary(METRICS["focus_score"], readings, horizon_days=2)
        assert forecast["slope_per_day"] == 2.0
        assert forecast["predicted_values"] == [15.0, 17.0]

    @pytest.mark.parametrize(
        ("values", "step"),
        [([50.0, 51.0], timedelta(days=1)), ([50.0, 51.0, 52.0], timedelta(hours=1))],
    )
    def test_too_few_readings_or_too_short_a_span_predict_nothing(
        self, values: list[float], step: timedelta
    ) -> None:
        """Two readings, or three within a few hours, give no predicted values."""
        forecast = forecast_summary(METRICS["mood_score"], _readings(values, START, step), 7)
        assert forecast["predicted_values"] == []
        assert forecast["trend"] == "stable"
        assert forecast["slope_per_day"] == 0.0
        assert forecast["forecast_from"] is None

    def test_unparsable_or_missing_times_are_left_out(self) -> None:
        """Readings without a usable time do not count towards the forecast."""
        readings: list[dict[str, Any]] = [
            {"value": 1.0, "recorded_at": "yesterday"},
            {"value": 2.0},
            *_readings([50.0, 52.0, 54.0], START, timedelta(days=1)),
        ]
        forecast = forecast_summary(METRICS["sleep_score"], readings, horizon_days=1)
        assert forecast["samples_used"] == 3
        assert forecast["predicted_values"] == [56.0]

    def test_no_readings(self) -> None:
        """Without readings the span is zero and nothing is predicted."""
        forecast = forecast_summary(METRICS["heart_rate"], [], horizon_days=1)
        assert forecast["span_days"] == 0.0
        assert forecast["predicted_values"] == []


def _trend(
    metric_id: str, trend: str, samples: int = 5, change: float | None = -12.5
) -> dict[str, Any]:
    """Return a trend summary record for the risk rule."""
    return {
        "metric_type": metric_id,
        "direction": METRICS[metric_id].direction.value,
        "trend": trend,
        "change_pct": change,
        "sample_size": samples,
    }


class TestRiskRule:
    """The trend-based risk rule."""

    def test_no_trends_is_low_with_the_basis(self) -> None:
        """Without assessable metrics the level is low and the basis is stated."""
        rule = risk_from_trends([])
        assert rule == {
            "overall_risk": "low",
            "factors": [],
            "declining_share": 0.0,
            "metrics_assessed": 0,
            "basis": RISK_BASIS,
        }
        assert "not a clinical risk assessment" in RISK_BASIS

    def test_stable_and_improving_metrics_add_no_risk(self) -> None:
        """Stable and improving trends are assessed but do not raise the level."""
        rule = risk_from_trends([_trend("hrv_rmssd", "stable"), _trend("sleep_score", "improving")])
        assert rule["overall_risk"] == "low"
        assert rule["metrics_assessed"] == 2

    def test_neutral_metrics_and_single_readings_are_not_assessed(self) -> None:
        """Neutral metrics and metrics with fewer than two readings are left out."""
        rule = risk_from_trends(
            [
                _trend("session_duration", "falling"),
                _trend("stress_index", "declining", samples=1),
                _trend("pain_level", "declining"),
            ]
        )
        assert rule["metrics_assessed"] == 1
        assert rule["overall_risk"] == "critical"
        assert rule["factors"] == [
            {
                "metric": "pain_level",
                "risk": "elevated",
                "detail": "declining by 12.5 % over 5 readings",
            }
        ]

    @pytest.mark.parametrize(
        ("declining", "total", "level"),
        [(0, 10, "low"), (2, 10, "low"), (3, 10, "moderate"), (5, 10, "high"), (8, 10, "critical")],
    )
    def test_levels_follow_the_share_of_declining_metrics(
        self, declining: int, total: int, level: str
    ) -> None:
        """Shares from 0.3, 0.5 and 0.8 raise the level to moderate, high and critical."""
        ids = list(METRICS)
        directional = [i for i in ids if METRICS[i].direction is not MetricDirection.NEUTRAL]
        trends = [
            _trend(directional[i % len(directional)], "declining" if i < declining else "stable")
            for i in range(total)
        ]
        rule = risk_from_trends(trends)
        assert rule["overall_risk"] == level
        assert rule["declining_share"] == round(declining / total, 3)

    def test_a_decline_without_a_percentage_is_described_by_its_readings(self) -> None:
        """A declining metric with a zero mean has no percentage in its factor."""
        rule = risk_from_trends([_trend("pain_level", "declining", samples=2, change=None)])
        assert rule["factors"][0]["detail"] == "declining over 2 readings"
