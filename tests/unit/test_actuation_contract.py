# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actuation Intent and Intervention IR Contract Tests
"""Production-boundary tests for versioned multimodal actuation contracts."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.actuation import (
    ACTUATION_INTENT_SCHEMA_V1,
    INTERVENTION_IR_SCHEMA_V1,
    MAX_EXTENSION_DEPTH,
    MAX_WIRE_INTEGER,
    ActuationIntent,
    DeliveryMode,
    InterventionIR,
    LimitCertainty,
    canonical_contract_json,
    parse_actuation_contract,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/actuation_contract_v1_examples.json"
SCHEMA_PATH = ROOT / "schemas/fluctara.actuation.v1.schema.json"


def _fixtures() -> list[dict[str, Any]]:
    """Load independent copies of the shared Rust/Python wire fixtures."""
    return cast(
        list[dict[str, Any]],
        json.loads(FIXTURE_PATH.read_text(encoding="utf-8")),
    )


def test_shared_multimodal_fixtures_parse_and_round_trip() -> None:
    """Intent and deterministic IR preserve the canonical multimodal wire data."""
    contracts = [parse_actuation_contract(item) for item in _fixtures()]
    assert isinstance(contracts[0], ActuationIntent)
    assert isinstance(contracts[1], InterventionIR)
    assert contracts[0].schema_id == ACTUATION_INTENT_SCHEMA_V1
    assert contracts[1].schema_id == INTERVENTION_IR_SCHEMA_V1
    for contract in contracts:
        wire = canonical_contract_json(contract)
        decoded = parse_actuation_contract(wire)
        assert decoded.model_dump(by_alias=True) == contract.model_dump(by_alias=True)


def test_future_modality_is_preserved_only_with_explicit_fallback() -> None:
    """The intent reports unknown output without upgrading it to support."""
    intent = parse_actuation_contract(_fixtures()[0])
    assert isinstance(intent, ActuationIntent)
    assert intent.unsupported_modalities() == ["olfactory_future"]
    assert intent.__pydantic_extra__ == {"fixture_revision": 1}


def test_fixture_compiler_digests_bind_exact_inputs() -> None:
    """The IR binds the canonical intent and explicit empty fixture config."""
    values = _fixtures()
    intent = parse_actuation_contract(values[0])
    intervention = parse_actuation_contract(values[1])
    assert isinstance(intent, ActuationIntent)
    assert isinstance(intervention, InterventionIR)
    intent_digest = hashlib.sha256(canonical_contract_json(intent).encode()).hexdigest()
    empty_config_digest = hashlib.sha256(b"{}").hexdigest()
    assert intervention.compiler.source_intent_digest == f"sha256:{intent_digest}"
    assert intervention.compiler.configuration_digest == f"sha256:{empty_config_digest}"


def test_unknown_live_modality_and_unknown_live_limit_fail_closed() -> None:
    """Unknown modality or certainty cannot become a live command."""
    value = _fixtures()[1]
    future = next(
        channel for channel in value["channels"] if channel["modality_id"] == "olfactory_future"
    )
    future["delivery_mode"] = DeliveryMode.LIVE_OUTPUT.value
    with pytest.raises(ValidationError, match="live output requires"):
        parse_actuation_contract(value)

    value = _fixtures()[1]
    audio = next(channel for channel in value["channels"] if channel["modality_id"] == "audio_air")
    audio["limits"][0]["certainty"] = LimitCertainty.UNKNOWN.value
    with pytest.raises(ValidationError, match="live output requires"):
        parse_actuation_contract(value)


def test_active_sensing_and_electrical_site_rules_fail_closed() -> None:
    """Active emission and prohibited electrical placements remain structural gates."""
    value = _fixtures()[0]
    active = next(
        channel for channel in value["channels"] if channel["modality_id"] == "active_sensing"
    )
    active["emitted_energy_modality_id"] = None
    with pytest.raises(ValidationError, match="active sensing"):
        parse_actuation_contract(value)

    value = _fixtures()[0]
    electrical = next(
        channel for channel in value["channels"] if channel["modality_id"] == "electrical_surface"
    )
    electrical["site"]["placement"] = "transcerebral"
    with pytest.raises(ValidationError, match="electrical surface"):
        parse_actuation_contract(value)


def test_schedule_routes_and_mixed_coupling_fail_closed() -> None:
    """Overlaps, duplicate endpoints, and unqualified mixed groups are rejected."""
    value = _fixtures()[1]
    audio = next(channel for channel in value["channels"] if channel["modality_id"] == "audio_air")
    overlap = copy.deepcopy(audio["segments"][0])
    overlap["segment_id"] = "audio-overlap"
    overlap["offset_ns"] = 1
    audio["segments"].append(overlap)
    with pytest.raises(ValidationError, match="overlap"):
        parse_actuation_contract(value)

    value = _fixtures()[1]
    visual = next(
        channel for channel in value["channels"] if channel["modality_id"] == "visual_display"
    )
    audio = next(channel for channel in value["channels"] if channel["modality_id"] == "audio_air")
    visual["route"]["device_profile_id"] = audio["route"]["device_profile_id"]
    visual["route"]["actuator_id"] = audio["route"]["actuator_id"]
    visual["route"]["physical_channel_ids"] = ["left"]
    with pytest.raises(ValidationError, match="endpoints"):
        parse_actuation_contract(value)

    value = _fixtures()[1]
    value["coupling_groups"][0]["combination_profile_id"] = None
    with pytest.raises(ValidationError, match="mixed coupling"):
        parse_actuation_contract(value)


def test_reference_version_and_extension_bounds_fail_closed() -> None:
    """Unresolved references, schema drift, and excessive future data are rejected."""
    value = _fixtures()[0]
    value["constraints"][0]["policy_ref_id"] = "missing-policy"
    with pytest.raises(ValidationError, match="unresolved reference"):
        parse_actuation_contract(value)

    value = _fixtures()[1]
    value["schema"] = "fluctara.intervention-ir.v2"
    with pytest.raises(ValidationError, match="literal_error"):
        parse_actuation_contract(value)

    value = _fixtures()[0]
    nested: object = 0
    for _ in range(MAX_EXTENSION_DEPTH + 1):
        nested = {"nested": nested}
    value["future"] = nested
    with pytest.raises(ValidationError, match="complexity"):
        parse_actuation_contract(value)

    value = _fixtures()[0]
    value["duration_ns"] = MAX_WIRE_INTEGER + 1
    with pytest.raises(ValidationError, match="less than or equal"):
        parse_actuation_contract(value)


def test_static_discovery_schema_names_contracts_bounds_and_boundary() -> None:
    """The checked-in schema exposes both exact versions and fail-closed limits."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$id"] == "https://schemas.fluctara.com/fluctara.actuation.v1.schema.json"
    assert schema["x-fluctara-schemas"] == [
        ACTUATION_INTENT_SCHEMA_V1,
        INTERVENTION_IR_SCHEMA_V1,
    ]
    assert schema["x-maximums"]["channels"] == 256
    assert schema["x-unsupported-live-output"] == "reject"
    assert schema["x-boundary"].startswith("schema support does not imply hardware")
