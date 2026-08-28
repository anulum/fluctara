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
