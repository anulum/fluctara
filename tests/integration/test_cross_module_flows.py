# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-Module Integration Flows
"""Integration tests for cross-module flows: each verifies one module's output
feeds correctly into the next (discovery→recommendation, dose→washout,
polyvagal→protocol, sleep-debt→readiness, reproducibility→rotation, IAF→beat)."""

from __future__ import annotations

from datetime import datetime, timedelta


class TestDiscoveryToRecommendation:
    """Discovery Engine → actionable recommendations end-to-end."""

    def test_full_pipeline(self) -> None:
        from fluctara.intelligence.discovery import InsightMiner, SessionRecord

        de = InsightMiner()
        base = datetime(2026, 1, 1, 9, 0)

        # Generate 40 sessions with clear time-of-day pattern.
        # Need 4+ distinct hours with 2+ sessions each for circadian detection.
        # Morning hours get high EVS, evening hours get low EVS.
        hour_cycle = [8, 9, 20, 21]
        evs_by_hour = {8: 73.0, 9: 75.0, 20: 42.0, 21: 40.0}
        for i in range(40):
            hour = hour_cycle[i % 4]
            evs = evs_by_hour[hour]
            de.add_session(
                SessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    timestamp=base + timedelta(days=i, hours=hour - 9),
                    protocol_id="alpha_relax",
                    duration_s=1800,
                    evs_avg=evs,
                    evs_grade="B" if evs > 60 else "D",
                    beat_hz=10.0,
                    hour_of_day=hour,
                )
            )

        insights = de.discover_all(user_id="u1")
        assert len(insights) > 0

        # Should find circadian response
        tod = [i for i in insights if i.dimension == "circadian_response"]
        assert len(tod) > 0
        assert tod[0].actionable
        assert "9" in tod[0].recommendation


class TestDoseResponseToWashout:
    """Dose-response adds sessions → washout tracks decay."""

    def test_session_then_decay(self) -> None:
        from fluctara.intelligence.dose_response import DoseResponseModel
        from fluctara.intelligence.washout import WashoutTracker

        # Build up dose
        dr = DoseResponseModel()
        state = dr.add_session(70, 30)  # EVS=70, 30 min
        assert state.projected_peak_response_units > 0

        # Track washout from peak
        wt = WashoutTracker()
        wt.set_peak(state.projected_peak_response_units)
        wt.record_baseline(state.projected_peak_response_units * 0.8, 2.0)
        wt.record_baseline(state.projected_peak_response_units * 0.5, 6.0)
        wt.record_baseline(state.projected_peak_response_units * 0.3, 12.0)

        half_life = wt.estimate_half_life()
        assert half_life is not None
        assert half_life > 0

        remaining = wt.effect_remaining(24.0)
        assert remaining < state.projected_peak_response_units


class TestPolyvagalToProtocol:
    """Polyvagal classification → protocol recommendation chain."""

    def test_sympathetic_recommends_breathing(self) -> None:
        from fluctara.protocols.polyvagal import PolyvagalClassifier, PolyvagalState

        c = PolyvagalClassifier()
        result = c.classify(rmssd_ms=15.0, hf_power=0.05, respiratory_rate=20.0)
        assert result.state == PolyvagalState.SYMPATHETIC
        assert result.recommended_protocol == "coherence_breathing"

    def test_ventral_vagal_recommends_focus(self) -> None:
        from fluctara.protocols.polyvagal import PolyvagalClassifier, PolyvagalState

        c = PolyvagalClassifier()
        result = c.classify(rmssd_ms=50.0, hf_power=0.3, respiratory_rate=14.0)
        assert result.state == PolyvagalState.VENTRAL_VAGAL
        assert result.recommended_protocol == "focus"


class TestSleepDebtToSessionContext:
    """Sleep debt → session context readiness adjustment."""

    def test_sleep_debt_lowers_readiness(self) -> None:
        from fluctara.intelligence.session_context import SessionContext, compute_readiness_score

        # Well-rested user
        rested = compute_readiness_score(SessionContext(prior_sleep_quality=85, pre_hrv_rmssd=45))

        # Sleep-deprived user
        deprived = compute_readiness_score(SessionContext(prior_sleep_quality=20, pre_hrv_rmssd=15))

        assert rested > deprived


class TestReproducibilityToRotation:
    """Reproducibility coefficient → protocol rotation recommendation."""

    def test_consistent_user_no_rotation(self) -> None:
        from fluctara.intelligence.reproducibility import (
            compute_reproducibility,
            should_rotate_protocol,
        )

        scores = [68.0, 72.0, 70.0, 69.0, 71.0]
        assert compute_reproducibility(scores) > 0.8
        assert not should_rotate_protocol(scores)

    def test_inconsistent_user_rotation(self) -> None:
        from fluctara.intelligence.reproducibility import should_rotate_protocol

        scores = [20.0, 80.0, 15.0, 85.0, 25.0]
        assert should_rotate_protocol(scores)


class TestIAFToPersonalization:
    """IAF-relative targeting → personalized beat frequency."""

    def test_iaf_adjusts_protocol(self) -> None:
        from fluctara.personalization.profile_builder import ResonanceProfileBuilder, UserProfile

        pe = ResonanceProfileBuilder()

        # User with high IAF (12 Hz) doing focus
        high_iaf = pe.create_profile(UserProfile(iaf_hz=12.0), intent="focus")
        # User with low IAF (8 Hz) doing focus
        low_iaf = pe.create_profile(UserProfile(iaf_hz=8.0), intent="focus")

        assert high_iaf.beat_hz > low_iaf.beat_hz
        assert abs(high_iaf.beat_hz - 14.4) < 0.5  # 12 × 1.2
        assert abs(low_iaf.beat_hz - 9.6) < 0.5  # 8 × 1.2
