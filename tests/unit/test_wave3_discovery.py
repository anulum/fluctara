# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for Wave 3: Discovery Engine, Session Context, Heart-Brain Coherence."""

from __future__ import annotations

import math
from datetime import datetime, timedelta


class TestDiscoveryEngine:
    def _make_sessions(self, n=20, user="u1"):
        from fluctara.intelligence.discovery import SessionRecord
        base = datetime(2026, 1, 1, 9, 0)
        return [
            SessionRecord(
                session_id=f"s{i}",
                user_id=user,
                timestamp=base + timedelta(days=i * 2, hours=(i % 8)),
                protocol_id="alpha_relax",
                duration_s=1800,
                evs_avg=50 + i * 1.5 + (i % 3) * 2,
                evs_grade="B",
                beat_hz=10.0,
                pre_hrv_rmssd=30 + i * 0.5,
                hour_of_day=(9 + i) % 24,
            )
            for i in range(n)
        ]

    def test_insufficient_data(self):
        from fluctara.intelligence.discovery import DiscoveryEngine, SessionRecord
        de = DiscoveryEngine()
        de.add_sessions(self._make_sessions(5))
        insights = de.discover_all(user_id="u1")
        assert len(insights) == 1
        assert insights[0].dimension == "insufficient_data"

    def test_discovers_patterns(self):
        from fluctara.intelligence.discovery import DiscoveryEngine
        de = DiscoveryEngine()
        de.add_sessions(self._make_sessions(30))
        insights = de.discover_all(user_id="u1")
        assert len(insights) > 0

    def test_sorted_by_effect_size(self):
        from fluctara.intelligence.discovery import DiscoveryEngine
        de = DiscoveryEngine()
        de.add_sessions(self._make_sessions(30))
        insights = de.discover_all(user_id="u1")
        if len(insights) > 1:
            for i in range(len(insights) - 1):
                assert abs(insights[i].effect_size) >= abs(insights[i + 1].effect_size)

    def test_time_of_day_detection(self):
        from fluctara.intelligence.discovery import DiscoveryEngine, SessionRecord
        de = DiscoveryEngine()
        base = datetime(2026, 1, 1)
        sessions = []
        for i in range(30):
            hour = 9 if i % 2 == 0 else 21
            evs = 75 if hour == 9 else 45  # morning is better
            sessions.append(SessionRecord(
                session_id=f"s{i}", user_id="u1",
                timestamp=base + timedelta(days=i, hours=hour),
                protocol_id="p1", duration_s=1800,
                evs_avg=evs, evs_grade="B",
                hour_of_day=hour,
            ))
        de.add_sessions(sessions)
        insights = de.discover_all(user_id="u1")
        tod = [i for i in insights if i.dimension == "circadian_response"]
        assert len(tod) > 0
        assert tod[0].data["best_hour"] == 9

    def test_frequency_response(self):
        from fluctara.intelligence.discovery import DiscoveryEngine, SessionRecord
        de = DiscoveryEngine()
        base = datetime(2026, 1, 1)
        sessions = []
        for i in range(30):
            hz = 10 if i < 15 else 20
            evs = 70 if hz == 10 else 40
            sessions.append(SessionRecord(
                session_id=f"s{i}", user_id="u1",
                timestamp=base + timedelta(hours=i * 4),
                protocol_id="p1", duration_s=1800,
                evs_avg=evs, evs_grade="B",
                beat_hz=hz, hour_of_day=12,
            ))
        de.add_sessions(sessions)
        insights = de.discover_all(user_id="u1")
        freq = [i for i in insights if i.dimension == "frequency_response"]
        assert len(freq) > 0
        assert freq[0].data["best_band"] == "alpha"


class TestSessionContext:
    def test_readiness_score_bounded(self):
        from fluctara.intelligence.session_context import SessionContext, compute_readiness_score
        ctx = SessionContext()
        score = compute_readiness_score(ctx)
        assert 0 <= score <= 100

    def test_good_conditions_high_score(self):
        from fluctara.intelligence.session_context import SessionContext, compute_readiness_score
        ctx = SessionContext(
            prior_sleep_quality=90,
            pre_hrv_rmssd=50,
            chronotype_alignment=1.0,
            estimated_stress=0.1,
            days_since_last_session=1.5,
            total_session_count=30,
        )
        assert compute_readiness_score(ctx) > 60

    def test_poor_conditions_low_score(self):
        from fluctara.intelligence.session_context import SessionContext, compute_readiness_score
        ctx = SessionContext(
            prior_sleep_quality=20,
            pre_hrv_rmssd=10,
            chronotype_alignment=0.2,
            estimated_stress=0.9,
            days_since_last_session=0.1,
            total_session_count=1,
        )
        assert compute_readiness_score(ctx) < 40

    def test_recommendation(self):
        from fluctara.intelligence.session_context import readiness_recommendation
        assert "Excellent" in readiness_recommendation(85)
        assert "Not recommended" in readiness_recommendation(15)
