# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Unprecedented Features
"""Tests for unprecedented features added 2026-03-29."""

from __future__ import annotations

# --- FrequencyController tests ---


class TestFrequencyController:
    def test_initial_state(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0)
        assert fc.current_beat_hz == 10.0
        assert len(fc.history) == 0

    def test_update_returns_adjustment(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        adj = fc.update(0.3)  # low coherence
        assert adj is not None
        assert adj.coherence == 0.3
        assert adj.new_beat_hz != 10.0

    def test_low_coherence_reduces_frequency(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, target_coherence=0.6, min_interval_s=0.0)
        fc.update(0.2)  # very low coherence → should reduce freq
        assert fc.current_beat_hz < 10.0, f"expected < 10, got {fc.current_beat_hz}"

    def test_high_coherence_increases_frequency(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, target_coherence=0.6, min_interval_s=0.0)
        fc.update(0.9)  # high coherence → should increase or maintain
        assert fc.current_beat_hz >= 10.0, f"expected >= 10, got {fc.current_beat_hz}"

    def test_max_delta_clamp(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, max_delta_hz=2.0, min_interval_s=0.0)
        fc.update(0.0)  # extreme low coherence
        assert fc.current_beat_hz >= 8.0, "should not go below base - max_delta"
        assert fc.current_beat_hz <= 12.0, "should not go above base + max_delta"

    def test_min_interval_throttles(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=10.0)
        adj1 = fc.update(0.5)
        adj2 = fc.update(0.5)  # too soon
        assert adj1 is not None
        assert adj2 is None

    def test_beat_clamped_to_safe_band_low(self):
        # base + max negative delta would fall below the safe floor; the
        # cumulative beat (and the recorded adjustment) must stay >= MIN_BEAT_HZ.
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=1.0, max_delta_hz=5.0, min_interval_s=0.0)
        for _ in range(10):
            fc.update(0.0)  # drive the frequency down hard
        assert fc.current_beat_hz >= FrequencyController.MIN_BEAT_HZ
        assert fc.history[-1].new_beat_hz >= FrequencyController.MIN_BEAT_HZ

    def test_beat_clamped_to_safe_band_high(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=39.0, max_delta_hz=5.0, min_interval_s=0.0)
        for _ in range(10):
            fc.update(1.0)  # drive the frequency up
        assert fc.current_beat_hz <= FrequencyController.MAX_BEAT_HZ
        assert fc.history[-1].new_beat_hz <= FrequencyController.MAX_BEAT_HZ

    def test_history_tracked(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        fc.update(0.5)
        fc._last_update = 0  # reset timer
        fc.update(0.6)
        assert len(fc.history) == 2

    def test_reset(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        fc.update(0.3)
        fc.reset()
        assert fc.current_beat_hz == 10.0
        assert len(fc.history) == 0

    def test_apply_delta_records_external_rule_adjustment(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        adjustment = fc.apply_delta(3.25)
        assert adjustment.delta_hz == 3.25
        assert adjustment.new_beat_hz == 13.25
        assert fc.current_beat_hz == 13.25
        assert fc.history[-1] == adjustment

    def test_apply_delta_history_is_capped(self):
        from fluctara.closedloop.frequency_controller import FrequencyController

        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        for _ in range(201):
            fc.apply_delta(0.01)
        assert len(fc.history) == 200


# --- IAF-relative targeting tests ---


class TestIAFRelativeTargeting:
    def test_iaf_adjusts_beat(self):
        from fluctara.personalization.engine import PersonalizationEngine, UserProfile

        pe = PersonalizationEngine()
        user = UserProfile(iaf_hz=11.0)
        rp = pe.create_profile(user, intent="focus")
        # focus factor = 1.2, so beat = 11 * 1.2 = 13.2
        assert abs(rp.beat_hz - 13.2) < 0.5, f"expected ~13.2, got {rp.beat_hz}"

    def test_no_iaf_uses_default(self):
        from fluctara.personalization.engine import PersonalizationEngine, UserProfile

        pe = PersonalizationEngine()
        rp = pe.create_profile(UserProfile(), intent="focus")
        assert abs(rp.beat_hz - 14.0) < 0.5, f"expected ~14.0, got {rp.beat_hz}"

    def test_sleep_intent_low_frequency(self):
        from fluctara.personalization.engine import PersonalizationEngine, UserProfile

        pe = PersonalizationEngine()
        user = UserProfile(iaf_hz=10.0)
        rp = pe.create_profile(user, intent="sleep")
        # sleep factor = 0.25, so beat = 10 * 0.25 = 2.5
        assert rp.beat_hz < 4.0, f"expected < 4 Hz for sleep, got {rp.beat_hz}"

    def test_iaf_stored_in_profile(self):
        from fluctara.personalization.engine import PersonalizationEngine, UserProfile

        pe = PersonalizationEngine()
        user = UserProfile(iaf_hz=9.5)
        rp = pe.create_profile(user, intent="relaxation")
        assert rp.iaf_hz == 9.5


# --- Adverse event tracking tests ---


class TestAdverseEventTracker:
    def test_record_and_list(self):
        from fluctara.clinical.outcomes import AdverseEventTracker

        aet = AdverseEventTracker()
        ae = aet.record("headache", "mild", session_id="s1")
        assert ae.symptom == "headache"
        assert ae.severity == "mild"
        events = aet.list_recent()
        assert len(events) == 1
        assert events[0].id == ae.id
        aet.close()

    def test_invalid_severity_defaults_to_mild(self):
        from fluctara.clinical.outcomes import AdverseEventTracker

        aet = AdverseEventTracker()
        ae = aet.record("dizziness", "extreme")
        assert ae.severity == "mild"
        aet.close()

    def test_rate_computation(self):
        from fluctara.clinical.outcomes import AdverseEventTracker

        aet = AdverseEventTracker()
        aet.record("headache", "mild")
        aet.record("nausea", "moderate")
        rate = aet.rate(last_n_sessions=10)
        assert rate["total"] == 2
        assert rate["rate_pct"] == 20.0
        assert rate["by_symptom"]["headache"] == 1
        assert rate["by_severity"]["moderate"] == 1
        aet.close()

    def test_empty_rate(self):
        from fluctara.clinical.outcomes import AdverseEventTracker

        aet = AdverseEventTracker()
        rate = aet.rate()
        assert rate["total"] == 0
        assert rate["rate_pct"] == 0.0
        aet.close()

    def test_notes_stored(self):
        from fluctara.clinical.outcomes import AdverseEventTracker

        aet = AdverseEventTracker()
        ae = aet.record("tinnitus", "mild", notes="transient, resolved in 5 min")
        assert ae.notes == "transient, resolved in 5 min"
        aet.close()


# --- Ultradian BRAC tests ---


class TestUltradianScore:
    def test_function_exists(self):
        from fluctara.advancedai.engine import _ultradian_score

        score = _ultradian_score(7, 9)  # 2 hours after wake
        assert 0.0 <= score <= 1.0

    def test_bounded(self):
        from fluctara.advancedai.engine import _ultradian_score

        for wake in range(0, 24):
            for hour in range(0, 24):
                s = _ultradian_score(wake, hour)
                assert 0.0 <= s <= 1.0, f"score={s} out of bounds for wake={wake}, hour={hour}"

    def test_late_night_low(self):
        from fluctara.advancedai.engine import _ultradian_score

        # 20 hours awake → should be very low
        score = _ultradian_score(6, 2)  # wake at 6, now 2 AM = 20h awake
        assert score < 0.3, f"expected < 0.3 for 20h awake, got {score}"

    def test_peak_after_wake(self):
        from fluctara.advancedai.engine import _ultradian_score

        # 6 hours after wake → should be in good range
        score = _ultradian_score(7, 13)
        assert score > 0.3, f"expected > 0.3 for 6h after wake, got {score}"


# --- WS auth tests ---


class TestWSAuth:
    def test_module_importable(self):
        from fluctara.ws.auth import _ws_secret, authenticate_ws

        assert callable(authenticate_ws)
        assert callable(_ws_secret)
