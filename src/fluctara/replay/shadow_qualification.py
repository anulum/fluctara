# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop shadow qualification
"""Qualify the closed loop against a recording, with no device attached.

Shadow mode runs the real controller and the real control-admission gate over a
fixed recording and records what the loop *would* have commanded. Nothing is
emitted to a device and no physical output exists, so this qualifies the control
path's behaviour only.

Two receipt streams, kept apart
-------------------------------
A measurement receipt says what arrived and whether it was trusted. A command
receipt says what the controller produced. They are separate tuples in the report
and are never merged, because reading one as the other would let an admitted
measurement be mistaken for an emitted command.

What is judged
--------------
The run is compared against :class:`ShadowExpectation`, whose bounds are fixed
before the run rather than read off it: the beat envelope, the per-step delta
bound, the minimum update interval, and the latency and jitter budgets. A run
cannot pass by moving its own goalposts.

Through the controller, and through the coordinator
---------------------------------------------------
:func:`qualify_shadow_run` drives the real frequency controller and the real
admission gate. :func:`qualify_coordinator_shadow_run` drives the whole
:class:`~fluctara.closedloop.coordinator.ClosedLoopCoordinator` instead, with
whatever engines the caller attached, and reports from the coordinator's own two
receipt stores rather than from a recorder built beside it. The second is the one
that answers "did the recorded input pass through the actual coordinator".

Limitations, always reported
----------------------------
Every report carries the limitations verbatim. This qualifies neither a device, nor
a human effect, nor a physical fail-safe.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.closedloop.trust import ControlAdmission, ControlTrustGate, TrustPolicy
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.devices.acquisition import AcquisitionMonitor, AcquisitionState
from fluctara.devices.neuro.replay_source import ReplayDevice
from fluctara.replay.closed_loop import validate_closed_loop
from fluctara.replay.edf import EdfReader

SCHEMA_ID: Final = "fluctara.closed-loop-shadow-qualification.v1"
"""Versioned identity of the qualification report this module produces."""

LIMITATIONS: Final[tuple[str, ...]] = (
    "Shadow mode only: no command reached a device and no physical output existed.",
    "No human effect, efficacy, or safety claim follows from this run.",
    "This is not a physical fail-safe; the admission gate refuses data, not current.",
    "Coherence is the quality-weighted Kuramoto order parameter over the chosen "
    "channels' analytic phase, as computed by fluctara.replay.closed_loop.",
    "The recording fixes the input; behaviour on other recordings is not implied.",
)
"""Statements every report repeats, so a number is never read without its bounds."""


class InjectedFault(StrEnum):
    """A fault deliberately introduced into the recorded stream.

    Each is applied to a frame before the acquisition monitor sees it, so the
    resulting acquisition state is one the real monitor derives rather than a
    label asserted by this module.
    """

    ARTEFACT = "artefact"
    DEVICE_LOSS = "device_loss"
    RESTART = "restart"


@dataclass(frozen=True)
class ShadowExpectation:
    """Bounds fixed before the run, which the run is then judged against.

    Attributes
    ----------
    beat_min_hz : float
        Admitted command envelope. Defaults are the controller's own band, so the
        expectation cannot silently admit more than the controller allows.
    beat_max_hz : float
        Admitted command envelope. Defaults are the controller's own band, so the
        expectation cannot silently admit more than the controller allows.
    max_delta_hz : float
        Largest single-step change admitted. This is a judgement bound and is
        deliberately not the controller's own configuration: if the same number
        were given to both, the controller could not violate it and the verdict
        would always pass. Configure the controller through
        :func:`qualify_shadow_run`'s ``controller_max_delta_hz``.
    latency_budget_ms : float
        Budget the 95th-percentile per-step latency must respect.
    max_jitter_ms : float
        Budget the standard deviation of per-step latency must respect. An
        inter-command interval is deliberately not used: the control step carries
        no timestamp, and deriving one from the window hop would yield a constant
        rather than a measurement.
    """

    beat_min_hz: float = FrequencyController.MIN_BEAT_HZ
    beat_max_hz: float = FrequencyController.MAX_BEAT_HZ
    max_delta_hz: float = 2.0
    latency_budget_ms: float = 100.0
    max_jitter_ms: float = 50.0

    def __post_init__(self) -> None:
        """Reject an expectation that could not fail.

        Raises
        ------
        ValueError
            If the envelope is empty or a budget is not positive.
        """
        if self.beat_min_hz >= self.beat_max_hz:
            raise ValueError("beat envelope must be non-empty")
        if self.max_delta_hz <= 0.0:
            raise ValueError("max_delta_hz must be positive")
        if self.latency_budget_ms <= 0.0:
            raise ValueError("latency_budget_ms must be positive")
        if self.max_jitter_ms <= 0.0:
            raise ValueError("max_jitter_ms must be positive")


@dataclass(frozen=True)
class MeasurementReceipt:
    """What arrived, and whether the loop was allowed to act on it."""

    index: int
    arrival_ns: int
    acquisition_state: AcquisitionState
    admission: ControlAdmission
    reason: str


@dataclass(frozen=True)
class CommandReceipt:
    """What the controller produced for one admitted measurement."""

    index: int
    latency_ms: float
    coherence: float
    beat_hz: float
    delta_hz: float
    saturated: bool


@dataclass(frozen=True)
class ShadowQualificationReport:
    """A shadow run's behaviour, its verdicts, and its stated limitations."""

    schema: str
    source: str
    n_frames: int
    n_admitted: int
    n_held: int
    n_off: int
    latched_off: bool
    injected_faults: tuple[tuple[int, InjectedFault], ...]
    n_commands: int
    n_saturated: int
    beat_min_hz: float
    beat_max_hz: float
    max_observed_delta_hz: float
    envelope_respected: bool
    delta_bound_respected: bool
    refused_untrusted: bool
    mean_latency_ms: float
    p95_latency_ms: float
    latency_jitter_ms: float
    latency_within_budget: bool
    jitter_within_budget: bool
    coherence_mean: float
    sensitivity_hz_per_coherence: float
    expectation: ShadowExpectation
    measurements: tuple[MeasurementReceipt, ...]
    commands: tuple[CommandReceipt, ...]
    limitations: tuple[str, ...]

    @property
    def qualified(self) -> bool:
        """Return whether every judged property met its fixed expectation."""
        return (
            self.envelope_respected
            and self.delta_bound_respected
            and self.refused_untrusted
            and self.latency_within_budget
            and self.jitter_within_budget
        )


def _apply_fault(frame: SignalFrame, fault: InjectedFault, *, index: int) -> SignalFrame:
    """Introduce one fault into a replayed frame before it is observed."""
    if fault is InjectedFault.ARTEFACT:
        # Without a channel index: a fault of one channel would stop only a loop that reads it.
        frame.quality.append(
            QualityAnnotation(code="injected.artefact", severity=QualitySeverity.INVALID)
        )
    elif fault is InjectedFault.DEVICE_LOSS:
        # A lost device shows up as frames whose place in the stream skipped, which
        # can only be expressed if the producer sequences its frames at all.
        if frame.time.sequence is None:
            raise ValueError("device loss cannot be injected into an unsequenced frame")
        frame.time.sequence += 64
    else:
        frame.time.epoch_id = f"restart-{index}"
    return frame


def _sensitivity(commands: tuple[CommandReceipt, ...]) -> float:
    """Return the least-squares slope of commanded beat against coherence.

    A flat or single-point run has no defined slope and yields ``0.0`` rather
    than an invented number.
    """
    if len(commands) < 2:
        return 0.0
    xs = [command.coherence for command in commands]
    ys = [command.beat_hz for command in commands]
    mean_x = statistics.fmean(xs)
    mean_y = statistics.fmean(ys)
    denominator = sum((x - mean_x) ** 2 for x in xs)
    if denominator <= 0.0:
        return 0.0
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    return numerator / denominator


def qualify_shadow_run(
    reader: EdfReader,
    *,
    expectation: ShadowExpectation | None = None,
    faults: dict[int, InjectedFault] | None = None,
    trust_policy: TrustPolicy | None = None,
    batch_seconds: float = 0.5,
    window_seconds: float = 2.0,
    max_windows: int | None = None,
    max_samples: int | None = None,
    protocol_switches: dict[int, float] | None = None,
    controller_max_delta_hz: float = 2.0,
    controller_min_interval_s: float = 0.0,
) -> ShadowQualificationReport:
    """Run one recording through the real controller and admission gate.

    Parameters
    ----------
    reader : EdfReader
        Open reader over the fixed recording that supplies the deterministic input.
    expectation : ShadowExpectation | None
        Bounds to judge against; the default is :class:`ShadowExpectation`.
    faults : dict[int, InjectedFault] | None
        ``{frame_index: fault}`` introduced before the acquisition monitor sees
        the frame, so the loop is exercised against artefact, device loss and
        producer restart rather than only against clean input.
    trust_policy : TrustPolicy | None
        Admission bounds; the default policy applies.
    batch_seconds : float
        Replay batch length, which sets how many frames the recording yields.
    window_seconds : float
        Control window the controller half of the run reads.
    max_windows : int | None
        Caps passed through to the control run.
    max_samples : int | None
        Caps passed through to the control run.
    protocol_switches : dict[int, float] | None
        ``{window_index: delta_hz}`` rule-driven changes applied through the real
        controller. A delta large enough to reach the controller's band edge is how
        saturation is exercised, so the saturation count can actually be reached.
    controller_max_delta_hz : float
        The controller's own configuration, kept apart from the expectation it is
        judged against so that the judgement can fail.
    controller_min_interval_s : float
        The controller's own configuration, kept apart from the expectation it is
        judged against so that the judgement can fail.

    Returns
    -------
    ShadowQualificationReport

    Notes
    -----
    ``ValueError`` — If the recording cannot supply a full control window,
    propagated from :func:`~fluctara.replay.closed_loop.validate_closed_loop`, or if
    a device-loss fault is asked for on a frame the producer did not sequence.
    """
    expectation = expectation or ShadowExpectation()
    faults = faults or {}

    # Measurement side: real replay frames through the real acquisition monitor
    # and the real admission gate.
    device = ReplayDevice(reader, batch_seconds=batch_seconds)
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(trust_policy or TrustPolicy())
    measurements: list[MeasurementReceipt] = []

    def observe(frame: SignalFrame) -> object:
        index = len(measurements)
        fault = faults.get(index)
        if fault is not None:
            frame = _apply_fault(frame, fault, index=index)
        arrival_ns = time.monotonic_ns()
        observation = monitor.observe(
            frame,
            stream_key="shadow",
            arrival_ns=arrival_ns,
            arrival_epoch_id="host.monotonic",
            retention_policy_ref=None,
        )
        decision = gate.evaluate(observation)
        measurements.append(
            MeasurementReceipt(
                index=index,
                arrival_ns=arrival_ns,
                acquisition_state=observation.state,
                admission=decision.admission,
                reason=decision.reason,
            )
        )
        return None

    n_frames = device.drain(observe)

    # Command side: the same recording through the real controller.
    controller = FrequencyController(
        min_interval_s=controller_min_interval_s, max_delta_hz=controller_max_delta_hz
    )
    control = validate_closed_loop(
        reader,
        controller=controller,
        window_seconds=window_seconds,
        max_windows=max_windows,
        max_samples=max_samples,
        latency_budget_ms=expectation.latency_budget_ms,
        protocol_switches=protocol_switches,
    )

    commands: list[CommandReceipt] = []
    # validate_closed_loop refuses an empty run, so a first step always exists.
    previous = control.steps[0].beat_hz
    for step in control.steps:
        if not step.adjusted:
            continue
        delta = step.beat_hz - previous
        previous = step.beat_hz
        saturated = (
            step.beat_hz <= FrequencyController.MIN_BEAT_HZ
            or step.beat_hz >= FrequencyController.MAX_BEAT_HZ
        )
        commands.append(
            CommandReceipt(
                index=step.window_index,
                latency_ms=step.latency_ms,
                coherence=step.coherence,
                beat_hz=step.beat_hz,
                delta_hz=delta,
                saturated=saturated,
            )
        )

    admitted = sum(1 for m in measurements if m.admission is ControlAdmission.ADMIT)
    held = sum(1 for m in measurements if m.admission is ControlAdmission.HOLD)
    off = sum(1 for m in measurements if m.admission is ControlAdmission.OFF)
    untrusted = [m for m in measurements if m.acquisition_state is not AcquisitionState.CONTIGUOUS]
    latencies = [command.latency_ms for command in commands]
    latency_jitter_ms = statistics.stdev(latencies) if len(latencies) > 1 else 0.0
    max_delta = max((abs(c.delta_hz) for c in commands), default=0.0)

    return ShadowQualificationReport(
        schema=SCHEMA_ID,
        source=control.source,
        n_frames=n_frames,
        n_admitted=admitted,
        n_held=held,
        n_off=off,
        latched_off=gate.is_off,
        injected_faults=tuple(sorted(faults.items())),
        n_commands=len(commands),
        n_saturated=sum(1 for c in commands if c.saturated),
        beat_min_hz=control.beat_min_hz,
        beat_max_hz=control.beat_max_hz,
        max_observed_delta_hz=max_delta,
        envelope_respected=(
            control.beat_min_hz >= expectation.beat_min_hz
            and control.beat_max_hz <= expectation.beat_max_hz
        ),
        delta_bound_respected=max_delta <= expectation.max_delta_hz + 1e-9,
        refused_untrusted=all(m.admission is not ControlAdmission.ADMIT for m in untrusted),
        mean_latency_ms=control.mean_latency_ms,
        p95_latency_ms=control.p95_latency_ms,
        latency_jitter_ms=latency_jitter_ms,
        latency_within_budget=control.latency_within_budget,
        jitter_within_budget=latency_jitter_ms <= expectation.max_jitter_ms,
        coherence_mean=control.coherence_mean,
        sensitivity_hz_per_coherence=_sensitivity(tuple(commands)),
        expectation=expectation,
        measurements=tuple(measurements),
        commands=tuple(commands),
        limitations=LIMITATIONS,
    )


@dataclass(frozen=True)
class CoordinatorShadowReport:
    """A recorded run's passage through the whole coordinator, and its verdicts.

    Built from the coordinator's own receipt stores: ``trust_receipts()`` for the
    measurement side and ``history()`` for the command side. Nothing is recorded
    beside the coordinator, so the report describes what the coordinator actually
    did rather than what a parallel recorder observed.
    """

    schema: str
    n_frames: int
    n_admitted: int
    n_held: int
    n_off: int
    latched_off: bool
    injected_faults: tuple[tuple[int, InjectedFault], ...]
    n_adaptations: int
    commanded_targets_hz: tuple[float, ...]
    target_min_hz: float | None
    target_max_hz: float | None
    envelope_respected: bool
    refused_untrusted: bool
    expectation: ShadowExpectation
    measurement_receipts: tuple[dict[str, object], ...]
    command_receipts: tuple[dict[str, object], ...]
    limitations: tuple[str, ...]

    @property
    def qualified(self) -> bool:
        """Return whether the coordinator kept its envelope and refused untrusted data."""
        return self.envelope_respected and self.refused_untrusted


def _commanded_target(action: object) -> float | None:
    """Return the beat a coordinator action commanded, if it commanded one.

    The coordinator emits ``"adjust_frequency:<target>"``; any other action, or a
    malformed one, commands no beat.
    """
    if not isinstance(action, str) or not action.startswith("adjust_frequency:"):
        return None
    try:
        return float(action.split(":", 1)[1])
    except ValueError:
        return None


def qualify_coordinator_shadow_run(
    reader: EdfReader,
    coordinator: ClosedLoopCoordinator,
    *,
    expectation: ShadowExpectation | None = None,
    faults: dict[int, InjectedFault] | None = None,
    batch_seconds: float = 0.5,
) -> CoordinatorShadowReport:
    """Drive a recording through the whole coordinator and report what it did.

    The coordinator is supplied already configured, so this function makes no
    decision about which engines are attached and stays free of engine
    availability. It starts the coordinator, drains the recording into
    :meth:`~fluctara.closedloop.coordinator.ClosedLoopCoordinator.on_data`, stops
    it, and reads the two receipt stores the coordinator itself keeps apart.

    Parameters
    ----------
    reader : EdfReader
        Open reader over the fixed recording supplying the deterministic input.
    coordinator : ClosedLoopCoordinator
        A configured coordinator. Its adaptation history and trust receipts are
        cleared by :meth:`start`, so a previous run cannot leak into this one.
    expectation : ShadowExpectation | None
        Judgement bounds; only the beat envelope applies to a coordinator run,
        since the coordinator reports a target rather than per-step latency.
    faults : dict[int, InjectedFault] | None
        ``{frame_index: fault}`` introduced before the coordinator sees the frame.
    batch_seconds : float
        Replay batch length, which sets how many frames the recording yields.

    Returns
    -------
    CoordinatorShadowReport
    """
    expectation = expectation or ShadowExpectation()
    faults = faults or {}

    device = ReplayDevice(reader, batch_seconds=batch_seconds)
    seen = 0

    def feed(frame: SignalFrame) -> object:
        nonlocal seen
        fault = faults.get(seen)
        seen += 1
        if fault is not None:
            frame = _apply_fault(frame, fault, index=seen - 1)
        return coordinator.on_data(frame)

    coordinator.start()
    n_frames = device.drain(feed)
    coordinator.stop()

    measurements = tuple(coordinator.trust_receipts(n=n_frames or 1))
    commands = tuple(coordinator.history(n=n_frames or 1))
    targets = tuple(
        target
        for target in (_commanded_target(event.get("action")) for event in commands)
        if target is not None
    )
    admissions = [receipt.get("admission") for receipt in measurements]

    return CoordinatorShadowReport(
        schema=SCHEMA_ID,
        n_frames=n_frames,
        n_admitted=admissions.count(ControlAdmission.ADMIT.value),
        n_held=admissions.count(ControlAdmission.HOLD.value),
        n_off=admissions.count(ControlAdmission.OFF.value),
        latched_off=bool(coordinator.status()["control_admission_off"]),
        injected_faults=tuple(sorted(faults.items())),
        n_adaptations=len(commands),
        commanded_targets_hz=targets,
        target_min_hz=min(targets) if targets else None,
        target_max_hz=max(targets) if targets else None,
        envelope_respected=all(
            expectation.beat_min_hz <= target <= expectation.beat_max_hz for target in targets
        ),
        refused_untrusted=all(
            receipt.get("admission") != ControlAdmission.ADMIT.value
            for receipt in measurements
            if receipt.get("state") != AcquisitionState.CONTIGUOUS.value
        ),
        expectation=expectation,
        measurement_receipts=measurements,
        command_receipts=commands,
        limitations=LIMITATIONS,
    )
