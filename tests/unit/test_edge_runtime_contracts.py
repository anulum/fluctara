# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Edge Runtime Contract Tests
"""Contract, digest, time, encryption, and disclosure-boundary tests."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError
from referencing import Registry, Resource

from fluctara.edge_runtime.codec import (
    MAX_EDGE_PAYLOAD_BYTES,
    EdgeCodecError,
    canonical_json,
    open_json,
    require_edge_key,
    seal_json,
    sha256_hex,
)
from fluctara.edge_runtime.contracts import (
    DisclosureField,
    EdgeAttestation,
    EdgePackageUpdate,
    RuntimeEventKind,
    aware_utc,
)
from fluctara.edge_runtime.sync_contracts import (
    EdgeDisclosureItem,
    EdgeDisclosurePolicy,
    EdgeEventHeader,
    EdgeSyncAcknowledgement,
    EdgeSyncBatch,
    edge_sync_acknowledgement_digest,
    edge_sync_batch_digest,
)
from tests.unit.edge_runtime_test_support import NOW, attestation, package_update

SCHEMA = Path("schemas/fluctara.edge-runtime.v1.schema.json")
PROTOCOL_SCHEMA = Path("schemas/fluctara.protocol-package.v1.schema.json")
ACTUATION_SCHEMA = Path("schemas/fluctara.actuation.v1.schema.json")
FIXTURE = Path("tests/fixtures/edge_runtime_v1_examples.json")


def test_codec_round_trip_and_fail_closed_inputs() -> None:
    key = b"k" * 32
    aad = b"bound-header"
    nonce, ciphertext, digest = seal_json(key, aad, {"finite": 1.5})
    assert open_json(key, aad, nonce, ciphertext) == {"finite": 1.5}
    assert digest == sha256_hex(canonical_json({"finite": 1.5}))
    assert require_edge_key(key) == key
    with pytest.raises(EdgeCodecError, match="exactly 32"):
        require_edge_key(b"short")
    with pytest.raises(EdgeCodecError, match="finite"):
        canonical_json({"bad": float("nan")})
    with pytest.raises(EdgeCodecError, match="ceiling"):
        canonical_json({"large": "x" * MAX_EDGE_PAYLOAD_BYTES})
    with pytest.raises(EdgeCodecError, match="envelope"):
        open_json(key, aad, b"short", ciphertext)
    with pytest.raises(EdgeCodecError, match="authentication"):
        open_json(key, b"wrong", nonce, ciphertext)


def test_attestation_authority_and_aware_times() -> None:
    assert attestation().observed_at.tzinfo is UTC
    assert aware_utc(NOW, "now") == NOW
    with pytest.raises(ValueError, match="UTC offset"):
        aware_utc(datetime(2026, 1, 1), "now")
    base = attestation().model_dump(mode="json")
    base.update(level="none", verifier_id="verifier", evidence_sha256="a" * 64)
    with pytest.raises(ValidationError, match="unattested"):
        EdgeAttestation.model_validate(base)
    base.update(level="host_verified", verifier_id=None, evidence_sha256=None)
    with pytest.raises(ValidationError, match="requires verifier"):
        EdgeAttestation.model_validate(base)
    base.update(verifier_id="verifier", evidence_sha256="a" * 64, expires_at=NOW)
    with pytest.raises(ValidationError, match="follow observation"):
        EdgeAttestation.model_validate(base)
    base.update(expires_at=None, observed_at="2026-01-01")
    with pytest.raises(ValidationError, match="UTC offset"):
        EdgeAttestation.model_validate(base)


def test_package_update_rejects_unsigned_stale_chain_and_digest() -> None:
    valid = package_update()
    assert valid.release_sequence == 1
    body = valid.model_dump(mode="json", by_alias=True)
    body["update_sha256"] = "f" * 64
    with pytest.raises(ValidationError, match="digest"):
        EdgePackageUpdate.model_validate(body)
    body = valid.model_dump(mode="json", by_alias=True)
    body["package"]["signature"] = None
    with pytest.raises(ValidationError, match="detached signature"):
        EdgePackageUpdate.model_validate(body)
    body = valid.model_dump(mode="json", by_alias=True)
    body["expires_at"] = body["issued_at"]
    with pytest.raises(ValidationError, match="expiry"):
        EdgePackageUpdate.model_validate(body)
    body = valid.model_dump(mode="json", by_alias=True)
    body["previous_package_sha256"] = "a" * 64
    with pytest.raises(ValidationError, match="first package"):
        EdgePackageUpdate.model_validate(body)
    with pytest.raises(ValidationError, match="predecessor"):
        package_update(sequence=2)
    body = valid.model_dump(mode="json", by_alias=True)
    body["issued_at"] = "2026-01-01"
    with pytest.raises(ValidationError, match="UTC offset"):
        EdgePackageUpdate.model_validate(body)


def _header(sequence: int = 1, event_id: str = "evt-1") -> EdgeEventHeader:
    return EdgeEventHeader(
        event_id=event_id,
        sequence=sequence,
        kind=RuntimeEventKind.PACKAGE_INSTALLED,
        created_at=NOW,
        payload_sha256="a" * 64,
        event_sha256="b" * 64,
    )


def test_disclosure_policy_requires_ordered_unique_scope_and_aware_expiry() -> None:
    policy = EdgeDisclosurePolicy(
        policy_id="policy-1",
        purpose_id="support-sync",
        event_kinds=(RuntimeEventKind.PACKAGE_INSTALLED,),
        fields=(DisclosureField.EVENT_KIND,),
        expires_at=datetime(2026, 8, 1, tzinfo=UTC),
    )
    assert policy.max_items == 512
    for field, value in (
        ("event_kinds", (RuntimeEventKind.PACKAGE_INSTALLED,) * 2),
        ("fields", (DisclosureField.EVENT_KIND,) * 2),
    ):
        payload = policy.model_dump()
        payload[field] = value
        with pytest.raises(ValidationError, match="unique and ascending"):
            EdgeDisclosurePolicy.model_validate(payload)
    payload = policy.model_dump()
    payload["expires_at"] = datetime(2026, 8, 1)
    with pytest.raises(ValidationError, match="UTC offset"):
        EdgeDisclosurePolicy.model_validate(payload)


def test_sync_batch_and_acknowledgement_authenticate_exact_records() -> None:
    item = EdgeDisclosureItem(
        header=_header(),
        fields={DisclosureField.EVENT_KIND: "package_installed"},
    )
    provisional = EdgeSyncBatch.model_construct(
        schema="fluctara.edge-runtime-sync-batch.v1",
        batch_id="batch-1",
        runtime_id="runtime-1",
        policy_id="policy-1",
        purpose_id="sync-purpose",
        generated_at=NOW,
        items=(item,),
        head_event_sha256=item.header.event_sha256,
        batch_sha256="0" * 64,
    )
    body = provisional.model_dump(mode="json", by_alias=True)
    body["batch_sha256"] = edge_sync_batch_digest(provisional)
    batch = EdgeSyncBatch.model_validate(body)
    assert batch.items == (item,)
    for field, value, message in (
        ("head_event_sha256", "c" * 64, "head"),
        ("batch_sha256", "c" * 64, "digest"),
    ):
        invalid = batch.model_dump(mode="json", by_alias=True)
        invalid[field] = value
        with pytest.raises(ValidationError, match=message):
            EdgeSyncBatch.model_validate(invalid)
    duplicate = batch.model_dump(mode="json", by_alias=True)
    duplicate["items"] = duplicate["items"] * 2
    with pytest.raises(ValidationError, match="unique and ascending"):
        EdgeSyncBatch.model_validate(duplicate)
    reversed_items = (EdgeDisclosureItem(header=_header(2, "evt-2"), fields={}), item)
    unordered = batch.model_dump(mode="json", by_alias=True)
    unordered["items"] = [value.model_dump(mode="json") for value in reversed_items]
    with pytest.raises(ValidationError, match="unique and ascending"):
        EdgeSyncBatch.model_validate(unordered)

    ack = EdgeSyncAcknowledgement.model_construct(
        schema="fluctara.edge-runtime-sync-ack.v1",
        acknowledgement_id="ack-1",
        batch_sha256=batch.batch_sha256,
        acknowledged_event_ids=("evt-1",),
        received_at=NOW,
        receipt_sha256="0" * 64,
    )
    ack_body = ack.model_dump(mode="json", by_alias=True)
    ack_body["receipt_sha256"] = edge_sync_acknowledgement_digest(ack)
    assert EdgeSyncAcknowledgement.model_validate(ack_body).acknowledgement_id == "ack-1"
    ack_body["receipt_sha256"] = "d" * 64
    with pytest.raises(ValidationError, match="digest"):
        EdgeSyncAcknowledgement.model_validate(ack_body)
    ack_body.update(acknowledged_event_ids=["evt-1", "evt-1"])
    with pytest.raises(ValidationError, match="unique and ascending"):
        EdgeSyncAcknowledgement.model_validate(ack_body)


def test_sync_record_times_must_be_aware() -> None:
    header = _header().model_dump()
    header["created_at"] = datetime(2026, 1, 1)
    with pytest.raises(ValidationError, match="UTC offset"):
        EdgeEventHeader.model_validate(header)


def test_discovery_schema_accepts_shared_fixture_and_rejects_raw_expansion() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    protocol_schema = json.loads(PROTOCOL_SCHEMA.read_text(encoding="utf-8"))
    actuation_schema = json.loads(ACTUATION_SCHEMA.read_text(encoding="utf-8"))
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    registry = Registry().with_resource(
        protocol_schema["$id"],
        Resource.from_contents(protocol_schema),
    )
    registry = registry.with_resource(
        actuation_schema["$id"],
        Resource.from_contents(actuation_schema),
    )
    validator = Draft202012Validator(
        schema,
        registry=registry,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    for record in (
        fixture["package_update"],
        fixture["sync_batch"],
        fixture["sync_acknowledgement"],
    ):
        validator.validate(record)
    EdgePackageUpdate.model_validate(fixture["package_update"])
    EdgeSyncBatch.model_validate(fixture["sync_batch"])
    EdgeSyncAcknowledgement.model_validate(fixture["sync_acknowledgement"])

    expanded = deepcopy(fixture["sync_batch"])
    expanded["items"][0]["fields"]["raw_signal"] = "forbidden"
    with pytest.raises(JsonSchemaValidationError, match="not valid under any"):
        validator.validate(expanded)

    unsigned = deepcopy(fixture["package_update"])
    unsigned["package"]["signature"] = None
    with pytest.raises(JsonSchemaValidationError, match="not valid under any"):
        validator.validate(unsigned)

    unlinked = deepcopy(fixture["package_update"])
    unlinked["release_sequence"] = 2
    with pytest.raises(JsonSchemaValidationError, match="not valid under any"):
        validator.validate(unlinked)
