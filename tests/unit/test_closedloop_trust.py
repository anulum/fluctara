# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop control admission tests
"""Refuse a command whenever the stream's continuity or quality is not established.

Every observation here comes from the real :class:`AcquisitionMonitor`, so the
states under test are ones the acquisition path actually produces rather than
labels invented for the test.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from fluctara.closedloop.trust import (
    ADMITTING_STATES,
    SCHEMA_ID,
    ControlAdmission,
    ControlTrustGate,
    TrustPolicy,
)
from fluctara.contracts.frames import (
    AuthorizationReference,
    MissingSpan,
    QualityAnnotation,
    QualitySeverity,
    SignalFrame,
)
from fluctara.devices.acquisition import (
    AcquisitionMonitor,
    AcquisitionObservation,
    AcquisitionState,
)
from fluctara.devices.frames import SignalChannel, SignalFrameFactory


def _frame(*, sequence: int = 1, ticks: int = 100, epoch: str = "a") -> SignalFrame:
    """Build one simulated single-channel frame the monitor will accept."""
    factory = SignalFrameFactory(
        stream_id="test:trust",
        source_id="test:trust",
        source_kind="test.replay",
        channels=[SignalChannel("C3", "eeg.potential", "uV")],
        sample_rate_hz=8,
        epoch_id=epoch,
        simulated=True,
        authorization_refs=[
            AuthorizationReference(
                authority_id="test-consent",
                purpose_id="test",
                basis="consent",
                policy_version="v1",
            )
        ],
    )
    return factory.build([[1.0, 2.0]], ticks=ticks, sequence=sequence)


def _observe(
    monitor: AcquisitionMonitor, frame: SignalFrame, *, arrival_ns: int
) -> AcquisitionObservation:
    """Observe one frame at a given host-monotonic arrival."""
    return monitor.observe(
        frame,
        stream_key="s",
        arrival_ns=arrival_ns,
        arrival_epoch_id="host-1",
        retention_policy_ref=None,
    )


def test_only_a_contiguous_frame_admits_a_command() -> None:
    """A clean frame admits; the admitting set is exactly that one outcome."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate()

    decision = gate.evaluate(_observe(monitor, _frame(), arrival_ns=1_000))

    assert decision.admission is ControlAdmission.ADMIT
    assert decision.admits_command is True
    assert decision.state is AcquisitionState.CONTIGUOUS
    assert decision.reason == "contiguous"
    assert decision.stale_ns == 0
    assert frozenset({AcquisitionState.CONTIGUOUS}) == ADMITTING_STATES
    assert SCHEMA_ID == "fluctara.control-admission.v1"


@pytest.mark.parametrize(
    ("mutate", "expected_state"),
    [
        pytest.param(
            lambda frame: frame.quality.append(
                QualityAnnotation(
                    channel_index=0, code="artefact", severity=QualitySeverity.INVALID
                )
            ),
            AcquisitionState.INVALID_QUALITY,
            id="artefact",
        ),
        pytest.param(
            lambda frame: frame.missing.append(MissingSpan(offset=0, length=1, reason="dropout")),
            AcquisitionState.EXPLICIT_MISSING,
            id="explicit-missing",
        ),
    ],
)
def test_artefact_and_declared_gaps_hold_rather_than_command(
    mutate: Callable[[SignalFrame], object], expected_state: AcquisitionState
) -> None:
    """A frame the producer itself marks unusable never drives a command."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate()
    frame = _frame()
    mutate(frame)

    decision = gate.evaluate(_observe(monitor, frame, arrival_ns=1_000))

    assert decision.state is expected_state
    assert decision.admission is ControlAdmission.HOLD
    assert decision.admits_command is False
    assert decision.reason == f"untrusted:{expected_state.value}"
    assert decision.consecutive_untrusted == 1


def test_a_dropped_frame_holds_and_the_next_clean_frame_resumes_control() -> None:
    """A sequence gap is recoverable: control resumes without an operator."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate()

    assert gate.evaluate(_observe(monitor, _frame(sequence=1, ticks=100), arrival_ns=1_000))
    gap = gate.evaluate(_observe(monitor, _frame(sequence=5, ticks=200), arrival_ns=1_100))
    resumed = gate.evaluate(_observe(monitor, _frame(sequence=6, ticks=300), arrival_ns=1_200))

    assert gap.state is AcquisitionState.SEQUENCE_GAP
    assert gap.admission is ControlAdmission.HOLD
    assert resumed.admission is ControlAdmission.ADMIT
    assert resumed.consecutive_untrusted == 0
    assert gate.is_off is False


def test_a_producer_restart_holds_because_the_baseline_is_gone() -> None:
    """A new epoch is a restart, so the loop re-establishes before commanding."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate()

    gate.evaluate(_observe(monitor, _frame(epoch="a"), arrival_ns=1_000))
    restart = gate.evaluate(_observe(monitor, _frame(epoch="b", ticks=400), arrival_ns=1_100))

    assert restart.state is AcquisitionState.NEW_EPOCH
    assert restart.admission is ControlAdmission.HOLD


def test_a_persistent_untrusted_run_latches_off_and_only_a_reset_clears_it() -> None:
    """Escalation is latched, so a degrading producer cannot be silently tolerated."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(TrustPolicy(max_consecutive_untrusted=2, max_stale_ns=10**12))

    gate.evaluate(_observe(monitor, _frame(sequence=1, ticks=100), arrival_ns=1_000))
    first = gate.evaluate(_observe(monitor, _frame(sequence=4, ticks=200), arrival_ns=1_100))
    second = gate.evaluate(_observe(monitor, _frame(sequence=8, ticks=300), arrival_ns=1_200))
    third = gate.evaluate(_observe(monitor, _frame(sequence=12, ticks=400), arrival_ns=1_300))

    assert (first.admission, second.admission) == (ControlAdmission.HOLD, ControlAdmission.HOLD)
    assert third.admission is ControlAdmission.OFF
    assert third.reason == "untrusted_run_exceeded"
    assert gate.is_off is True

    # A latched gate refuses even a clean frame, and reports why.
    latched = gate.evaluate(_observe(monitor, _frame(sequence=13, ticks=500), arrival_ns=1_400))
    assert latched.admission is ControlAdmission.OFF
    assert latched.reason == "latched_off"

    gate.reset()
    assert gate.is_off is False
    monitor_after_reset = AcquisitionMonitor()
    assert (
        gate.evaluate(_observe(monitor_after_reset, _frame(), arrival_ns=2_000)).admission
        is ControlAdmission.ADMIT
    )


def test_an_untrusted_frame_arriving_long_after_the_last_good_one_latches_off() -> None:
    """Staleness latches off before the escalation count would."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(TrustPolicy(max_consecutive_untrusted=10, max_stale_ns=500))

    gate.evaluate(_observe(monitor, _frame(sequence=1, ticks=100), arrival_ns=1_000))
    stale = gate.evaluate(_observe(monitor, _frame(sequence=9, ticks=200), arrival_ns=2_000))

    assert stale.admission is ControlAdmission.OFF
    assert stale.reason == "stale_beyond_bound"
    assert stale.stale_ns == 1_000


def test_silence_holds_then_latches_off_when_the_producer_stops() -> None:
    """A producer that stops sending yields no frame, so silence is polled."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(TrustPolicy(max_consecutive_untrusted=3, max_stale_ns=500))

    gate.evaluate(_observe(monitor, _frame(), arrival_ns=1_000))

    waiting = gate.evaluate_silence(1_200)
    assert waiting.admission is ControlAdmission.HOLD
    assert waiting.reason == "awaiting_frame"
    assert waiting.state is None
    assert waiting.stale_ns == 200

    gone = gate.evaluate_silence(1_600)
    assert gone.admission is ControlAdmission.OFF
    assert gone.reason == "stale_beyond_bound"
    assert gate.evaluate_silence(1_700).reason == "latched_off"


def test_silence_before_any_frame_holds_and_reports_no_age() -> None:
    """With nothing admitted yet there is no age to compare, so it holds."""
    gate = ControlTrustGate(TrustPolicy(max_stale_ns=1))

    decision = gate.evaluate_silence(10**9)

    assert decision.admission is ControlAdmission.HOLD
    assert decision.reason == "awaiting_frame"
    assert decision.stale_ns is None


def test_an_untrusted_first_frame_holds_and_reports_no_age() -> None:
    """The staleness path stays inert until something has actually been admitted."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(TrustPolicy(max_stale_ns=1))
    frame = _frame()
    frame.quality.append(
        QualityAnnotation(channel_index=0, code="artefact", severity=QualitySeverity.INVALID)
    )

    decision = gate.evaluate(_observe(monitor, frame, arrival_ns=10**9))

    assert decision.admission is ControlAdmission.HOLD
    assert decision.stale_ns is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"max_consecutive_untrusted": 0}, "max_consecutive_untrusted must be at least 1"),
        ({"max_stale_ns": 0}, "max_stale_ns must be positive"),
    ],
)
def test_a_policy_that_could_never_refuse_is_rejected(kwargs: dict[str, int], message: str) -> None:
    """A bound of zero would disable a refusal path, so construction fails."""
    with pytest.raises(ValueError, match=message):
        TrustPolicy(**kwargs)


def test_ring_overflow_delta_latches_off_until_explicit_reset() -> None:
    """Positive overflow latches OFF; zero delta delegates to silence staleness checks."""
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(TrustPolicy(max_consecutive_untrusted=3, max_stale_ns=2_000_000_000))

    with pytest.raises(ValueError, match="non-negative"):
        gate.report_ring_overflow(-1, now_ns=0)

    initial = gate.report_ring_overflow(0, now_ns=0)
    assert initial.admission is ControlAdmission.HOLD
    assert initial.reason == "awaiting_frame"
    assert gate.ring_overflow_slots == 0

    gate.evaluate(_observe(monitor, _frame(sequence=1, ticks=100), arrival_ns=1_000))
    # Zero delta carries no frame: holds while fresh and never admits on its own.
    fresh_zero = gate.report_ring_overflow(0, now_ns=1_100)
    assert fresh_zero.admission is ControlAdmission.HOLD
    assert fresh_zero.reason == "awaiting_frame"
    assert fresh_zero.stale_ns == 100

    fault = gate.report_ring_overflow(2, now_ns=1_250)
    assert fault.admission is ControlAdmission.OFF
    assert fault.reason == "ring_overflow"
    assert fault.stale_ns == 250
    assert gate.is_off is True
    assert gate.ring_overflow_slots == 2

    assert gate.report_ring_overflow(0, now_ns=1_300).reason == "latched_off"
    assert (
        gate.evaluate(_observe(monitor, _frame(sequence=2, ticks=200), arrival_ns=1_400)).admission
        is ControlAdmission.OFF
    )

    gate.reset()
    assert gate.is_off is False
    assert gate.ring_overflow_slots == 0
    assert (
        gate.evaluate(
            _observe(AcquisitionMonitor(), _frame(sequence=1, ticks=100), arrival_ns=2_000)
        ).admission
        is ControlAdmission.ADMIT
    )

    # Zero delta after staleness bound latches OFF with stale_beyond_bound.
    stale_zero = gate.report_ring_overflow(0, now_ns=20_000_002_000)
    assert stale_zero.admission is ControlAdmission.OFF
    assert stale_zero.reason == "stale_beyond_bound"
    assert gate.is_off is True


def test_trust_gate_matches_shared_rust_python_parity_vectors() -> None:
    """Python and Rust trust-gate twins agree after every event in the shared vector table."""
    vectors_path = (
        Path(__file__).resolve().parents[1] / "fixtures" / "closedloop_trust_vectors.json"
    )
    doc = json.loads(vectors_path.read_text(encoding="utf-8"))
    assert doc["schema"] == "fluctara.closedloop-trust-parity-vectors.v1"
    expected_map = {
        "admit": ControlAdmission.ADMIT,
        "hold": ControlAdmission.HOLD,
        "off": ControlAdmission.OFF,
    }

    for scenario in doc["scenarios"]:
        name = scenario["name"]
        gate = ControlTrustGate(
            TrustPolicy(
                max_consecutive_untrusted=int(scenario["max_consecutive_untrusted"]),
                max_stale_ns=int(scenario["max_stale_ms"]) * 1_000_000,
            )
        )
        monitor = AcquisitionMonitor()
        seq = 0
        for idx, event in enumerate(scenario["events"]):
            op = event["op"]
            if op == "packet":
                seq += 1
                frame = _frame(sequence=seq, ticks=seq * 100)
                quality = event["quality"]
                if quality == "warning":
                    frame.missing.append(MissingSpan(offset=0, length=1, reason="dropout"))
                elif quality == "invalid":
                    frame.quality.append(
                        QualityAnnotation(
                            channel_index=0,
                            code="artefact",
                            severity=QualitySeverity.INVALID,
                        )
                    )
                decision = gate.evaluate(
                    _observe(monitor, frame, arrival_ns=int(event["now_ms"]) * 1_000_000)
                )
                assert decision.admission is expected_map[event["expect"]], f"{name}[{idx}]"
            elif op == "silence":
                decision = gate.evaluate_silence(int(event["now_ms"]) * 1_000_000)
                assert decision.admission is expected_map[event["expect"]], f"{name}[{idx}]"
            elif op == "ring_overflow":
                decision = gate.report_ring_overflow(
                    int(event["dropped_slots"]),
                    now_ns=int(event["now_ms"]) * 1_000_000,
                )
                assert decision.admission is expected_map[event["expect"]], f"{name}[{idx}]"
            elif op == "reset":
                gate.reset()
                monitor = AcquisitionMonitor()
                seq = 0
            else:
                pytest.fail(f"Unknown parity op {op!r} in {name}[{idx}]")

            assert gate.is_off is bool(event["is_off"]), f"{name}[{idx}] is_off"
            assert gate.ring_overflow_slots == int(event["overflow_slots"]), f"{name}[{idx}] slots"
