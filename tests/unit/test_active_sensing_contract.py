# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Active-Sensing Contract Tests
"""Real public-boundary tests for active-sensing wire contracts."""

from __future__ import annotations

import json
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.contracts.active_sensing import (
    ActiveSensingAdmissionResult,
    ActiveSensingObservation,
    ActiveSensingPlan,
    active_sensing_digest,
    canonical_active_sensing_json,
    parse_active_sensing_contract,
)

FIXTURE_PATH = Path("tests/fixtures/active_sensing_v1_examples.json")
SCHEMA_PATH = Path("schemas/fluctara.active-sensing.v1.schema.json")


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load shared Python/Rust wire examples."""

    return cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text()))


def test_shared_wire_examples_parse_from_mapping_json_and_bytes(
    examples: dict[str, Any],
) -> None:
    """Exercise every public parser input and schema discriminator."""

    expected = {
        "plan": ActiveSensingPlan,
        "accepted_admission": ActiveSensingAdmissionResult,
        "rejected_admission": ActiveSensingAdmissionResult,
        "observation": ActiveSensingObservation,
    }
    for key, contract_type in expected.items():
        payload = examples[key]
        assert isinstance(parse_active_sensing_contract(payload), contract_type)
        encoded = json.dumps(payload)
        assert isinstance(parse_active_sensing_contract(encoded), contract_type)
        assert isinstance(parse_active_sensing_contract(encoded.encode()), contract_type)


def test_canonical_json_and_digests_bind_shared_evidence(
    examples: dict[str, Any],
) -> None:
    """Keep canonical JSON and cross-record digests stable."""

    plan = ActiveSensingPlan.model_validate(examples["plan"])
    admission = ActiveSensingAdmissionResult.model_validate(examples["accepted_admission"])
    observation = ActiveSensingObservation.model_validate(examples["observation"])
    assert json.loads(canonical_active_sensing_json(plan)) == examples["plan"]
    assert active_sensing_digest(plan) == admission.plan_sha256
    assert active_sensing_digest(admission) == observation.admission_sha256


def test_generated_json_schema_accepts_all_shared_contracts(
    examples: dict[str, Any],
) -> None:
    """Validate fixtures with the published Draft 2020-12 schema."""

    schema = json.loads(SCHEMA_PATH.read_text())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    for key in ("plan", "accepted_admission", "rejected_admission", "observation"):
        validator.validate(examples[key])


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (
            lambda data: data["acquisition_windows"][0].update(
                blanking_ns=1_000_000_000,
                recovery_ns=1_000_000_000,
            ),
            "blanking and recovery",
        ),
        (
            lambda data: data["budgets"][0].update(
                duty_window_ns=10,
                maximum_on_time_ns=11,
            ),
            "maximum on-time",
        ),
        (
            lambda data: data["budgets"][0].update(
                planned_exposure=2.0,
            ),
            "planned exposure",
        ),
        (
            lambda data: data["bindings"].append(deepcopy(data["bindings"][0])),
            "binding_id must be unique",
        ),
        (
            lambda data: data["budgets"].clear(),
            "at least 1 item",
        ),
        (
            lambda data: data["acquisition_windows"][0].update(binding_id="binding.unknown"),
            "unknown binding",
        ),
    ],
)
def test_plan_rejects_ambiguous_or_unbounded_composition(
    examples: dict[str, Any],
    mutation: Callable[[dict[str, Any]], None],
    message: str,
) -> None:
    """Reject malformed local bounds and unresolved identities."""

    payload = deepcopy(examples["plan"])
    mutation(payload)
    with pytest.raises(ValidationError, match=message):
        ActiveSensingPlan.model_validate(payload)


@pytest.mark.parametrize(
    "rule",
    [
        {
            "active_channel_id": "active.optical",
            "concurrent_channel_id": "audio.concurrent",
            "allowed": True,
            "calibration_ref": None,
        },
        {
            "active_channel_id": "active.optical",
            "concurrent_channel_id": "active.optical",
            "allowed": False,
            "calibration_ref": None,
        },
    ],
)
def test_interference_rules_are_explicit_and_calibration_bound(
    examples: dict[str, Any], rule: dict[str, object]
) -> None:
    """Reject overlap decisions that are self-referential or uncalibrated."""

    payload = deepcopy(examples["plan"])
    payload["interference_rules"] = [rule]
    with pytest.raises(ValidationError):
        ActiveSensingPlan.model_validate(payload)


def test_every_binding_requires_exactly_one_budget_and_window(
    examples: dict[str, Any],
) -> None:
    """Reject orphan budgets and bindings without complete local composition."""

    payload = deepcopy(examples["plan"])
    payload["budgets"][0]["binding_id"] = "binding.unknown"
    with pytest.raises(ValidationError, match="emission budget references"):
        ActiveSensingPlan.model_validate(payload)

    payload = deepcopy(examples["plan"])
    second = deepcopy(payload["bindings"][0])
    second["binding_id"] = "binding.second"
    payload["bindings"].append(second)
    with pytest.raises(ValidationError, match="every active-sensing binding requires one emission"):
        ActiveSensingPlan.model_validate(payload)

    payload = deepcopy(examples["plan"])
    second = deepcopy(payload["bindings"][0])
    second["binding_id"] = "binding.second"
    payload["bindings"].append(second)
    second_budget = deepcopy(payload["budgets"][0])
    second_budget["binding_id"] = "binding.second"
    payload["budgets"].append(second_budget)
    with pytest.raises(ValidationError, match="requires an acquisition window"):
        ActiveSensingPlan.model_validate(payload)


@pytest.mark.parametrize("key", ["accepted_admission", "rejected_admission"])
def test_admission_outcomes_are_mutually_exclusive(examples: dict[str, Any], key: str) -> None:
    """Reject result payloads that mix accepted and rejected state."""

    payload = deepcopy(examples[key])
    if key == "accepted_admission":
        payload["admission_id"] = None
    else:
        payload["rejections"] = []
    with pytest.raises(ValidationError):
        ActiveSensingAdmissionResult.model_validate(payload)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data["channel_evidence"][0].update(
            availability="observed", delivery_event_ids=[]
        ),
        lambda data: data["channel_evidence"][0].update(
            availability="unavailable", reason_code=None
        ),
        lambda data: data["channel_evidence"][0].update(
            availability="declared", reason_code="telemetry.missing"
        ),
        lambda data: data.update(frame_evidence=[]),
        lambda data: data.update(
            measurement_attribution="unavailable",
        ),
        lambda data: data.update(fallback_applied=True, fallback_mode=None),
        lambda data: data.update(stop_reason="permission.lost"),
    ],
)
def test_observation_cannot_promote_missing_evidence(
    examples: dict[str, Any], mutation: Callable[[dict[str, Any]], None]
) -> None:
    """Keep declared, unavailable, fallback, and attributed states distinct."""

    payload = deepcopy(examples["observation"])
    mutation(payload)
    with pytest.raises(ValidationError):
        ActiveSensingObservation.model_validate(payload)


def test_frame_evidence_requires_one_ordered_clock_epoch(
    examples: dict[str, Any],
) -> None:
    """Reject acquisition windows that cross clock epochs."""

    payload = deepcopy(examples["observation"])
    payload["frame_evidence"][0]["window_end"]["epoch_id"] = "device.boot.2"
    with pytest.raises(ValidationError, match="one clock epoch"):
        ActiveSensingObservation.model_validate(payload)


def test_unavailable_and_declared_channel_evidence_validate_without_promotion(
    examples: dict[str, Any],
) -> None:
    """Permit explicit lower-authority states only with their exact fields."""

    payload = deepcopy(examples["observation"])
    payload["measurement_attribution"] = "unattributed"
    payload["frame_evidence"] = []
    payload["channel_evidence"][0].update(
        availability="declared",
        delivery_event_ids=[],
        reason_code=None,
    )
    ActiveSensingObservation.model_validate(payload)

    payload["channel_evidence"][0].update(
        availability="unavailable",
        reason_code="telemetry.missing",
    )
    ActiveSensingObservation.model_validate(payload)

    payload["channel_evidence"][0]["delivery_event_ids"] = ["event.invalid"]
    with pytest.raises(ValidationError, match="unavailable emission"):
        ActiveSensingObservation.model_validate(payload)


def test_unknown_schema_and_extra_keys_fail_closed(examples: dict[str, Any]) -> None:
    """Reject unsupported schema versions and undeclared wire fields."""

    payload = deepcopy(examples["plan"])
    payload["schema"] = "fluctara.active-sensing-plan.v2"
    with pytest.raises(ValidationError):
        parse_active_sensing_contract(payload)
    payload = deepcopy(examples["plan"])
    payload["secret_token"] = "forbidden"
    with pytest.raises(ValidationError, match="Extra inputs"):
        parse_active_sensing_contract(payload)
