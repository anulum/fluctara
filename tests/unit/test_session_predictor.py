# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Session Predictor
"""Tests for the online session-outcome (EVS) predictor.

Covers default and experience-driven prediction, online gradient-descent weight
updates and confidence growth, grade assignment across the A–F range including
the low-EVS ``F`` floor, feature-importance and rationale population, and
``extract_features`` from history — the trend slope, the empty-history default,
timezone-aware/naive ``created_at`` mismatches in both directions, a datetime
(non-string) ``created_at``, and the unparseable-date fallback. CI runs this
same public predictor/update contract with and without the compiled engine.
The engine is pure in-memory learning with no external ML library.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from fluctara.intelligence.session_predictor import (
    SessionFeatures,
    SessionPredictor,
    _grade_from_evs,
)
from fluctara.platform import user_store_provider
from tests.account_clock import create_clock_account


class TestSessionPredictor:
    def test_default_prediction(self) -> None:
        pred = SessionPredictor()
        features = SessionFeatures()
        result = pred.predict(features)
        assert 0 <= result.predicted_evs <= 100
        assert result.predicted_grade in ("A", "B", "C", "D", "F")
        assert 0 < result.confidence <= 1.0

    def test_experienced_user_predicts_higher(self) -> None:
        pred = SessionPredictor()
        beginner = SessionFeatures(user_session_count=0, avg_prior_evs=40.0)
        veteran = SessionFeatures(user_session_count=50, avg_prior_evs=80.0)
        r1 = pred.predict(beginner)
        r2 = pred.predict(veteran)
        assert r2.predicted_evs > r1.predicted_evs

    def test_online_learning_updates_weights(self) -> None:
        pred = SessionPredictor()
        features = SessionFeatures(user_session_count=10, avg_prior_evs=60.0)
        w_before = pred.get_weights()["avg_prior_evs"]
        pred.update(features, actual_evs=90.0)  # Underpredicted
        w_after = pred.get_weights()["avg_prior_evs"]
        assert w_after != w_before  # Weight changed

    def test_multiple_updates_improve_fit(self) -> None:
        pred = SessionPredictor(learning_rate=0.05)
        features = SessionFeatures(user_session_count=20, avg_prior_evs=75.0, is_morning=True)
        # Teach it that morning sessions with good history → high EVS
        for _ in range(20):
            pred.update(features, actual_evs=85.0)
        result = pred.predict(features)
        assert result.predicted_evs > 70.0

    def test_grade_assignment(self) -> None:
        pred = SessionPredictor()
        high = SessionFeatures(avg_prior_evs=90.0, user_session_count=50, best_prior_evs=95.0)
        result = pred.predict(high)
        # With default weights, high avg/best EVS pushes prediction up
        assert result.predicted_evs > 45.0
        assert result.predicted_grade in ("A", "B", "C")

    def test_feature_importances_populated(self) -> None:
        pred = SessionPredictor()
        features = SessionFeatures(user_session_count=30, has_biometric_device=True)
        result = pred.predict(features)
        assert len(result.feature_importances) > 0

    def test_rationale_populated(self) -> None:
        pred = SessionPredictor()
        features = SessionFeatures(user_session_count=2)
        result = pred.predict(features)
        assert any("Limited history" in r for r in result.rationale)

    def test_extract_features_from_history(self) -> None:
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

    def test_extract_features_tz_aware_history_without_session_time(self) -> None:
        """Stored UTC instants and the default UTC clock share the same time scale."""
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

    def test_extract_features_naive_history_still_works(self) -> None:
        """Legacy timestamps without an offset still denote UTC."""
        now = datetime.now(UTC).replace(tzinfo=None)
        history = [
            {
                "protocol_id": "gamma",
                "evs_avg": 68.0,
                "created_at": (now - timedelta(days=2)).isoformat(),
            },
        ]
        features = SessionPredictor.extract_features(history, "gamma")
        assert 1.5 < features.days_since_last_session < 2.5

    def test_extract_features_aware_session_time_naive_history(self) -> None:
        """The elapsed interval is independent of the server location."""
        aware_now = datetime(2026, 1, 7, 12, tzinfo=UTC)
        naive_past = aware_now.replace(tzinfo=None) - timedelta(days=4)
        history = [
            {"protocol_id": "gamma", "evs_avg": 66.0, "created_at": naive_past.isoformat()},
        ]
        features = SessionPredictor.extract_features(history, "gamma", session_time=aware_now)
        assert features.days_since_last_session == 4.0

    def test_extract_features_invalid_created_at_falls_back(self) -> None:
        # An unparseable created_at must not crash — days_since defaults to 7.
        history = [{"protocol_id": "gamma", "evs_avg": 71.0, "created_at": "not-a-date"}]
        features = SessionPredictor.extract_features(history, "gamma")
        assert features.days_since_last_session == 7.0

    def test_confidence_increases_with_updates(self) -> None:
        pred = SessionPredictor()
        features = SessionFeatures(avg_prior_evs=60.0)
        c1 = pred.predict(features).confidence
        for _ in range(30):
            pred.update(features, actual_evs=65.0)
        c2 = pred.predict(features).confidence
        assert c2 > c1


class TestGradeFloorAndExtractEdges:
    """Cover the low-EVS ``F`` grade and the extract_features branch edges."""

    def test_grade_from_evs_boundaries(self) -> None:
        # The module helper encodes the A–F thresholds directly.
        assert _grade_from_evs(85.0) == "A"
        assert _grade_from_evs(65.0) == "B"
        assert _grade_from_evs(45.0) == "C"
        assert _grade_from_evs(25.0) == "D"
        assert _grade_from_evs(10.0) == "F"

    def test_downward_training_predicts_f_grade(self) -> None:
        # Training the model toward a floor outcome drags the prediction below the
        # D threshold, exercising the ``return "F"`` grade path through predict().
        pred = SessionPredictor(learning_rate=0.1)
        features = SessionFeatures(avg_prior_evs=10.0, user_session_count=5)
        for _ in range(80):
            pred.update(features, actual_evs=0.0)
        result = pred.predict(features)
        assert result.predicted_evs < 20.0
        assert result.predicted_grade == "F"

    def test_extract_features_empty_history_uses_defaults(self) -> None:
        # Empty history skips the days-since block (its default 7.0 stands) and
        # yields the neutral EVS defaults.
        features = SessionPredictor.extract_features([], "gamma")
        assert features.user_session_count == 0
        assert features.protocol_session_count == 0
        assert features.avg_prior_evs == 50.0
        assert features.best_prior_evs == 50.0
        assert features.days_since_last_session == 7.0

    def test_extract_features_datetime_created_at(self) -> None:
        # A created_at already stored as a datetime (not an ISO string) skips the
        # string-parse branch and is used directly for the elapsed span.
        now = datetime.now(UTC)
        history = [
            {
                "protocol_id": "gamma",
                "evs_avg": 64.0,
                "created_at": now - timedelta(days=5),
            },
        ]
        features = SessionPredictor.extract_features(history, "gamma", session_time=now)
        assert 4.5 < features.days_since_last_session < 5.5


def test_elapsed_time_and_local_predictor_hour() -> None:
    """A daylight-saving jump changes the hour of day but leaves the elapsed duration intact."""
    users = user_store_provider.get_user_store()
    owner = create_clock_account()
    eastern = ZoneInfo("America/New_York")
    history = [{"protocol_id": "p", "created_at": datetime(2026, 3, 7, 7, tzinfo=eastern)}]
    instant = datetime(2026, 3, 8, 7, tzinfo=eastern)
    for zone, hour in (("America/New_York", 7), ("Asia/Tokyo", 20)):
        users.update_preferences(owner, {"time_zone": zone})
        result = SessionPredictor.extract_features(history, "p", instant, user_id=owner)
        assert result.hour_of_day == hour
        assert result.is_morning == (hour == 7)
        assert result.is_evening == (hour == 20)
        assert result.days_since_last_session == pytest.approx(23 / 24)
    legacy = SessionPredictor.extract_features(
        history, "p", datetime(2026, 3, 8, 11), user_id=owner
    )
    assert legacy.hour_of_day == 20
    assert legacy.days_since_last_session == pytest.approx(23 / 24)
