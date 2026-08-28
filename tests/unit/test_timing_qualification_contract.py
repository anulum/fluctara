# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Timing Qualification Contract Tests
"""Closed-wire, provenance and digest tests for timing qualification."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.contracts.timing_qualification import (
    MAX_WIRE_INTEGER,
    StageTimingResult,
    TimestampAuthority,
    TimingBudget,
    TimingFaultInjection,
    TimingObservation,
    TimingQualificationReport,
    TimingQualificationRequest,
    TimingResultState,
    TimingStage,
    canonical_timing_report_json,
    parse_timing_report,
    timing_observation_latency_ns,
    timing_report_digest,
)
from fluctara.timing import analyze_timing

FIXTURE = Path("tests/fixtures/timing_qualification_v1_examples.json")
SCHEMA = Path("schemas/fluctara.timing-qualification.v1.schema.json")


def _payload() -> dict[str, Any]:
    return cast(dict[str, Any], deepcopy(json.loads(FIXTURE.read_text())["request"]))


def _request() -> TimingQualificationRequest:
    return TimingQualificationRequest.model_validate(_payload())


def _error(model: type[Any], payload: dict[str, Any], text: str) -> None:
    with pytest.raises(ValidationError, match=text):
        model.model_validate(payload)


def test_round_trip_and_canonical_digest() -> None:
    request = _request()
    report = analyze_timing(request)
    encoded = canonical_timing_report_json(report)

    assert request.observed_at.isoformat() == "2026-08-27T12:00:00+00:00"
    assert parse_timing_report(encoded) == report
    assert parse_timing_report(encoded.encode()) == report
    assert parse_timing_report(report.model_dump(by_alias=True)) == report
    assert timing_report_digest(report) == report.report_sha256
    assert '"schema":"fluctara.timing-qualification.v1"' in encoded


def test_partner_schema_accepts_the_canonical_report() -> None:
    schema = json.loads(SCHEMA.read_text())
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    ).validate(analyze_timing(_request()).model_dump(mode="json", by_alias=True))
    assert schema["$id"] == (
        "https://schemas.fluctara.com/fluctara.timing-qualification.v1.schema.json"
    )


def test_budget_requires_complete_ordered_stage_inventory() -> None:
    payload = _payload()["budget"]
    payload["thresholds"] = list(reversed(payload["thresholds"]))
    _error(TimingBudget, payload, "complete stage order")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"authority": "unavailable", "unavailable_reason": "lost"}, "cannot carry timestamps"),
        (
            {
                "authority": "unavailable",
                "started_at": None,
                "completed_at": None,
                "tick_period_numerator_ns": None,
                "tick_period_denominator": None,
            },
            "requires a reason",
        ),
        (
            {
                "authority": "unavailable",
                "started_at": None,
                "completed_at": None,
                "unavailable_reason": "lost",
            },
            "cannot carry a tick period",
        ),
        (
            {
                "authority": "unavailable",
                "started_at": None,
                "completed_at": None,
                "tick_period_numerator_ns": None,
                "tick_period_denominator": None,
                "unavailable_reason": "lost",
                "correction_ref": "mapping.1",
            },
            "cannot carry clock correction",
        ),
        ({"completed_at": None}, "requires start and completion"),
        ({"tick_period_numerator_ns": None}, "requires an exact tick period"),
        ({"unavailable_reason": "not absent"}, "cannot carry an unavailable reason"),
        ({"completed_at.epoch_id": "epoch.2"}, "one aligned clock epoch"),
        ({"completed_at.ticks": 999}, "cannot precede"),
        ({"started_at.ticks": 0, "completed_at.ticks": MAX_WIRE_INTEGER + 1}, "safe wire range"),
        (
            {
                "started_at.uncertainty_ns": MAX_WIRE_INTEGER,
                "completed_at.uncertainty_ns": 1,
            },
            "uncertainty exceeds",
        ),
        ({"authority": "inferred"}, "requires a correction reference"),
        (
            {"authority": "inferred", "correction_ref": "mapping.1"},
            "corrected-estimate timestamps",
        ),
        ({"correction_ref": "mapping.1"}, "cannot cite an inference correction"),
    ],
)
def test_observation_authority_is_fail_closed(
    change: dict[str, Any],
    message: str,
) -> None:
    payload = _payload()["observations"][0]
    for dotted, value in change.items():
        target = payload
        parts = dotted.split(".")
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = value
    _error(TimingObservation, payload, message)


def test_inferred_observation_requires_corrected_timepoints() -> None:
    payload = _payload()["observations"][0]
    payload.update(authority="inferred", correction_ref="mapping.1")
    for field in ("started_at", "completed_at"):
        payload[field].update(
            role="experiment_corrected",
            origin="corrected_estimate",
        )
    observation = TimingObservation.model_validate(payload)
    assert observation.correction_ref == "mapping.1"


def test_unavailable_observation_has_no_latency() -> None:
    observation = TimingObservation(
        trace_id="trace.absent",
        stage=TimingStage.SENSOR_TO_FRAME,
        authority=TimestampAuthority.UNAVAILABLE,
        unavailable_reason="source interval was not observed",
    )
    assert timing_observation_latency_ns(observation) is None


@pytest.mark.parametrize(
    ("detected", "reference"),
    [(True, None), (False, "receipt.1")],
)
def test_fault_detection_receipt_is_exact(detected: bool, reference: str | None) -> None:
    payload = _payload()["fault_injections"][0]
    payload.update(detected=detected, detection_ref=reference)
    _error(TimingFaultInjection, payload, "exactly one detection reference")


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        ("naive-observed", "require a UTC offset"),
        ("naive-expires", "require a UTC offset"),
        ("expiry-order", "expiry must follow"),
        ("duplicate-observation", "one observation per timing stage"),
        ("duplicate-injection", "ids must be unique"),
        ("unknown-injection-trace", "trace is absent"),
    ],
)
def test_campaign_invariants(mutate: str, message: str) -> None:
    payload = _payload()
    if mutate == "naive-observed":
        payload["observed_at"] = "2026-08-27T12:00:00"
    elif mutate == "naive-expires":
        payload["expires_at"] = "2026-09-26T12:00:00"
    elif mutate == "expiry-order":
        payload["expires_at"] = payload["observed_at"]
    elif mutate == "duplicate-observation":
        payload["observations"].append(deepcopy(payload["observations"][0]))
    elif mutate == "duplicate-injection":
        payload["fault_injections"].append(deepcopy(payload["fault_injections"][0]))
    else:
        payload["fault_injections"][0]["trace_id"] = "trace.unknown"
    _error(TimingQualificationRequest, payload, message)


def test_stage_result_requires_complete_authority_census_and_limitations() -> None:
    result = analyze_timing(_request()).stages[0]
    payload = result.model_dump()
    payload["measured_count"] = 0
    _error(StageTimingResult, payload, "authority counts")

    payload = result.model_dump()
    payload["limitations"] = ["false limitation"]
    _error(StageTimingResult, payload, "within-budget timing cannot")

    payload = result.model_dump()
    payload.update(state=TimingResultState.INSUFFICIENT_EVIDENCE, limitations=[])
    _error(StageTimingResult, payload, "requires limitations")


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        ("stage-order", "complete stage order"),
        ("trace-count", "account for every trace"),
        ("naive-observed", "require a UTC offset"),
        ("naive-expires", "require a UTC offset"),
        ("expiry-order", "expiry must follow"),
        ("digest", "digest does not match"),
    ],
)
def test_report_rejects_tampering(mutate: str, message: str) -> None:
    payload = analyze_timing(_request()).model_dump(mode="json", by_alias=True)
    if mutate == "stage-order":
        payload["stages"] = list(reversed(payload["stages"]))
    elif mutate == "trace-count":
        payload["trace_count"] = 2
    elif mutate == "naive-observed":
        payload["observed_at"] = "2026-08-27T12:00:00"
    elif mutate == "naive-expires":
        payload["expires_at"] = "2026-09-26T12:00:00"
    elif mutate == "expiry-order":
        payload["expires_at"] = payload["observed_at"]
    else:
        payload["report_sha256"] = "0" * 64
    _error(TimingQualificationReport, payload, message)


def test_closed_models_reject_unknown_fields() -> None:
    payload = _payload()
    payload["undeclared"] = True
    _error(TimingQualificationRequest, payload, "Extra inputs are not permitted")
