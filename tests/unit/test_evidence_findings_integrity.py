# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Integrity Tests
"""Canonical digest, key derivation and authenticated-chain tests."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fluctara.contracts.evidence_findings import (
    EvidenceFindingCreate,
    FindingContent,
    FindingLifecycle,
)
from fluctara.evidence_findings.integrity import (
    build_revision,
    canonical_revision_json,
    create_request_digest,
    derive_integrity_key,
    genesis_mac,
    head_mac,
    integrity_key_id,
    revision_digest,
    revision_mac,
    verify_revision,
)

FIXTURE = Path("tests/fixtures/evidence_findings_v1_examples.json")
NOW = datetime(2026, 8, 27, 18, tzinfo=UTC)
KEY = b"integrity-test-key-material-at-least-32-bytes"


def _request() -> EvidenceFindingCreate:
    payload: dict[str, Any] = deepcopy(json.loads(FIXTURE.read_text())["null_result"])
    return EvidenceFindingCreate.model_validate(payload)


def _content() -> FindingContent:
    request = _request()
    return FindingContent.model_validate(
        request.model_dump(mode="python", exclude={"finding_id", "idempotency_key"})
    )


def test_build_digest_mac_and_canonical_json_cover_successor_chain() -> None:
    """Complete successor revisions retain deterministic digest and MAC lineage."""
    first = build_revision(
        key=KEY,
        finding_id="finding.null.1",
        revision=1,
        operator_id="owner.1",
        recorded_at=NOW,
        previous_revision_sha256=None,
        previous_revision_mac=genesis_mac(KEY, "finding.null.1"),
        correction_reason=None,
        lifecycle=FindingLifecycle.ACTIVE,
        content=_content(),
    )
    corrected_content = _content().model_copy(
        update={
            "observation": _content().observation.model_copy(
                update={"reason_code": "reviewed_null"}
            )
        }
    )
    second = build_revision(
        key=KEY,
        finding_id=first.finding_id,
        revision=2,
        operator_id="owner.2",
        recorded_at=NOW + timedelta(seconds=1),
        previous_revision_sha256=first.finding_sha256,
        previous_revision_mac=first.revision_mac,
        correction_reason="reviewed_source",
        lifecycle=FindingLifecycle.CORRECTED,
        content=corrected_content,
    )

    assert verify_revision(KEY, first)
    assert verify_revision(KEY, second)
    assert first.finding_sha256 == revision_digest(first)
    assert second.revision_mac == revision_mac(KEY, second, second.finding_sha256)
    encoded = canonical_revision_json(second)
    assert encoded == json.dumps(json.loads(encoded), sort_keys=True, separators=(",", ":"))
    assert json.loads(encoded)["schema"] == "fluctara.evidence-finding.v1"


def test_tampered_digest_or_mac_fails_authentication() -> None:
    """A changed digest or revision MAC fails authentication."""
    revision = build_revision(
        key=KEY,
        finding_id="finding.null.1",
        revision=1,
        operator_id="owner.1",
        recorded_at=NOW,
        previous_revision_sha256=None,
        previous_revision_mac=genesis_mac(KEY, "finding.null.1"),
        correction_reason=None,
        lifecycle=FindingLifecycle.ACTIVE,
        content=_content(),
    )
    bad_digest = revision.model_copy(update={"finding_sha256": "sha256:" + "f" * 64})
    bad_mac = revision.model_copy(update={"revision_mac": "0" * 64})

    assert not verify_revision(KEY, bad_digest)
    assert not verify_revision(KEY, bad_mac)


def test_request_and_head_authentication_are_deterministic_and_domain_separated() -> None:
    """Request, genesis and head authenticators bind distinct authorities."""
    request = _request()
    digest = create_request_digest(request)
    changed = request.model_copy(update={"idempotency_key": "another-key"})
    assert create_request_digest(changed) == digest
    assert integrity_key_id(KEY) == integrity_key_id(KEY)
    assert genesis_mac(KEY, "finding.one") != genesis_mac(KEY, "finding.two")
    signature = head_mac(
        KEY,
        owner_id="owner.1",
        finding_id="finding.one",
        idempotency_key="request.one",
        request_digest=digest,
        subject_ref=request.subject_ref,
        current_revision=1,
        current_digest="sha256:" + "1" * 64,
        current_revision_mac="2" * 64,
    )
    assert signature != head_mac(
        KEY,
        owner_id="owner.2",
        finding_id="finding.one",
        idempotency_key="request.one",
        request_digest=digest,
        subject_ref=request.subject_ref,
        current_revision=1,
        current_digest="sha256:" + "1" * 64,
        current_revision_mac="2" * 64,
    )


def test_integrity_key_configuration_fails_closed_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production refuses absent or short integrity material while development is usable."""
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    development = derive_integrity_key()
    assert len(development) == 32
    assert derive_integrity_key("explicit-material") != development

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    with pytest.raises(RuntimeError, match="must be explicit"):
        derive_integrity_key()
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        derive_integrity_key("short")
    assert len(derive_integrity_key("x" * 32)) == 32
