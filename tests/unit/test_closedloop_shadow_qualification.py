# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop shadow qualification tests
"""Qualify the control path against a recording, and prove the verdicts can fail.

Every run here uses the real replay device, the real acquisition monitor, the real
admission gate and the real frequency controller over a written EDF file. The
faults are introduced into frames and then classified by the monitor, so the
acquisition states under test are ones the production path derives.
"""

from __future__ import annotations

import gc
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.closedloop.trust import ControlAdmission, TrustPolicy
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.acquisition import AcquisitionState
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.dp import _HAS_RUST
from fluctara.replay.edf import EdfReader
from fluctara.replay.shadow_qualification import (
    LIMITATIONS,
    SCHEMA_ID,
    CommandReceipt,
    InjectedFault,
    ShadowExpectation,
    _apply_fault,
    _commanded_target,
    _sensitivity,
    qualify_coordinator_shadow_run,
    qualify_shadow_run,
)
from tests.unit._edf_fixture import write_edf

_FS = 256


@contextmanager
def _isolate_inherited_cyclic_gc_heap() -> Iterator[None]:
    """Freeze pre-existing test-runner heap objects while keeping cyclic GC enabled.

    Production runs ``validate_closed_loop`` with cyclic garbage collection enabled,
    so any pause caused by the qualification run's own allocations remains part of
    its measured step latency. In a multi-module pytest process, earlier modules can
    retain hundreds of thousands of unrelated objects in generation 2 whose sweep
    exceeds the 100 ms step budget. Collecting and freezing the inherited heap
    before a qualification test prevents prior-module objects from being rescanned
    mid-step while leaving cyclic collection active for every object allocated
    during the qualification run itself.
    """
    had_frozen = gc.get_freeze_count() > 0
    gc.collect()
    gc.freeze()
    try:
        yield
    finally:
        if not had_frozen:
            gc.unfreeze()


@pytest.fixture(autouse=True)
def _freeze_inherited_test_runner_heap() -> Iterator[None]:
    """Isolate every shadow-qualification test from prior pytest modules' Gen-2 heap."""
    with _isolate_inherited_cyclic_gc_heap():
        yield


def _edf(path: Path, *, freqs: tuple[float, ...] = (10.0, 10.5), seconds: float = 8.0) -> Path:
    """Write a two-channel recording whose phase relation drifts."""
    n_records = int(seconds)
    spr = [_FS] * len(freqs)
    time = np.arange(_FS * n_records) / _FS
    channels = [30.0 * np.sin(2 * np.pi * f * time + 0.2 * i) for i, f in enumerate(freqs)]
    return write_edf(path, channels, spr, n_records)


def _replay_like_frame() -> SignalFrame:
    """Build a frame shaped like the replay device's output, for fault-input checks."""
    return SignalFrameFactory(
        stream_id="replay:edf",
        source_id="replay:edf",
        source_kind="replay.edf",
        channels=[SignalChannel("c0", "eeg.potential", "uV")],
        sample_rate_hz=_FS,
        epoch_id="shadow-epoch",
        simulated=True,
        uncertainty_ns=0,
    ).build([[0.1, 0.2]], ticks=0, sequence=1)


def test_a_clean_recording_qualifies_and_reports_both_receipt_streams(tmp_path: Path) -> None:
    """A clean run admits every frame, stays in envelope, and keeps receipts apart."""
    path = _edf(tmp_path / "clean.edf")
    with EdfReader(path) as reader:
        report = qualify_shadow_run(reader)

    assert report.schema == SCHEMA_ID
    assert report.limitations == LIMITATIONS
    assert report.n_frames > 0
    assert report.n_admitted == report.n_frames
    assert (report.n_held, report.n_off) == (0, 0)
    assert report.latched_off is False
    assert report.injected_faults == ()

    # Envelope and step bound hold, and the verdict aggregates them.
    assert report.beat_min_hz >= FrequencyController.MIN_BEAT_HZ
    assert report.beat_max_hz <= FrequencyController.MAX_BEAT_HZ
    assert report.envelope_respected is True
    assert report.delta_bound_respected is True
    assert report.refused_untrusted is True
    assert report.latency_within_budget is True
    assert report.jitter_within_budget is True
    assert report.qualified is True

    # The two receipt streams are separate objects with different shapes.
    assert len(report.measurements) == report.n_frames
    assert len(report.commands) == report.n_commands
    assert report.n_commands > 0
    assert {type(r).__name__ for r in report.measurements} == {"MeasurementReceipt"}
    assert {type(r).__name__ for r in report.commands} == {"CommandReceipt"}
    assert all(m.admission is ControlAdmission.ADMIT for m in report.measurements)
    assert all(m.acquisition_state is AcquisitionState.CONTIGUOUS for m in report.measurements)

    # Timing is measured, not assumed.
    assert report.mean_latency_ms >= 0.0
    assert report.p95_latency_ms >= report.mean_latency_ms
    assert report.latency_jitter_ms >= 0.0


def test_an_injected_artefact_is_refused_and_never_admitted(tmp_path: Path) -> None:
    """A frame the producer marks invalid holds, and the verdict records it."""
    path = _edf(tmp_path / "artefact.edf")
    with EdfReader(path) as reader:
        report = qualify_shadow_run(reader, faults={1: InjectedFault.ARTEFACT})

    artefact = report.measurements[1]
    assert artefact.acquisition_state is AcquisitionState.INVALID_QUALITY
    assert artefact.admission is ControlAdmission.HOLD
    assert artefact.reason == "untrusted:invalid_quality"
    assert report.n_held == 1
    assert report.refused_untrusted is True
    assert report.injected_faults == ((1, InjectedFault.ARTEFACT),)


def test_device_loss_and_a_restart_are_both_refused(tmp_path: Path) -> None:
    """A skipped stream position and a new epoch each refuse a command."""
    path = _edf(tmp_path / "loss.edf")
    with EdfReader(path) as reader:
        report = qualify_shadow_run(
            reader,
            faults={1: InjectedFault.DEVICE_LOSS, 3: InjectedFault.RESTART},
            trust_policy=TrustPolicy(max_consecutive_untrusted=10, max_stale_ns=10**15),
        )

    assert report.measurements[1].acquisition_state is AcquisitionState.SEQUENCE_GAP
    assert report.measurements[3].acquisition_state is AcquisitionState.NEW_EPOCH
    assert report.measurements[1].admission is ControlAdmission.HOLD
    assert report.measurements[3].admission is ControlAdmission.HOLD
    assert report.n_held >= 2
    assert report.refused_untrusted is True


def test_a_persistently_faulty_stream_latches_the_run_off(tmp_path: Path) -> None:
    """Consecutive faults escalate to a latched refusal inside the run."""
    path = _edf(tmp_path / "degraded.edf")
    faults = {index: InjectedFault.ARTEFACT for index in range(1, 8)}
    with EdfReader(path) as reader:
        report = qualify_shadow_run(
            reader, faults=faults, trust_policy=TrustPolicy(max_consecutive_untrusted=2)
        )

    assert report.latched_off is True
    assert report.n_off > 0
    assert report.refused_untrusted is True
    assert report.measurements[-1].admission is ControlAdmission.OFF


def test_a_narrower_expectation_than_the_controller_fails_the_envelope_verdict(
    tmp_path: Path,
) -> None:
    """An expectation tighter than the controller's band must not silently pass."""
    path = _edf(tmp_path / "narrow.edf")
    narrow = ShadowExpectation(beat_min_hz=9.999, beat_max_hz=10.0001, max_delta_hz=0.0001)
    with EdfReader(path) as reader:
        # The controller keeps its own wide step bound, so the narrow judgement
        # bound is genuinely independent of what the controller was told.
        report = qualify_shadow_run(
            reader, expectation=narrow, controller_max_delta_hz=2.0, protocol_switches={0: 5.0}
        )

    assert (report.envelope_respected and report.delta_bound_respected) is False
    assert report.qualified is False
    assert report.expectation is narrow


def test_a_clean_run_saturates_nothing_but_a_driven_one_does(tmp_path: Path) -> None:
    """Saturation is where the controller's own clamp binds, and it is reachable."""
    path = _edf(tmp_path / "sat.edf")
    with EdfReader(path) as reader:
        clean = qualify_shadow_run(reader)
    assert clean.n_saturated == 0

    # A rule-driven delta far beyond the band drives the controller to its edge.
    with EdfReader(path) as reader:
        driven = qualify_shadow_run(
            reader,
            expectation=ShadowExpectation(max_delta_hz=100.0),
            protocol_switches={0: 500.0, 1: 500.0},
            controller_max_delta_hz=100.0,
        )
    assert driven.n_saturated > 0
    assert driven.beat_max_hz == FrequencyController.MAX_BEAT_HZ
    # The controller never leaves its own band even when driven past it.
    assert driven.envelope_respected is True


def test_sensitivity_is_reported_and_is_zero_without_two_distinct_points(
    tmp_path: Path,
) -> None:
    """Sensitivity is a measured slope, and an undefined slope is not invented."""
    path = _edf(tmp_path / "sens.edf")
    with EdfReader(path) as reader:
        report = qualify_shadow_run(reader)
    assert isinstance(report.sensitivity_hz_per_coherence, float)

    # One window yields at most one command, so the slope has no support.
    with EdfReader(path) as reader:
        single = qualify_shadow_run(reader, max_windows=1)
    assert single.n_commands <= 1
    assert single.sensitivity_hz_per_coherence == 0.0
    assert single.latency_jitter_ms == 0.0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"beat_min_hz": 10.0, "beat_max_hz": 10.0}, "beat envelope must be non-empty"),
        ({"max_delta_hz": 0.0}, "max_delta_hz must be positive"),
        ({"latency_budget_ms": 0.0}, "latency_budget_ms must be positive"),
        ({"max_jitter_ms": 0.0}, "max_jitter_ms must be positive"),
    ],
)
def test_an_expectation_that_could_not_fail_is_rejected(
    kwargs: dict[str, float], message: str
) -> None:
    """A degenerate envelope or a non-positive budget would disable a verdict."""
    with pytest.raises(ValueError, match=message):
        ShadowExpectation(**kwargs)


def test_a_recording_shorter_than_one_control_window_is_refused(tmp_path: Path) -> None:
    """Too little data is an explicit refusal, not a silent empty report."""
    path = _edf(tmp_path / "short.edf", seconds=1.0)
    with EdfReader(path) as reader, pytest.raises(ValueError, match="shorter than one control"):
        qualify_shadow_run(reader, window_seconds=4.0)


def test_device_loss_cannot_be_injected_without_a_sequence(tmp_path: Path) -> None:
    """A stream position cannot be skipped if the producer never numbered it."""
    frame = _replay_like_frame()
    frame.time.sequence = None
    with pytest.raises(ValueError, match="unsequenced frame"):
        _apply_fault(frame, InjectedFault.DEVICE_LOSS, index=0)


def test_a_zero_window_cap_is_refused_rather_than_crashing(tmp_path: Path) -> None:
    """A cap of zero left nothing to summarise and raised IndexError from numpy."""
    path = _edf(tmp_path / "zero.edf")
    with (
        EdfReader(path) as reader,
        pytest.raises(ValueError, match="max_windows must be at least 1"),
    ):
        qualify_shadow_run(reader, max_windows=0)


def test_sensitivity_of_a_constant_coherence_run_is_zero_not_a_division_error() -> None:
    """Guard a degenerate input the public path cannot construct.

    A phase-locked recording gets coherence *near* constant, never exactly so, so
    the zero-variance case is unreachable through :func:`qualify_shadow_run`. The
    guard still has to exist, because without it a constant run would divide by
    zero, so it is exercised directly on the pure helper.
    """
    flat = tuple(
        CommandReceipt(
            index=index,
            latency_ms=1.0,
            coherence=0.5,
            beat_hz=10.0 + index,
            delta_hz=1.0,
            saturated=False,
        )
        for index in range(3)
    )
    assert _sensitivity(flat) == 0.0


def test_a_bounded_update_rate_leaves_windows_without_a_command(tmp_path: Path) -> None:
    """The controller's minimum interval means fewer commands than measurements."""
    path = _edf(tmp_path / "rate.edf")
    with EdfReader(path) as reader:
        limited = qualify_shadow_run(reader, controller_min_interval_s=3600.0)
    with EdfReader(path) as reader:
        unlimited = qualify_shadow_run(reader, controller_min_interval_s=0.0)

    # Only the first window clears an hour-long interval, so later windows are
    # measured and then produce no command at all.
    assert limited.n_commands == 1
    assert unlimited.n_commands > limited.n_commands
    assert limited.n_admitted == unlimited.n_admitted


def _configured_coordinator() -> ClosedLoopCoordinator:
    """Configure a coordinator the way the WebSocket surface does in production."""
    from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController

    coordinator = ClosedLoopCoordinator()
    coordinator.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    return coordinator


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_a_recording_passes_through_the_actual_coordinator(tmp_path: Path) -> None:
    """The recorded run flows through the whole coordinator, not a recorder beside it."""
    path = _edf(tmp_path / "coord.edf")
    coordinator = _configured_coordinator()

    with EdfReader(path) as reader:
        report = qualify_coordinator_shadow_run(reader, coordinator)

    assert report.schema == SCHEMA_ID
    assert report.limitations == LIMITATIONS
    assert report.n_frames > 0
    assert report.n_admitted == report.n_frames
    assert (report.n_held, report.n_off) == (0, 0)
    assert report.latched_off is False
    assert report.refused_untrusted is True
    assert report.envelope_respected is True
    assert report.qualified is True

    # The report is built from the coordinator's own two stores, kept apart.
    assert report.measurement_receipts == tuple(coordinator.trust_receipts(n=report.n_frames))
    assert all("admission" in receipt for receipt in report.measurement_receipts)
    assert all("action" in event for event in report.command_receipts)
    for target in report.commanded_targets_hz:
        assert ClosedLoopCoordinator.MIN_HZ <= target <= ClosedLoopCoordinator.MAX_HZ


@pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not available")
def test_a_fault_stops_the_coordinator_commanding_on_the_recording(tmp_path: Path) -> None:
    """An untrusted frame produces no adaptation event inside the real coordinator."""
    path = _edf(tmp_path / "coordfault.edf")
    coordinator = _configured_coordinator()

    with EdfReader(path) as reader:
        report = qualify_coordinator_shadow_run(
            reader, coordinator, faults={1: InjectedFault.ARTEFACT}
        )

    assert report.n_held >= 1
    assert report.refused_untrusted is True
    held = [r for r in report.measurement_receipts if r.get("admission") == "hold"]
    assert held and held[0]["state"] == "invalid_quality"


def test_only_a_frequency_action_counts_as_a_commanded_beat() -> None:
    """A non-command action, or a malformed one, commands no beat."""
    assert _commanded_target("adjust_frequency:10.5") == 10.5
    assert _commanded_target("adjust_frequency:not-a-number") is None
    assert _commanded_target("switch_protocol:deep_focus") is None
    assert _commanded_target("no_action") is None
    assert _commanded_target(None) is None


def test_the_coordinator_path_is_exercised_without_a_rule_engine(tmp_path: Path) -> None:
    """Admission through the real coordinator does not depend on the compiled engine.

    The rule engine that turns metrics into commands is compiled, so the two tests
    above are skipped without it. The admission half is pure Python and must still
    be verified on a no-engine runner: every frame is measured and receipted, and
    no command can exist because nothing evaluates rules.
    """
    path = _edf(tmp_path / "norules.edf")
    coordinator = ClosedLoopCoordinator()

    with EdfReader(path) as reader:
        report = qualify_coordinator_shadow_run(
            reader, coordinator, faults={2: InjectedFault.RESTART}
        )

    assert report.n_frames > 0
    assert len(report.measurement_receipts) == report.n_frames
    assert report.n_held >= 1
    assert report.refused_untrusted is True
    # No rule engine means no adaptation event, so no beat was commanded at all.
    assert report.n_adaptations == 0
    assert report.commanded_targets_hz == ()
    assert (report.target_min_hz, report.target_max_hz) == (None, None)
    # An empty command set trivially respects the envelope; the verdict says so
    # without implying a command was checked.
    assert report.envelope_respected is True
    assert report.qualified is True


def test_clean_recording_qualifies_after_inherited_app_heap_with_gc_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Freezing prior-module Gen-2 heap preserves GC-enabled shadow qualification."""
    import numpy.typing as npt

    from fluctara.replay import closed_loop as closed_loop_mod
    from fluctara.replay.tcbo import _instantaneous_phase as original_phase
    from fluctara.server import create_app

    path = _edf(tmp_path / "clean_gc_pressure.edf")
    gc_states_in_step: list[bool] = []
    swept_once = False

    # Simulate an earlier test module retaining application graphs and tracked
    # containers in generation 2 (a >100 ms sweep if left unfrozen).
    retained_apps = [create_app()]
    retained_containers: list[list[object]] = [[None] for _ in range(550_000)]

    def _phase_triggering_gen2_gc(
        signals: npt.NDArray[np.float64],
    ) -> npt.NDArray[np.float64]:
        nonlocal swept_once
        gc_states_in_step.append(gc.isenabled())
        if not swept_once:
            swept_once = True
            gc.collect(2)
        return original_phase(signals)

    was_enabled = gc.isenabled()
    gc.enable()
    gc.collect()
    monkeypatch.setattr(closed_loop_mod, "_instantaneous_phase", _phase_triggering_gen2_gc)
    try:
        with _isolate_inherited_cyclic_gc_heap(), EdfReader(path) as reader:
            report = qualify_shadow_run(reader)

        assert len(gc_states_in_step) == report.n_commands
        assert all(state is True for state in gc_states_in_step)
        assert report.envelope_respected is True
        assert report.delta_bound_respected is True
        assert report.refused_untrusted is True
        assert report.latency_within_budget is True, (
            f"p95={report.p95_latency_ms:.2f}ms exceeded budget"
        )
        assert report.jitter_within_budget is True, (
            f"jitter={report.latency_jitter_ms:.2f}ms exceeded budget"
        )
        assert report.qualified is True
    finally:
        retained_apps.clear()
        retained_containers.clear()
        if was_enabled:
            gc.enable()
        else:
            gc.disable()
