# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Timing Truth Analysis Tests
"""Deterministic budget, phase-boundary and failure-injection analysis tests."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.timing_qualification import (
    MAX_WIRE_INTEGER,
    TimingQualificationRequest,
    TimingResultState,
    TimingStage,
)
from fluctara.timing import TimingAnalysisError, analyze_timing

FIXTURE = Path("tests/fixtures/timing_qualification_v1_examples.json")


def _payload() -> dict[str, Any]:
    return cast(dict[str, Any], deepcopy(json.loads(FIXTURE.read_text())["request"]))


def _analyze(payload: dict[str, Any] | None = None) -> Any:
    return analyze_timing(TimingQualificationRequest.model_validate(payload or _payload()))


def test_complete_instrumented_trace_is_within_budget_and_deterministic() -> None:
    payload = _payload()
    payload["phase"] = "instrumented"
    first = _analyze(payload)
    second = _analyze(payload)

    assert first == second
    assert first.report_id.startswith("timing-report.")
    assert first.total.state is TimingResultState.WITHIN_BUDGET
    assert first.total.maximum_latency_ns == 800
    assert first.total.p95_latency_ns == 800
    assert first.total.maximum_uncertainty_ns == 160
    assert all(item.state is TimingResultState.WITHIN_BUDGET for item in first.stages)
    assert sum(item.detected_faults for item in first.stages) == 5


@pytest.mark.parametrize(
    ("phase", "first_insufficient"),
    [("replay", TimingStage.ACTUATOR), ("loopback", TimingStage.PHYSICAL_OUTPUT)],
)
def test_noninstrumented_phase_never_qualifies_physical_delivery(
    phase: str,
    first_insufficient: TimingStage,
) -> None:
    payload = _payload()
    payload["phase"] = phase
    report = _analyze(payload)

    assert report.total.state is TimingResultState.INSUFFICIENT_EVIDENCE
    boundary = next(item for item in report.stages if item.stage is first_insufficient)
    assert boundary.state is TimingResultState.INSUFFICIENT_EVIDENCE
    assert phase in " ".join(boundary.limitations)


def test_inferred_and_missing_intervals_remain_explicit() -> None:
    payload = _payload()
    inferred = payload["observations"][0]
    inferred.update(authority="inferred", correction_ref="mapping.alpha")
    for field in ("started_at", "completed_at"):
        inferred[field].update(role="experiment_corrected", origin="corrected_estimate")
    payload["observations"][1].update(
        authority="unavailable",
        started_at=None,
        completed_at=None,
        tick_period_numerator_ns=None,
        tick_period_denominator=None,
        unavailable_reason="clock epoch reset",
    )
    payload["observations"].pop()
    report = _analyze(payload)

    assert report.stages[0].inferred_count == 1
    assert report.stages[1].unavailable_count == 1
    assert report.stages[-1].unavailable_count == 1
    assert report.stages[1].maximum_latency_ns is None
    assert report.total.maximum_latency_ns is None
    assert report.total.state is TimingResultState.EXCEEDS_BUDGET


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("latency", 1001, "maximum latency"),
        ("uncertainty", 101, "maximum uncertainty"),
        ("drift_ppb", 51, "clock drift"),
        ("stall_ns", 201, "stall duration"),
        ("buffering_ns", 301, "buffering duration"),
    ],
)
def test_each_stage_threshold_fails_closed(field: str, value: int, message: str) -> None:
    payload = _payload()
    observation = payload["observations"][0]
    if field == "latency":
        observation["completed_at"]["ticks"] = observation["started_at"]["ticks"] + value
    elif field == "uncertainty":
        observation["completed_at"]["uncertainty_ns"] = value - 10
    else:
        observation[field] = value
    report = _analyze(payload)

    assert report.stages[0].state is TimingResultState.EXCEEDS_BUDGET
    assert message in " ".join(report.stages[0].limitations)
    assert report.total.state is TimingResultState.EXCEEDS_BUDGET


def test_trace_loss_and_minimum_count_are_separate_limitations() -> None:
    payload = _payload()
    second = deepcopy(payload["observations"])
    for observation in second:
        observation["trace_id"] = "trace.2"
        observation["started_at"]["ticks"] += 1000
        observation["completed_at"]["ticks"] += 1000
    payload["observations"].extend(second)
    payload["observations"] = [
        item
        for item in payload["observations"]
        if not (item["trace_id"] == "trace.2" and item["stage"] == "sensor_to_frame")
    ]
    payload["budget"]["thresholds"][0]["minimum_observations"] = 2
    report = _analyze(payload)

    first = report.stages[0]
    assert first.loss_fraction == 0.5
    assert first.state is TimingResultState.EXCEEDS_BUDGET
    assert "trace loss" in " ".join(first.limitations)
    assert "minimum" in " ".join(first.limitations)


def test_undetected_fault_and_incomplete_fault_roster_fail_closed() -> None:
    payload = _payload()
    payload["fault_injections"][0].update(detected=False, detection_ref=None)
    payload["fault_injections"].pop()
    report = _analyze(payload)

    assert report.stages[1].undetected_faults == 1
    assert report.stages[1].state is TimingResultState.EXCEEDS_BUDGET
    assert "clock_reset" in " ".join(report.total.limitations)


def test_missing_fault_roster_alone_is_inconclusive() -> None:
    payload = _payload()
    payload["fault_injections"] = []
    report = _analyze(payload)

    assert report.total.state is TimingResultState.INSUFFICIENT_EVIDENCE
    assert "drift" in " ".join(report.total.limitations)


@pytest.mark.parametrize(
    "budget_field",
    ["maximum_total_latency_ns", "maximum_total_uncertainty_ns"],
)
def test_total_threshold_is_enforced(budget_field: str) -> None:
    payload = _payload()
    payload["budget"][budget_field] = 1
    report = _analyze(payload)

    assert report.total.state is TimingResultState.EXCEEDS_BUDGET
    assert "end-to-end" in " ".join(report.total.limitations)


def test_report_id_override_and_nearest_rank_p95() -> None:
    payload = _payload()
    payload["report_id"] = "timing-report.owner-selected"
    base_trace = deepcopy(payload["observations"])
    for number, latency in enumerate(range(10, 210, 10), start=2):
        trace = deepcopy(base_trace)
        for observation in trace:
            observation["trace_id"] = f"trace.{number}"
            observation["completed_at"]["ticks"] = observation["started_at"]["ticks"] + latency
        payload["observations"].extend(trace)
    report = _analyze(payload)

    assert report.report_id == "timing-report.owner-selected"
    assert report.trace_count == 21
    assert report.stages[0].p95_latency_ns == 190


def test_conservative_sum_rejects_unrepresentable_wire_value() -> None:
    payload = _payload()
    for index, observation in enumerate(payload["observations"]):
        observation["started_at"]["ticks"] = 0
        observation["completed_at"]["ticks"] = MAX_WIRE_INTEGER // 8 + index + 1
    with pytest.raises(TimingAnalysisError, match="total latency"):
        _analyze(payload)


def test_negative_drift_uses_absolute_magnitude() -> None:
    payload = _payload()
    payload["observations"][0]["drift_ppb"] = -51
    report = _analyze(payload)
    assert report.stages[0].maximum_absolute_drift_ppb == 51


def test_rational_tick_period_is_conservatively_converted_to_nanoseconds() -> None:
    payload = _payload()
    payload["phase"] = "instrumented"
    payload["observations"][0].update(
        tick_period_numerator_ns=3,
        tick_period_denominator=2,
    )
    report = _analyze(payload)
    assert report.stages[0].maximum_latency_ns == 150
    assert report.total.maximum_latency_ns == 850


def test_replay_cannot_turn_non_authoritative_values_into_a_physical_failure() -> None:
    payload = _payload()
    physical = payload["observations"][-2]
    physical["completed_at"]["ticks"] = physical["started_at"]["ticks"] + 1001
    report = _analyze(payload)

    assert report.stages[-2].state is TimingResultState.INSUFFICIENT_EVIDENCE
    assert "cannot establish" in " ".join(report.stages[-2].limitations)
    assert report.total.state is TimingResultState.INSUFFICIENT_EVIDENCE
