# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivery Receipt Contract Tests
"""Cross-runtime delivery fixture, evidence-authority and privacy validation."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.delivery import (
    DELIVERY_RECEIPT_SCHEMA_V1,
    DeliveryCheckpoint,
    canonical_delivery_json,
    parse_delivery_receipt,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/delivery_receipt_v1_examples.json"
SCHEMA_PATH = ROOT / "schemas/fluctara.delivery.v1.schema.json"


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


def test_shared_fixture_parses_and_round_trips_canonically() -> None:
    """The Rust/Python fixture preserves explicit unavailable telemetry."""
    receipt = parse_delivery_receipt(_fixture())
    assert receipt.schema_id == DELIVERY_RECEIPT_SCHEMA_V1
    assert receipt.events[3].availability.value == "unavailable"
    assert {event.checkpoint for event in receipt.events} == set(DeliveryCheckpoint)
    assert parse_delivery_receipt(canonical_delivery_json(receipt)) == receipt


def test_declared_and_observed_authorities_fail_closed() -> None:
    """Control declarations and measured facts cannot cross authority layers."""
    value = _fixture()
    value["events"][0]["checkpoint"] = "delivered"
    with pytest.raises(ValidationError, match="only requested"):
        parse_delivery_receipt(value)

    value = _fixture()
    measured = value["events"][3]
    measured["availability"] = "observed"
    measured["observation_layer"] = "executor"
    measured["reason_code"] = None
    with pytest.raises(ValidationError, match="device telemetry"):
        parse_delivery_receipt(value)


def test_unavailable_evidence_cannot_carry_observed_values() -> None:
    """Missing telemetry stays absence evidence rather than fabricated output."""
    value = _fixture()
    value["events"][3]["delivery_fraction"] = 1.0
    with pytest.raises(ValidationError, match="cannot carry observed quantities"):
        parse_delivery_receipt(value)


@pytest.mark.parametrize(
    "key",
    ["waveform", "raw_samples", "signal_digest", "auth_token", "client_secret"],
)
def test_sensitive_or_waveform_metadata_keys_are_rejected(key: str) -> None:
    """The open metadata slot cannot become a waveform or secret side channel."""
    value = _fixture()
    value["events"][0]["metadata"][key] = "forbidden"
    with pytest.raises(ValidationError, match="forbidden"):
        parse_delivery_receipt(value)


def test_references_uniqueness_and_exact_integer_bound_fail_closed() -> None:
    """Unknown channels, duplicate identities and browser-unsafe time fail."""
    value = _fixture()
    value["events"][0]["channel_id"] = "unknown-channel"
    with pytest.raises(ValidationError, match="does not resolve"):
        parse_delivery_receipt(value)

    value = _fixture()
    value["events"][1]["event_id"] = value["events"][0]["event_id"]
    with pytest.raises(ValidationError, match="event IDs"):
        parse_delivery_receipt(value)

    value = _fixture()
    value["events"][0]["observed_at"]["ticks"] = 9_007_199_254_740_992
    with pytest.raises(ValidationError, match="exact cross-runtime"):
        parse_delivery_receipt(value)


def test_static_discovery_schema_pins_boundary_and_unavailable_semantics() -> None:
    """The checked-in JSON schema advertises the exact trust boundary."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$id"] == "https://schemas.fluctara.com/fluctara.delivery.v1.schema.json"
    assert schema["properties"]["schema"]["const"] == DELIVERY_RECEIPT_SCHEMA_V1
    assert schema["x-unavailable-promotes-state"] is False
    assert "does not establish physical effect" in schema["x-fluctara-boundary"]


def test_clock_correction_reference_is_exactly_aligned() -> None:
    """Correction references cannot be attached to unaligned evidence."""
    value = copy.deepcopy(_fixture())
    value["events"][1]["clock_alignment"]["state"] = "unaligned"
    with pytest.raises(ValidationError, match="correction_ref"):
        parse_delivery_receipt(value)


def test_authority_layers_reason_codes_metric_locality_and_receipt_uniqueness() -> None:
    """Every remaining DeliveryEvent and DeliveryReceipt validation rule fails closed."""
    wrong_declared_layer = copy.deepcopy(_fixture())
    wrong_declared_layer["events"][0]["observation_layer"] = "scheduler"
    with pytest.raises(ValidationError, match="wrong authority layer"):
        parse_delivery_receipt(wrong_declared_layer)

    wrong_delivered_layer = copy.deepcopy(_fixture())
    delivered_event = next(
        ev for ev in wrong_delivered_layer["events"] if ev["checkpoint"] == "delivered"
    )
    delivered_event["observation_layer"] = "host_observer"
    with pytest.raises(ValidationError, match="delivered evidence requires executor"):
        parse_delivery_receipt(wrong_delivered_layer)

    unavailable_no_reason = copy.deepcopy(_fixture())
    unavailable_no_reason["events"][3]["reason_code"] = None
    with pytest.raises(ValidationError, match="unavailable evidence requires a reason_code"):
        parse_delivery_receipt(unavailable_no_reason)

    incident_no_reason = copy.deepcopy(_fixture())
    dropped_event = next(ev for ev in incident_no_reason["events"] if ev["checkpoint"] == "dropped")
    dropped_event["reason_code"] = None
    with pytest.raises(ValidationError, match="incident checkpoints require a reason_code"):
        parse_delivery_receipt(incident_no_reason)

    delay_on_non_delayed = copy.deepcopy(_fixture())
    delay_on_non_delayed["events"][0]["delay_ns"] = 1_000
    with pytest.raises(ValidationError, match="delay_ns is valid only for delayed"):
        parse_delivery_receipt(delay_on_non_delayed)

    clipped_on_non_clipped = copy.deepcopy(_fixture())
    clipped_on_non_clipped["events"][0]["clipped_samples"] = 4
    with pytest.raises(ValidationError, match="clipped_samples is valid only for clipped"):
        parse_delivery_receipt(clipped_on_non_clipped)

    fraction_on_requested = copy.deepcopy(_fixture())
    fraction_on_requested["events"][0]["delivery_fraction"] = 0.5
    with pytest.raises(ValidationError, match="delivery_fraction is valid only"):
        parse_delivery_receipt(fraction_on_requested)

    dup_channels = copy.deepcopy(_fixture())
    dup_channels["expected_channel_ids"].append(dup_channels["expected_channel_ids"][0])
    with pytest.raises(ValidationError, match="expected channel IDs must be unique"):
        parse_delivery_receipt(dup_channels)

    dup_idem = copy.deepcopy(_fixture())
    dup_idem["events"][1]["idempotency_key"] = dup_idem["events"][0]["idempotency_key"]
    with pytest.raises(ValidationError, match="event idempotency keys must be unique"):
        parse_delivery_receipt(dup_idem)

    no_sequence = copy.deepcopy(_fixture())
    no_sequence["events"][0]["observed_at"]["sequence"] = None
    parsed = parse_delivery_receipt(no_sequence)
    assert parsed.events[0].observed_at.sequence is None
