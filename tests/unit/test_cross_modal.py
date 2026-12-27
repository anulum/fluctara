# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cross Modal
"""Tests for the cross-modal synchronisation engine.

Covers the digital phase-locked loop (PI controller, bandwidth and integral
clamping) over the Rust path and the forced Python fallback, the frequency
tracker's phase-unwrap estimate including the insufficient-data and zero-dt
guards, the four sync modes (phase-locked, harmonic, frequency-locked,
adaptive) with quality grading, the phase-locking value on both the Rust path
and the NumPy floor (identical-phase, constant-offset, orthogonal and
partial-locking cases plus the empty-input guard), the golden-ratio and
Schumann/Solfeggio constants, and a tick timing budget.

Rust path: RustPhaseLockLoop, RustFrequencyTracker, py_phase_locking_value.
"""

from __future__ import annotations

import math
import time
from typing import Any

import pytest

from fluctara.protocols import cross_modal
from fluctara.protocols.cross_modal import (
    PATTERNS,
    SCHUMANN_HARMONICS,
    SOLFEGGIO,
    CrossModalSynchronizer,
    FrequencyTracker,
    PhaseLockLoop,
    SyncMode,
    golden_ratio_set,
)
from tests.unit._module_copy import fresh_copy
from tests.unit._perf_budget import perf_budget


class TestPhaseLockLoop:
    """Digital PI phase-locked loop update, clamping, wrapping, and reset."""

    def test_update(self) -> None:
        """A single PI step returns a finite floating-point correction."""
        pll = PhaseLockLoop(kp=0.3, ki=0.05, bandwidth=1.0)
        correction = pll.update(1.0, 0.5, 0.02)
        assert isinstance(correction, float)

    def test_update_clamps_bandwidth(self) -> None:
        """Large phase errors clamp corrections to the configured bandwidth."""
        pll = PhaseLockLoop(kp=10.0, ki=0.0, bandwidth=0.5)
        correction = pll.update(math.pi, 0, 0.1)
        assert abs(correction) <= 0.5

    def test_reset(self) -> None:
        """Resetting clears the accumulated integral term."""
        pll = PhaseLockLoop()
        pll.update(1.0, 0.0, 0.1)
        pll.reset()
        assert pll._integral == 0.0

    def test_phase_wrapping(self) -> None:
        """Phase differences across the 0/2π seam wrap to the shortest arc."""
        pll = PhaseLockLoop()
        correction = pll.update(0.1, 2 * math.pi - 0.1, 0.02)
        assert isinstance(correction, float)

    def test_integral_clamp(self) -> None:
        """Repeated large errors saturate the integrator within ±π."""
        pll = PhaseLockLoop(kp=0.1, ki=1.0, bandwidth=10.0)
        for _ in range(100):
            pll.update(math.pi, 0, 0.1)
        assert abs(pll._integral) <= math.pi


class TestFrequencyTracker:
    """Phase-unwrapped frequency estimation and window retention."""

    def test_estimate_insufficient_data(self) -> None:
        """Fewer than three phase samples return ``None``."""
        ft = FrequencyTracker()
        assert ft.estimate() is None
        ft.add(0, 0)
        assert ft.estimate() is None
        ft.add(0.5, 0.5)
        assert ft.estimate() is None

    def test_estimate_with_data(self) -> None:
        """Wrapped phase samples at 10 Hz recover the frequency within 2 Hz."""
        ft = FrequencyTracker()
        freq = 10.0
        for i in range(20):
            t = i * 0.02
            phase = 2 * math.pi * freq * t
            ft.add(phase % (2 * math.pi), t)
        est = ft.estimate()
        assert est is not None
        assert abs(est - freq) < 2.0

    def test_estimate_zero_dt(self) -> None:
        """Identical timestamps avoid division by zero and return ``None``."""
        ft = FrequencyTracker()
        ft.add(0, 1.0)
        ft.add(0.5, 1.0)
        ft.add(1.0, 1.0)
        assert ft.estimate() is None

    def test_window_limit(self) -> None:
        """The sliding phase deque retains at most ``window`` entries."""
        ft = FrequencyTracker(window=5)
        for i in range(10):
            ft.add(float(i), float(i))
        assert len(ft._phases) == 5


class TestCrossModalSynchronizer:
    """Master clock, modality registration, sync modes, and status reporting."""

    def setup_method(self) -> Any:
        """Create a fresh synchroniser before each test."""
        self.engine = CrossModalSynchronizer()

    def test_register(self) -> None:
        """Registering a modality records its frequency, offset, and harmonic ratio."""
        state = self.engine.register("audio", frequency=10.0, phase_offset=0.1, harmonic_ratio=2.0)
        assert state.modality_id == "audio"
        assert state.target_frequency == 10.0
        assert state.phase_offset == 0.1
        assert state.harmonic_ratio == 2.0

    def test_unregister(self) -> None:
        """Unregistering removes the modality from status snapshots."""
        self.engine.register("audio")
        self.engine.unregister("audio")
        status = self.engine.get_status()
        assert "audio" not in status["modalities"]

    def test_unregister_nonexistent(self) -> None:
        """Unregistering an unknown identifier is a silent no-op."""
        self.engine.unregister("nonexistent")

    def test_set_master_frequency(self) -> None:
        """Master frequency updates are reflected on properties and status."""
        self.engine.set_master_frequency(20.0)
        assert self.engine.master_frequency == 20.0
        assert self.engine.master_phase == 0.0
        assert self.engine.sync_mode == SyncMode.PHASE_LOCKED
        status = self.engine.get_status()
        assert status["master_frequency"] == 20.0

    def test_set_master_frequency_clamps(self) -> None:
        """Master frequency clamps strictly to 0.1–100.0 Hz."""
        self.engine.set_master_frequency(0.01)
        assert self.engine._master_freq == 0.1
        self.engine.set_master_frequency(200.0)
        assert self.engine._master_freq == 100.0

    def test_set_sync_mode(self) -> None:
        """Switching sync mode updates the active mode attribute."""
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.HARMONIC)
        assert self.engine._sync_mode == SyncMode.HARMONIC

    def test_set_sync_mode_resets_plls(self) -> None:
        """Switching sync mode zeroes every modality's PLL integrator."""
        self.engine.register("audio")
        pll = self.engine._plls["audio"]
        pll.update(1.0, 0.0, 0.1)
        self.engine.set_sync_mode(SyncMode.PHASE_LOCKED)
        assert pll._integral == 0.0

    def test_update_phase(self) -> None:
        """Measured phase updates store ``actual_phase`` on the modality state."""
        self.engine.register("audio")
        self.engine.update_phase("audio", 1.5)
        state = self.engine._modalities["audio"]
        assert state.actual_phase == 1.5

    def test_update_phase_nonexistent(self) -> None:
        """Phase updates for unregistered modalities are ignored."""
        self.engine.update_phase("nonexistent", 1.0)

    def test_update_phase_with_frequency_estimation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Real phase tracking estimates 5 Hz and drives the public frequency correction."""
        current = [100.0]
        monkeypatch.setattr(time, "monotonic", lambda: current[0])
        available = cross_modal._HAS_RUST
        for use_rust in (available, False):
            monkeypatch.setattr(cross_modal, "_HAS_RUST", use_rust)
            current[0] = 100.0
            engine = CrossModalSynchronizer()
            engine.register("audio", frequency=10.0)
            engine.set_sync_mode(SyncMode.FREQUENCY_LOCKED)
            for index in range(25):
                current[0] = 100.0 + index * 0.01
                phase = (2 * math.pi * 5.0 * index * 0.01) % (2 * math.pi)
                engine.update_phase("audio", phase)
            modality = engine.get_status()["modalities"]["audio"]
            assert modality["actual_freq"] == pytest.approx(5.0)
            assert modality["target_freq"] == 10.0
            correction = engine.tick()["corrections"]["audio"]
            assert correction["frequency_correction"] == pytest.approx(5.0)

    def test_tick_phase_locked(self) -> None:
        """Phase-locked ticking emits master frequency, corrections, and quality."""
        self.engine.register("audio", frequency=10.0)
        result = self.engine.tick()
        assert "master_frequency" in result
        assert "corrections" in result
        assert "quality" in result
        assert result["sync_mode"] == "phase_locked"

    def test_tick_harmonic_mode(self) -> None:
        """Harmonic mode tracks the scaled master phase and reports corrections."""
        self.engine.register("audio", harmonic_ratio=2.0)
        self.engine.set_sync_mode(SyncMode.HARMONIC)
        result = self.engine.tick()
        assert result["sync_mode"] == "harmonic"
        assert "audio" in result["corrections"]

    def test_tick_frequency_locked(self) -> None:
        """Frequency-locked mode reports zero phase correction."""
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.FREQUENCY_LOCKED)
        result = self.engine.tick()
        assert result["sync_mode"] == "frequency_locked"
        assert result["corrections"]["audio"]["phase_correction"] == 0.0

    def test_tick_adaptive_mode(self) -> None:
        """Adaptive mode ticks cleanly and labels the mode as adaptive."""
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.ADAPTIVE)
        result = self.engine.tick()
        assert result["sync_mode"] == "adaptive"

    def test_tick_no_modalities(self) -> None:
        """Ticking without registered modalities returns an empty corrections map."""
        result = self.engine.tick()
        assert result["corrections"] == {}

    def test_get_status(self) -> None:
        """Status lists every registered modality."""
        self.engine.register("audio", frequency=10.0)
        self.engine.register("visual", frequency=20.0)
        status = self.engine.get_status()
        assert "audio" in status["modalities"]
        assert "visual" in status["modalities"]

    def test_quality_levels(self) -> None:
        """Tick quality belongs to the four graded quality labels."""
        self.engine.register("audio")
        result = self.engine.tick()
        assert result["quality"] in ("excellent", "good", "fair", "poor")

    def test_phase_error_reflects_true_misalignment_not_correction(self) -> None:
        """Phase error degrees measure the wrapped gap rather than the PI output."""
        # phase_error_deg is the wrapped target-vs-actual phase gap, not the PI
        # correction magnitude: a modality sitting on the master phase reads ~0°,
        # one held half a cycle away reads ~180°.
        self.engine.set_master_frequency(0.0)  # clamps to the 0.1 Hz floor — master phase ≈ 0
        self.engine.register("aligned", frequency=0.0)
        self.engine.register("opposed", frequency=0.0)
        self.engine.update_phase("aligned", 0.0)
        self.engine.update_phase("opposed", math.pi)
        result = self.engine.tick()
        assert result["corrections"]["aligned"]["phase_error_deg"] == pytest.approx(0.0, abs=1.0)
        assert result["corrections"]["opposed"]["phase_error_deg"] == pytest.approx(180.0, abs=1.0)

    def test_frequency_locked_reports_zero_phase_error(self) -> None:
        """Frequency lock reports 0° phase error even when phase is antiphase."""
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.FREQUENCY_LOCKED)
        self.engine.update_phase("audio", math.pi)  # would be a big error if phase-tracked
        result = self.engine.tick()
        # No phase objective in frequency lock — phase error is reported as 0.
        assert result["corrections"]["audio"]["phase_error_deg"] == 0.0


class TestCrossModalStandalone:
    """Golden-ratio ladders, built-in patterns, Schumann harmonics, and Solfeggio constants."""

    def test_golden_ratio_set(self) -> None:
        """Golden-ratio progression starts at base and increases monotonically."""
        result = golden_ratio_set(10.0, levels=4)
        assert len(result) == 4
        assert result[0] == 10.0
        for i in range(1, len(result)):
            assert result[i] > result[i - 1]

    def test_golden_ratio_set_single(self) -> None:
        """Single-level progressions return ``[base]`` and reject invalid bounds."""
        result = golden_ratio_set(5.0, levels=1)
        assert result == [5.0]
        for bad_base in (0.0, -5.0, float("nan"), float("inf")):
            with pytest.raises(ValueError, match="base"):
                golden_ratio_set(bad_base, levels=2)
        for bad_levels in (0, -1, 33, 2000):
            with pytest.raises(ValueError, match="levels"):
                golden_ratio_set(8.0, levels=bad_levels)

    def test_patterns_exist(self) -> None:
        """Core cross-modal preset patterns are defined in ``PATTERNS``."""
        assert "deep_theta" in PATTERNS
        assert "alpha_flow" in PATTERNS
        assert "gamma_40_sync" in PATTERNS
        assert "harmonic_cascade" in PATTERNS

    def test_schumann_harmonics(self) -> None:
        """The harmonics are the published modes, from the one module that holds them.

        This list once read 7.83, 14.1, 20.3, 26.4, 32.5, 39.0 and 45.0 Hz while two other
        modules used 7.83, 14.3, 20.8, 27.3 and 33.8 Hz. Both sets appear in print — a measured
        peak moves with the station and the hour — but holding two of them as if each were the
        value is what was wrong.
        """
        from fluctara.protocols.schumann import SCHUMANN_HARMONICS_HZ

        assert list(SCHUMANN_HARMONICS_HZ) == SCHUMANN_HARMONICS
        assert SCHUMANN_HARMONICS == [7.83, 14.3, 20.8, 27.3, 33.8]

    def test_solfeggio(self) -> None:
        """Solfeggio table maps expected reference frequencies."""
        assert SOLFEGGIO["ut"] == 396
        assert SOLFEGGIO["mi"] == 528


class TestPythonFallbacks:
    """Force the Python PLL/tracker (Rust disabled) so the fallback maths runs."""

    def test_pll_python_pi_correction(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Absent compiled engine selects Python PLL and clamps PI corrections."""
        without = fresh_copy(cross_modal, monkeypatch, modules={"fluctara_engine": None})
        assert without._HAS_RUST is False
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        pll = PhaseLockLoop(kp=0.3, ki=0.05, bandwidth=1.0)
        assert pll._rust is None
        corr = pll.update(1.0, 0.5, 0.02)
        assert abs(corr) <= 1.0
        pll.reset()
        assert pll._integral == 0.0

    def test_pll_python_bandwidth_clamp(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Python PLL clamps large proportional steps to bandwidth."""
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        pll = PhaseLockLoop(kp=10.0, ki=0.0, bandwidth=0.5)
        assert abs(pll.update(math.pi, 0.0, 0.1)) <= 0.5

    def test_tracker_python_estimate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Python frequency tracker recovers 10 Hz from wrapped phase samples."""
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        ft = FrequencyTracker()
        assert ft._rust is None
        for i in range(20):
            t = i * 0.02
            ft.add((2 * math.pi * 10.0 * t) % (2 * math.pi), t)
        est = ft.estimate()
        assert est is not None
        assert abs(est - 10.0) < 2.0

    def test_tracker_python_insufficient(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Python frequency tracker returns ``None`` with fewer than three samples."""
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        ft = FrequencyTracker()
        assert ft.estimate() is None
        ft.add(0.0, 0.0)
        ft.add(0.5, 0.5)
        assert ft.estimate() is None

    def test_tracker_python_zero_dt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Python frequency tracker returns ``None`` when total elapsed time is zero."""
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        ft = FrequencyTracker()
        ft.add(0.0, 1.0)
        ft.add(0.5, 1.0)
        ft.add(1.0, 1.0)
        assert ft.estimate() is None


class TestPhaseLockingValue:
    """PLV computes on the Rust path when present and on the NumPy floor otherwise.

    The estimator is ``|mean(exp(i·Δφ))|``: identical or constant-offset phases
    lock perfectly (1.0), an antiphase-per-sample pattern cancels to 0.0, and a
    partial pattern lands on a hand-computed value. Empty input yields 0.0.
    """

    @pytest.mark.skipif(not cross_modal._HAS_RUST, reason="requires the Rust extension")
    def test_plv_rust_bounded(self) -> None:
        """Compiled engine PLV lies inside the unit interval."""
        plv = CrossModalSynchronizer.phase_locking_value([0.0, 1.0, 2.0, 3.0], [0.0, 1.0, 2.0, 3.0])
        assert 0.0 <= plv <= 1.0

    def test_plv_identical_phases_lock(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Identical phase sequences lock to 1.0 on the NumPy floor."""
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        plv = CrossModalSynchronizer.phase_locking_value([0.0, 1.0, 2.0, 3.0], [0.0, 1.0, 2.0, 3.0])
        assert plv == pytest.approx(1.0)

    def test_plv_constant_offset_still_locks(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A constant phase offset still produces a PLV of 1.0."""
        # A fixed phase lag is still perfect locking — the magnitude ignores the offset.
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        stim = [0.0, 1.0, 2.0, 3.0]
        resp = [v + 0.7 for v in stim]
        assert CrossModalSynchronizer.phase_locking_value(stim, resp) == pytest.approx(1.0)

    def test_plv_alternating_diff_cancels(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Alternating 0 and π phase differences cancel to 0.0."""
        # diffs [0, π] → mean cos = 0, mean sin = 0 → PLV = 0.
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        plv = CrossModalSynchronizer.phase_locking_value([0.0, math.pi], [0.0, 0.0])
        assert plv == pytest.approx(0.0, abs=1e-12)

    def test_plv_partial_locking_hand_value(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Orthogonal differences [0, π/2] match the analytical value sqrt(0.5)."""
        # diffs [0, π/2] → mean cos = 0.5, mean sin = 0.5 → PLV = sqrt(0.5).
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        plv = CrossModalSynchronizer.phase_locking_value([0.0, math.pi / 2], [0.0, 0.0])
        assert plv == pytest.approx(math.sqrt(0.5))

    def test_plv_truncates_to_shared_length(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Mismatched phase lists truncate to their common prefix length."""
        # Extra samples on one side are ignored; the shared prefix locks perfectly.
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        plv = CrossModalSynchronizer.phase_locking_value([0.0, 1.0, 2.0], [0.0, 1.0])
        assert plv == pytest.approx(1.0)

    def test_plv_empty_is_zero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Empty phase arrays yield a PLV of 0.0."""
        monkeypatch.setattr(cross_modal, "_HAS_RUST", False)
        assert CrossModalSynchronizer.phase_locking_value([], []) == 0.0
        assert CrossModalSynchronizer.phase_locking_value([1.0], []) == 0.0


class TestCrossModalPerformance:
    """tick() runs the PLL across modalities at 50 Hz; keep it cheap."""

    def test_tick_budget(self) -> None:
        """5,000 three-modality ticks finish within the processor-time budget."""
        engine = CrossModalSynchronizer()
        for mid in ("audio", "visual", "haptic"):
            engine.register(mid, frequency=10.0)
        start = time.thread_time()
        for _ in range(5_000):
            engine.tick()
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(3.0), (
            f"tick too slow: {elapsed:.3f}s for 5k ticks (3 modalities)"
        )


class TestSchumannModes:
    """Published Schumann resonance table invariants and cross-module reuse."""

    def test_every_mode_quotes_a_value_inside_its_published_range(self) -> None:
        """Each mode's quoted frequency lies inside the spread reported for it."""
        from fluctara.protocols.schumann import SCHUMANN_MODES

        assert [m.order for m in SCHUMANN_MODES] == [1, 2, 3, 4, 5]
        for entry in SCHUMANN_MODES:
            low, high = entry.published_range_hz
            assert low <= entry.frequency_hz <= high
            assert low < high

    def test_modes_rise_and_the_fundamental_is_the_first(self) -> None:
        """The modes are ordered, and the fundamental is the one every surface quotes."""
        from fluctara.protocols.schumann import (
            SCHUMANN_FUNDAMENTAL_HZ,
            SCHUMANN_HARMONICS_HZ,
        )

        assert list(SCHUMANN_HARMONICS_HZ) == sorted(SCHUMANN_HARMONICS_HZ)
        assert SCHUMANN_FUNDAMENTAL_HZ == SCHUMANN_HARMONICS_HZ[0] == 7.83

    def test_an_unpublished_mode_has_no_entry(self) -> None:
        """Higher modes exist but are quoted inconsistently, so none is invented here."""
        from fluctara.protocols.schumann import mode

        assert mode(3) is not None
        assert mode(6) is None

    def test_every_surface_reads_the_same_modes(self) -> None:
        """The surfaces that publish the harmonics all read the one module."""
        import fluctara.api.v1.multiprotocolentrainmentcompat as multiprotocol
        import fluctara.api.v1.scpn as scpn
        from fluctara.learn.rhythms import SCHUMANN_FUNDAMENTAL_HZ as learn_fundamental
        from fluctara.protocols.schumann import (
            SCHUMANN_FUNDAMENTAL_HZ,
            SCHUMANN_HARMONICS_HZ,
        )

        assert scpn._SCHUMANN_HARMONICS == SCHUMANN_HARMONICS_HZ
        assert scpn._SCHUMANN_FUNDAMENTAL_HZ == SCHUMANN_FUNDAMENTAL_HZ
        assert multiprotocol._SCHUMANN_HARMONICS == SCHUMANN_HARMONICS_HZ
        assert learn_fundamental == SCHUMANN_FUNDAMENTAL_HZ
