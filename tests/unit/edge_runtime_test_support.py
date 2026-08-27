# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Edge Runtime Test Support
"""Deterministic signed package evidence shared by edge-runtime tests."""

from __future__ import annotations

import base64
import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fluctara.contracts.protocol_package import (
    ProtocolCompilationRequest,
    ProtocolPackageV1,
)
from fluctara.edge_runtime.contracts import (
    AttestationLevel,
    EdgeAttestation,
    EdgePackageUpdate,
    edge_package_update_digest,
)
from fluctara.edge_runtime.sync_contracts import (
    EdgeSyncAcknowledgement,
    EdgeSyncBatch,
    edge_sync_acknowledgement_digest,
)

EXAMPLES = cast(
    dict[str, Any],
    json.loads(
        Path("tests/fixtures/protocol_package_v1_examples.json").read_text(encoding="utf-8")
    ),
)
PRIVATE_KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
PUBLIC_KEY_B64 = base64.b64encode(
    PRIVATE_KEY.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
).decode()
TRUSTED_KEYS = {"edge-release": PUBLIC_KEY_B64}
NOW = datetime(2026, 7, 30, 19, 0, tzinfo=UTC)


def signed_package() -> ProtocolPackageV1:
    data = deepcopy(EXAMPLES["package_v1"])
    digest = data["package_sha256"]
    data["signature"] = {
        "algorithm": "ed25519",
        "key_id": "edge-release",
        "public_key_b64": PUBLIC_KEY_B64,
        "signature_b64": base64.b64encode(PRIVATE_KEY.sign(bytes.fromhex(digest))).decode(),
        "signed_sha256": digest,
    }
    return ProtocolPackageV1.model_validate(data)


def package_update(
    *,
    sequence: int = 1,
    previous: str | None = None,
    required: AttestationLevel = AttestationLevel.NONE,
    issued_at: datetime = datetime(2026, 7, 29, tzinfo=UTC),
    expires_at: datetime = datetime(2027, 7, 29, tzinfo=UTC),
) -> EdgePackageUpdate:
    provisional = EdgePackageUpdate.model_construct(
        schema="fluctara.edge-package-update.v1",
        update_id=f"update-{sequence}",
        release_sequence=sequence,
        package=signed_package(),
        previous_package_sha256=previous,
        issued_at=issued_at,
        expires_at=expires_at,
        required_attestation=required,
        update_sha256="0" * 64,
    )
    payload = provisional.model_dump(mode="json", by_alias=True)
    payload["update_sha256"] = edge_package_update_digest(provisional)
    return EdgePackageUpdate.model_validate(payload)


def compilation_request() -> ProtocolCompilationRequest:
    payload = deepcopy(EXAMPLES["request"])
    payload.update(
        package=signed_package().model_dump(mode="json", by_alias=True),
        capability=EXAMPLES["capability"],
        qualification=EXAMPLES["qualification"],
    )
    return ProtocolCompilationRequest.model_validate(payload)


def attestation(
    level: AttestationLevel = AttestationLevel.HOST_VERIFIED,
) -> EdgeAttestation:
    return EdgeAttestation(
        level=level,
        device_id="device.audio.1",
        application_id="fluctara",
        application_version="0.2.0",
        observed_at=NOW,
        expires_at=datetime(2026, 8, 1, tzinfo=UTC),
        verifier_id="host-verifier",
        evidence_sha256="a" * 64,
    )


def acknowledgement(batch: EdgeSyncBatch) -> EdgeSyncAcknowledgement:
    provisional = EdgeSyncAcknowledgement.model_construct(
        schema="fluctara.edge-runtime-sync-ack.v1",
        acknowledgement_id="ack-1",
        batch_sha256=batch.batch_sha256,
        acknowledged_event_ids=tuple(sorted(item.header.event_id for item in batch.items)),
        received_at=NOW,
        receipt_sha256="0" * 64,
    )
    payload = provisional.model_dump(mode="json", by_alias=True)
    payload["receipt_sha256"] = edge_sync_acknowledgement_digest(provisional)
    return EdgeSyncAcknowledgement.model_validate(payload)
