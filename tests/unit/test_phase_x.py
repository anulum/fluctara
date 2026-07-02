# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Phase X
"""Phase X tests: session predictor, correlation engine, sensor fusion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fluctara.intelligence.correlation import CorrelationEngine, pearson_r
from fluctara.intelligence.sensor_fusion import (
    SensorReading,
    SignatureAggregator,
)
from fluctara.intelligence.session_predictor import (
    SessionFeatures,
    SessionPredictor,
)

# --- Session Predictor ---


class TestSessionPredictor:
    def test_default_prediction(self):
        pred = SessionPredictor()
        features = SessionFeatures()
        result = pred.predict(features)
        assert 0 <= result.predicted_evs <= 100
        assert result.predicted_grade in ("A", "B", "C", "D", "F")
        assert 0 < result.confidence <= 1.0

    def test_experienced_user_predicts_higher(self):
        pred = SessionPredictor()
        beginner = SessionFeatures(user_session_count=0, avg_prior_evs=40.0)
        veteran = SessionFeatures(user_session_count=50, avg_prior_evs=80.0)
        r1 = pred.predict(beginner)
        r2 = pred.predict(veteran)
        assert r2.predicted_evs > r1.predicted_evs

    def test_online_learning_updates_weights(self):
        pred = SessionPredictor()
        features = SessionFeatures(user_session_count=10, avg_prior_evs=60.0)
        w_before = pred.get_weights()["avg_prior_evs"]
        pred.update(features, actual_evs=90.0)  # Underpredicted
        w_after = pred.get_weights()["avg_prior_evs"]
        assert w_after != w_before  # Weight changed

    def test_multiple_updates_improve_fit(self):
        pred = SessionPredictor(learning_rate=0.05)
        features = SessionFeatures(user_session_count=20, avg_prior_evs=75.0, is_morning=True)
        # Teach it that morning sessions with good history → high EVS
        for _ in range(20):
            pred.update(features, actual_evs=85.0)
        result = pred.predict(features)
        assert result.predicted_evs > 70.0

    def test_grade_assignment(self):
        pred = SessionPredictor()
        high = SessionFeatures(avg_prior_evs=90.0, user_session_count=50, best_prior_evs=95.0)
        result = pred.predict(high)
        # With default weights, high avg/best EVS pushes prediction up
        assert result.predicted_evs > 45.0
        assert result.predicted_grade in ("A", "B", "C")

    def test_feature_importances_populated(self):
        pred = SessionPredictor()
        features = SessionFeatures(user_session_count=30, has_biometric_device=True)
        result = pred.predict(features)
        assert len(result.feature_importances) > 0

    def test_rationale_populated(self):
        pred = SessionPredictor()
        features = SessionFeatures(user_session_count=2)
        result = pred.predict(features)
        assert any("Limited history" in r for r in result.rationale)

    def test_extract_features_from_history(self):
        now = datetime.now(UTC)
        history = [
            {
                "protocol_id": "gamma",
                "evs_avg": 70.0,
                "created_at": (now - timedelta(days=2)).isoformat(),
            },
            {
                "protocol_id": "gamma",
                "evs_avg": 75.0,
                "created_at": (now - timedelta(days=1)).isoformat(),
            },
            {"protocol_id": "relax", "evs_avg": 60.0, "created_at": now.isoformat()},
        ]
        features = SessionPredictor.extract_features(history, "gamma", session_time=now)
        assert features.user_session_count == 3
        assert features.protocol_session_count == 2
        assert features.avg_prior_evs > 60.0
        assert features.days_since_last_session < 1.0

    def test_extract_features_tz_aware_history_without_session_time(self):
        # The app persists created_at as timezone-aware UTC while the default
        # session_time is naive local (datetime.now()). Subtracting the two used
        # to raise TypeError; the elapsed-days computation must now tolerate it.
        now = datetime.now(UTC)
        history = [
            {
                "protocol_id": "gamma",
                "evs_avg": 70.0,
                "created_at": (now - timedelta(days=3)).isoformat(),
            },
            {"protocol_id": "gamma", "evs_avg": 72.0, "created_at": now.isoformat()},
        ]
        features = SessionPredictor.extract_features(history, "gamma")
        # ~0 days since the last (most-recent) session, and well under a day.
        assert 0.0 <= features.days_since_last_session < 1.0

    def test_extract_features_naive_history_still_works(self):
        # A naive created_at with the default naive session_time must also work.
        now = datetime.now()  # noqa: DTZ005 — deliberately naive to mirror callers
        history = [
            {
                "protocol_id": "gamma",
                "evs_avg": 68.0,
                "created_at": (now - timedelta(days=2)).isoformat(),
            },
        ]
        features = SessionPredictor.extract_features(history, "gamma")
        assert 1.5 < features.days_since_last_session < 2.5

    def test_extract_features_aware_session_time_naive_history(self):
        # Mirror mismatch: aware session_time, naive stored created_at. The naive
        # side is coerced so the subtraction still resolves to a real span.
        aware_now = datetime.now(UTC)
        naive_past = datetime.now().replace(microsecond=0) - timedelta(days=4)  # noqa: DTZ005
        history = [
            {"protocol_id": "gamma", "evs_avg": 66.0, "created_at": naive_past.isoformat()},
        ]
        features = SessionPredictor.extract_features(history, "gamma", session_time=aware_now)
        assert 3.5 < features.days_since_last_session < 4.5

    def test_extract_features_invalid_created_at_falls_back(self):
        # An unparseable created_at must not crash — days_since defaults to 7.
        history = [{"protocol_id": "gamma", "evs_avg": 71.0, "created_at": "not-a-date"}]
        features = SessionPredictor.extract_features(history, "gamma")
        assert features.days_since_last_session == 7.0

    def test_confidence_increases_with_updates(self):
        pred = SessionPredictor()
        features = SessionFeatures(avg_prior_evs=60.0)
        c1 = pred.predict(features).confidence
        for _ in range(30):
            pred.update(features, actual_evs=65.0)
        c2 = pred.predict(features).confidence
        assert c2 > c1


# --- Correlation Engine ---


class TestPearsonR:
    def test_perfect_positive(self):
        assert abs(pearson_r([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]) - 1.0) < 0.001

    def test_perfect_negative(self):
        assert abs(pearson_r([1, 2, 3, 4, 5], [10, 8, 6, 4, 2]) - (-1.0)) < 0.001

    def test_no_correlation(self):
        r = pearson_r([1, 2, 3, 4, 5], [5, 1, 4, 2, 3])
        assert abs(r) < 0.5

    def test_insufficient_data(self):
        assert pearson_r([1], [2]) == 0.0
        assert pearson_r([], []) == 0.0


class TestCorrelationEngine:
    def test_compute_matrix(self):
        eng = CorrelationEngine()
        eng.add_data("u1", "mood", [3, 4, 5, 6, 7, 8, 7, 6])
        eng.add_data("u1", "sleep", [5, 6, 7, 7, 8, 8, 7, 6])
        eng.add_data("u1", "stress", [8, 7, 6, 5, 4, 3, 4, 5])

        matrix = eng.compute_matrix("u1")
        assert len(matrix) == 3  # 3 pairs from 3 metrics
        # mood and sleep should correlate positively
        ms = next(c for c in matrix if set([c.metric_a, c.metric_b]) == {"mood", "sleep"})
        assert ms.r > 0.5
        # mood and stress should correlate negatively
        mst = next(c for c in matrix if set([c.metric_a, c.metric_b]) == {"mood", "stress"})
        assert mst.r < -0.5

    def test_lagged_correlation(self):
        eng = CorrelationEngine(max_lag_days=3)
        # sleep leads mood by 1 day
        eng.add_data("u1", "sleep", [4, 5, 7, 8, 7, 6, 5, 4, 6, 7])
        eng.add_data("u1", "mood", [5, 4, 5, 7, 8, 7, 6, 5, 4, 6])
        lagged = eng.compute_lagged("u1", "sleep", "mood")
        assert len(lagged) > 0
        # Best lag should be around 1 (sleep leads mood)
        best = eng.find_best_lag("u1", "sleep", "mood")
        assert best is not None
        assert abs(best.r) > 0.3

    def test_generate_insights(self):
        eng = CorrelationEngine()
        eng.add_data("u1", "hrv", [30, 35, 40, 45, 50, 48, 46, 44])
        eng.add_data("u1", "stress", [70, 65, 60, 55, 50, 52, 54, 56])
        insights = eng.generate_insights("u1", min_r=0.3)
        assert len(insights) >= 1
        assert any("inversely" in i.summary or "opposite" in i.summary for i in insights)

    def test_empty_data(self):
        eng = CorrelationEngine()
        assert eng.compute_matrix("unknown") == []

    def test_single_metric(self):
        eng = CorrelationEngine()
        eng.add_data("u1", "mood", [1, 2, 3])
        assert eng.compute_matrix("u1") == []  # Need at least 2 metrics


# --- Sensor Fusion ---


class TestSignatureAggregator:
    def test_single_reading(self):
        agg = SignatureAggregator()
        readings = [SensorReading("polar", "heart_rate", 72.0)]
        fused = agg.fuse(readings)
        assert len(fused) == 1
        assert fused[0].value == 72.0
        assert fused[0].confidence == 0.95  # Polar's prior

    def test_two_devices_agree(self):
        agg = SignatureAggregator()
        readings = [
            SensorReading("polar", "heart_rate", 72.0),
            SensorReading("apple_watch", "heart_rate", 73.0),
        ]
        fused = agg.fuse(readings)
        assert len(fused) == 1
        f = fused[0]
        assert 72.0 <= f.value <= 73.0
        assert f.source_count == 2
        assert f.device_agreement > 0.9

    def test_outlier_rejected(self):
        agg = SignatureAggregator(outlier_z=1.5)
        readings = [
            SensorReading("polar", "heart_rate", 72.0),
            SensorReading("apple_watch", "heart_rate", 73.0),
            SensorReading("garmin", "heart_rate", 71.0),
            SensorReading("fitbit", "heart_rate", 200.0),  # Extreme outlier
        ]
        fused = agg.fuse(readings)
        f = fused[0]
        assert f.outliers_rejected >= 1
        assert f.value < 80.0  # Outlier not dragging up the mean

    def test_multiple_metrics(self):
        agg = SignatureAggregator()
        readings = [
            SensorReading("polar", "heart_rate", 72.0),
            SensorReading("polar", "hrv_rmssd", 45.0),
            SensorReading("apple_watch", "heart_rate", 74.0),
        ]
        fused = agg.fuse(readings)
        assert len(fused) == 2
        metrics = {f.metric for f in fused}
        assert metrics == {"heart_rate", "hrv_rmssd"}

    def test_device_confidence_lookup(self):
        agg = SignatureAggregator()
        assert agg.device_confidence("polar") == 0.95
        assert agg.device_confidence("unknown_device") == 0.50

    def test_higher_confidence_device_weighted_more(self):
        agg = SignatureAggregator()
        # Polar (0.95) says 72, Fitbit (0.70) says 80
        readings = [
            SensorReading("polar", "heart_rate", 72.0),
            SensorReading("fitbit", "heart_rate", 80.0),
        ]
        fused = agg.fuse(readings)
        # Should be closer to 72 (polar) than 80 (fitbit)
        assert fused[0].value < 76.0

    def test_multi_device_bonus(self):
        agg = SignatureAggregator()
        # Use lower-confidence devices so the multi-device bonus is visible
        single = agg.fuse([SensorReading("fitbit", "hr", 72.0)])
        multi = agg.fuse(
            [
                SensorReading("fitbit", "hr", 72.0),
                SensorReading("garmin", "hr", 73.0),
                SensorReading("samsung", "hr", 72.0),
            ]
        )
        # More devices → higher aggregate confidence
        assert multi[0].confidence > single[0].confidence

    def test_empty_readings(self):
        agg = SignatureAggregator()
        fused = agg.fuse([])
        assert fused == []
