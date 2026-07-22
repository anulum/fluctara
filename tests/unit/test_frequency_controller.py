# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Frequency Controller
"""Tests for the closed-loop entrainment frequency controller.

Covers the PID coherence path (low coherence calms the beat, high coherence
raises it, the per-step delta and cumulative safe-band clamps, the minimum
update-interval throttle), the external rule-driven ``apply_delta`` path with
its own clamping, the shared adjustment history with its 200-entry cap, and
``reset``. Each test drives a fresh controller; the minimum interval is set to
zero where back-to-back updates are needed.

Relocated from the dissolved test_unprecedented_features.py bucket (the only
cover of this module — there was no test_frequency_controller.py) and extended
to standalone full coverage.
"""

from __future__ import annotations

from fluctara.closedloop.frequency_controller import FrequencyController


class TestPIDUpdate:
    def test_initial_state(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0)
        assert fc.current_beat_hz == 10.0
        assert len(fc.history) == 0

    def test_update_returns_adjustment(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        adj = fc.update(0.3)
        assert adj is not None
        assert adj.coherence == 0.3
        assert adj.new_beat_hz != 10.0

    def test_low_coherence_reduces_frequency(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, target_coherence=0.6, min_interval_s=0.0)
        fc.update(0.2)
        assert fc.current_beat_hz < 10.0

    def test_high_coherence_increases_frequency(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, target_coherence=0.6, min_interval_s=0.0)
        fc.update(0.9)
        assert fc.current_beat_hz >= 10.0

    def test_max_delta_clamp(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, max_delta_hz=2.0, min_interval_s=0.0)
        fc.update(0.0)
        assert 8.0 <= fc.current_beat_hz <= 12.0

    def test_min_interval_throttles(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=10.0)
        adj1 = fc.update(0.5)
        adj2 = fc.update(0.5)  # too soon
        assert adj1 is not None
        assert adj2 is None

    def test_derivative_uses_prior_error(self) -> None:
        # A second update develops a non-zero derivative term from the change in
        # error between samples, exercising the multi-sample PID path.
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        fc.update(0.3)
        adj = fc.update(0.5)
        assert adj is not None
        assert adj.error == fc.target_coherence - 0.5


class TestSafeBandClamp:
    def test_beat_clamped_to_safe_band_low(self) -> None:
        fc = FrequencyController(base_beat_hz=1.0, max_delta_hz=5.0, min_interval_s=0.0)
        for _ in range(10):
            fc.update(0.0)
        assert fc.current_beat_hz >= FrequencyController.MIN_BEAT_HZ
        assert fc.history[-1].new_beat_hz >= FrequencyController.MIN_BEAT_HZ

    def test_beat_clamped_to_safe_band_high(self) -> None:
        fc = FrequencyController(base_beat_hz=39.0, max_delta_hz=5.0, min_interval_s=0.0)
        for _ in range(10):
            fc.update(1.0)
        assert fc.current_beat_hz <= FrequencyController.MAX_BEAT_HZ
        assert fc.history[-1].new_beat_hz <= FrequencyController.MAX_BEAT_HZ


class TestExternalDelta:
    def test_apply_delta_records_adjustment(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        adjustment = fc.apply_delta(3.25)
        assert adjustment.delta_hz == 3.25
        assert adjustment.new_beat_hz == 13.25
        assert adjustment.coherence is None
        assert fc.current_beat_hz == 13.25
        assert fc.history[-1] == adjustment

    def test_apply_delta_clamps_effective_change(self) -> None:
        # A delta that would exceed the safe band is clamped, so the recorded
        # effective delta is smaller than the requested one.
        fc = FrequencyController(base_beat_hz=39.0, min_interval_s=0.0)
        adjustment = fc.apply_delta(10.0)  # would reach 49 → clamped to 40
        assert adjustment.new_beat_hz == FrequencyController.MAX_BEAT_HZ
        assert adjustment.delta_hz == FrequencyController.MAX_BEAT_HZ - 39.0

    def test_apply_delta_history_is_capped(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        for _ in range(201):
            fc.apply_delta(0.01)
        assert len(fc.history) == 200


class TestHistoryAndReset:
    def test_history_tracked_across_updates(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        fc.update(0.5)
        fc._last_update = 0  # reset the interval timer to allow a second update
        fc.update(0.6)
        assert len(fc.history) == 2

    def test_history_property_returns_copy(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        fc.apply_delta(1.0)
        snapshot = fc.history
        snapshot.clear()
        assert len(fc.history) == 1  # mutating the copy does not touch the controller

    def test_reset_clears_state(self) -> None:
        fc = FrequencyController(base_beat_hz=10.0, min_interval_s=0.0)
        fc.update(0.3)
        fc.reset()
        assert fc.current_beat_hz == 10.0
        assert len(fc.history) == 0
