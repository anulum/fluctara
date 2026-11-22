# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Package Contract Tests
"""Content identity, signatures, migration, rollback, and package bounds."""

from __future__ import annotations

import base64
import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError

from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    ProtocolCompilationRequest,
    ProtocolPackageV1,
    canonical_protocol_package_json,
    migrate_protocol_package_v0,
    protocol_package_digest,
    rollback_protocol_package_v1,
)

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_fixture_hash_and_canonical_round_trip(examples: dict[str, Any]) -> None:
    package = ProtocolPackageV1.model_validate(examples["package_v1"])
    assert package.package_sha256 == protocol_package_digest(package)
    assert json.loads(canonical_protocol_package_json(package)) == examples["package_v1"]


def test_migration_and_rollback_preserve_package_body(examples: dict[str, Any]) -> None:
    legacy = LegacyProtocolPackageV0.model_validate(examples["legacy_v0"])
    migrated = migrate_protocol_package_v0(legacy)
    assert migrated == ProtocolPackageV1.model_validate(examples["package_v1"])
    assert rollback_protocol_package_v1(migrated) == legacy


def test_tampered_package_hash_fails_closed(examples: dict[str, Any]) -> None:
    tampered = deepcopy(examples["package_v1"])
    tampered["goals"] = ["different-goal"]
    with pytest.raises(ValidationError, match="does not authenticate"):
        ProtocolPackageV1.model_validate(tampered)


def test_optional_ed25519_signature_authenticates_package(examples: dict[str, Any]) -> None:
    package_data = deepcopy(examples["package_v1"])
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    digest = package_data["package_sha256"]
    package_data["signature"] = {
        "algorithm": "ed25519",
        "key_id": "fixture-key",
        "public_key_b64": base64.b64encode(public_key).decode(),
        "signature_b64": base64.b64encode(private_key.sign(bytes.fromhex(digest))).decode(),
        "signed_sha256": digest,
    }
    assert ProtocolPackageV1.model_validate(package_data).signature is not None
    package_data["signature"]["signed_sha256"] = "0" * 64
    with pytest.raises(ValidationError, match="signature"):
        ProtocolPackageV1.model_validate(package_data)


def test_adaptation_and_resource_bounds_fail_at_package_boundary(
    examples: dict[str, Any],
) -> None:
    unsafe = deepcopy(examples["legacy_v0"])
    unsafe["allowed_adaptations"][0]["maximum"] = 0.05
    with pytest.raises(ValidationError, match="inside one declared safety limit"):
        LegacyProtocolPackageV0.model_validate(unsafe)

    oversized = deepcopy(examples["legacy_v0"])
    oversized["compiler"]["max_assets"] = 0
    with pytest.raises(ValidationError, match="assets exceed"):
        LegacyProtocolPackageV0.model_validate(oversized)

    misleading_fallback = deepcopy(examples["legacy_v0"])
    misleading_fallback["fallback"]["mode"] = "non_actuating_artifact"
    with pytest.raises(ValidationError, match="fallback.mode"):
        LegacyProtocolPackageV0.model_validate(misleading_fallback)


def test_non_actuating_artifact_requires_no_capability_binding(
    examples: dict[str, Any],
) -> None:
    payload = deepcopy(examples["legacy_v0"])
    channel = payload["ir_template"]["channels"][0]
    channel.update(
        {
            "delivery_mode": "non_actuating_artifact",
            "qualification_state": "unqualified_output",
            "route": None,
            "command_ttl_ns": None,
        }
    )
    payload["compatibility"]["bindings"] = []
    package = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(payload))
    assert package.compatibility.bindings == ()
    assert package.ir_template.channels[0].delivery_mode.value == "non_actuating_artifact"
    schema = json.loads(
        Path("schemas/fluctara.protocol-package.v1.schema.json").read_text(encoding="utf-8")
    )
    assert schema["$defs"]["compatibility"]["properties"]["bindings"]["minItems"] == 0


def test_valid_ed25519_signature_over_wrong_digest_is_refused(examples: dict[str, Any]) -> None:
    """A cryptographically valid signature for another digest cannot authenticate a package."""
    package_data = deepcopy(examples["package_v1"])
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    other_digest = "1" * 64
    package_data["signature"] = {
        "algorithm": "ed25519",
        "key_id": "fixture-key",
        "public_key_b64": base64.b64encode(public_key).decode(),
        "signature_b64": base64.b64encode(private_key.sign(bytes.fromhex(other_digest))).decode(),
        "signed_sha256": other_digest,
    }
    with pytest.raises(ValidationError, match="package signature digest must match package_sha256"):
        ProtocolPackageV1.model_validate(package_data)


def test_adaptation_bounds_ordering_and_uniqueness_refusals(examples: dict[str, Any]) -> None:
    """Inverted adaptation bounds, unsorted identifier tuples and duplicate IDs fail closed."""
    inverted = deepcopy(examples["legacy_v0"])
    inverted["allowed_adaptations"][0]["minimum"] = 0.04
    inverted["allowed_adaptations"][0]["maximum"] = 0.01
    with pytest.raises(
        ValidationError, match="adaptation maximum must be greater than or equal to minimum"
    ):
        LegacyProtocolPackageV0.model_validate(inverted)

    unsorted_goals = deepcopy(examples["legacy_v0"])
    unsorted_goals["goals"] = ["z.goal", "a.goal"]
    with pytest.raises(ValidationError, match="unique and ascending"):
        LegacyProtocolPackageV0.model_validate(unsorted_goals)

    dup_asset = deepcopy(examples["legacy_v0"])
    dup_asset["assets"].append(deepcopy(dup_asset["assets"][0]))
    with pytest.raises(ValidationError, match="asset_id values must be unique"):
        LegacyProtocolPackageV0.model_validate(dup_asset)

    dup_adaptation = deepcopy(examples["legacy_v0"])
    dup_adaptation["allowed_adaptations"].append(deepcopy(dup_adaptation["allowed_adaptations"][0]))
    with pytest.raises(ValidationError, match="adaptation_id values must be unique"):
        LegacyProtocolPackageV0.model_validate(dup_adaptation)

    dup_ir_binding = deepcopy(examples["legacy_v0"])
    dup_ir_binding["compatibility"]["bindings"].append(
        {"ir_channel_id": "audio-main", "capability_channel_id": "audio.output.2"}
    )
    with pytest.raises(ValidationError, match="binding ir_channel_id values must be unique"):
        LegacyProtocolPackageV0.model_validate(dup_ir_binding)

    dup_cap_binding = deepcopy(examples["legacy_v0"])
    dup_cap_binding["compatibility"]["bindings"].append(
        {"ir_channel_id": "audio-aux", "capability_channel_id": "audio.output"}
    )
    with pytest.raises(
        ValidationError,
        match="binding capability_channel_id values must be unique",
    ):
        LegacyProtocolPackageV0.model_validate(dup_cap_binding)


def test_package_resource_ceilings_bindings_and_adaptation_targets(
    examples: dict[str, Any],
) -> None:
    """Channel/segment ceilings, missing live bindings and mismatched targets fail closed."""
    too_many_channels = deepcopy(examples["legacy_v0"])
    second_channel = deepcopy(too_many_channels["ir_template"]["channels"][0])
    second_channel["channel_id"] = "audio-aux"
    second_channel["route"]["physical_channel_ids"] = ["audio.aux"]
    too_many_channels["ir_template"]["channels"].append(second_channel)
    too_many_channels["ir_template"]["coupling_groups"][0]["channel_ids"].append("audio-aux")
    too_many_channels["compatibility"]["bindings"].append(
        {"ir_channel_id": "audio-aux", "capability_channel_id": "audio.aux"}
    )
    too_many_channels["compiler"]["max_channels"] = 1
    with pytest.raises(ValidationError, match="IR channels exceed compiler resource ceiling"):
        LegacyProtocolPackageV0.model_validate(too_many_channels)

    too_many_segments = deepcopy(examples["legacy_v0"])
    first_segment = too_many_segments["ir_template"]["channels"][0]["segments"][0]
    half_duration = int(first_segment["duration_ns"]) // 2
    first_segment["duration_ns"] = half_duration
    second_segment = deepcopy(first_segment)
    second_segment["segment_id"] = "audio-segment-2"
    second_segment["offset_ns"] = half_duration
    too_many_segments["ir_template"]["channels"][0]["segments"].append(second_segment)
    too_many_segments["compiler"]["max_segments"] = 1
    with pytest.raises(ValidationError, match="IR segments exceed compiler resource ceiling"):
        LegacyProtocolPackageV0.model_validate(too_many_segments)

    missing_binding = deepcopy(examples["legacy_v0"])
    missing_binding["compatibility"]["bindings"] = []
    with pytest.raises(
        ValidationError, match="compatibility bindings must cover every live IR channel exactly"
    ):
        LegacyProtocolPackageV0.model_validate(missing_binding)

    unknown_channel = deepcopy(examples["legacy_v0"])
    unknown_channel["allowed_adaptations"][0]["channel_id"] = "channel-missing"
    with pytest.raises(ValidationError, match="adaptation references an unknown IR channel"):
        LegacyProtocolPackageV0.model_validate(unknown_channel)

    unknown_segment = deepcopy(examples["legacy_v0"])
    unknown_segment["allowed_adaptations"][0]["segment_id"] = "segment-missing"
    with pytest.raises(ValidationError, match="adaptation references an unknown IR segment"):
        LegacyProtocolPackageV0.model_validate(unknown_segment)

    wrong_quantity = deepcopy(examples["legacy_v0"])
    wrong_quantity["allowed_adaptations"][0]["quantity_id"] = "frequency"
    with pytest.raises(ValidationError, match="adaptation quantity/unit must match its IR segment"):
        LegacyProtocolPackageV0.model_validate(wrong_quantity)

    wrong_unit = deepcopy(examples["legacy_v0"])
    wrong_unit["allowed_adaptations"][0]["unit_ucum"] = "Hz"
    with pytest.raises(ValidationError, match="adaptation quantity/unit must match its IR segment"):
        LegacyProtocolPackageV0.model_validate(wrong_unit)


def test_compilation_request_enforces_aware_time_uniqueness_and_proposal_ceiling(
    examples: dict[str, Any],
) -> None:
    """Requests accept valid payloads and refuse naive timestamps, duplicates and ceiling breaks."""
    base_request = {
        **deepcopy(examples["request"]),
        "package": deepcopy(examples["package_v1"]),
        "capability": deepcopy(examples["capability"]),
        "qualification": deepcopy(examples["qualification"]),
    }
    valid = ProtocolCompilationRequest.model_validate(base_request)
    assert len(valid.proposals) == len(examples["request"]["proposals"])

    naive_time = deepcopy(base_request)
    naive_time["compile_at"] = "2026-07-30T12:00:00"
    with pytest.raises(ValidationError, match="compile_at must include a UTC offset"):
        ProtocolCompilationRequest.model_validate(naive_time)

    dup_proposal = deepcopy(base_request)
    dup_proposal["proposals"].append(deepcopy(dup_proposal["proposals"][0]))
    with pytest.raises(ValidationError, match="proposal adaptation_id values must be unique"):
        ProtocolCompilationRequest.model_validate(dup_proposal)

    zero_cap_v0 = deepcopy(examples["legacy_v0"])
    zero_cap_v0["compiler"]["max_proposals"] = 0
    zero_cap_v1 = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(zero_cap_v0))
    over_ceiling = deepcopy(base_request)
    over_ceiling["package"] = zero_cap_v1.model_dump(mode="json", by_alias=True)
    with pytest.raises(
        ValidationError, match="adaptation proposals exceed compiler resource ceiling"
    ):
        ProtocolCompilationRequest.model_validate(over_ceiling)
