# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Contract Tests
"""Wire-contract and Draft 2020-12 schema tests for evidence findings."""

from __future__ import annotations

import json
import subprocess
import sys
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.contracts.evidence_findings import (
    AggregateCell,
    AggregateReport,
    EvidenceBasis,
    EvidenceFindingCreate,
    EvidenceFindingKind,
    EvidenceFindingRevision,
    FindingContent,
    FindingImpactSummary,
    FindingIntegrityResult,
    FindingLifecycle,
    ImpactAction,
)
from fluctara.evidence_findings.integrity import build_revision, genesis_mac

FIXTURE = Path("tests/fixtures/evidence_findings_v1_examples.json")
SCHEMA = Path("schemas/fluctara.evidence-findings.v1.schema.json")
KEY = b"contract-integrity-key-material-32-bytes"


def _payload() -> dict[str, Any]:
    payload: dict[str, Any] = deepcopy(json.loads(FIXTURE.read_text())["null_result"])
    return payload


def test_closed_taxonomy_and_valid_complete_create_contract() -> None:
    """The wire contract admits only the complete closed version-one vocabulary."""
    request = EvidenceFindingCreate.model_validate(_payload())

    assert request.kind is EvidenceFindingKind.NULL_RESULT
    assert request.basis is EvidenceBasis.PRESPECIFIED_ANALYSIS
    assert {item.value for item in EvidenceFindingKind} == {
        "null_result",
        "worsening_observation",
        "intolerance_report",
        "non_adherence",
        "device_artifact",
        "subgroup_difference",
        "protocol_deviation",
        "contradictory_replication",
        "withdrawal",
        "safety_signal",
    }
    assert {item.value for item in EvidenceBasis} == {
        "participant_report",
        "device_observation",
        "protocol_audit",
        "prespecified_analysis",
        "replication_result",
        "operator_review",
    }
    assert request.programme is not None and request.programme.version == "programme-v3"
    assert request.model_dump(mode="json")["occurred_at"].endswith("Z")


def test_contract_rejects_extra_fields_naive_time_and_semantic_mismatches() -> None:
    """Identifying extras and internally inconsistent observations fail validation."""
    extra = _payload()
    extra["participant_name"] = "forbidden"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        EvidenceFindingCreate.model_validate(extra)

    naive = _payload()
    naive["occurred_at"] = "2026-08-27T18:00:00"
    with pytest.raises(ValidationError, match="UTC offset"):
        EvidenceFindingCreate.model_validate(naive)

    contradiction = _payload()
    contradiction["contradicts_finding_id"] = "finding.other"
    with pytest.raises(ValidationError, match="only contradictory replication"):
        EvidenceFindingCreate.model_validate(contradiction)

    missing_contradiction = _payload()
    missing_contradiction["kind"] = "contradictory_replication"
    with pytest.raises(ValidationError, match="contradicted finding"):
        EvidenceFindingCreate.model_validate(missing_contradiction)

    non_adherence = _payload()
    non_adherence["kind"] = "non_adherence"
    non_adherence["observation"]["direction"] = "not_assessed"
    with pytest.raises(ValidationError, match="non_adherent"):
        EvidenceFindingCreate.model_validate(non_adherence)

    false_null = _payload()
    false_null["observation"]["direction"] = "improved"
    with pytest.raises(ValidationError, match="null observation direction"):
        EvidenceFindingCreate.model_validate(false_null)


def test_revision_lineage_and_result_contracts_are_closed() -> None:
    """Revision lineage and read-projection result shapes remain fail closed."""
    request = EvidenceFindingCreate.model_validate(_payload())
    content_fields = request.model_dump(
        mode="python",
        exclude={"finding_id", "idempotency_key"},
    )
    first_payload = {
        "schema": "fluctara.evidence-finding.v1",
        "finding_id": "finding.null.1",
        "revision": 1,
        "operator_id": "owner.1",
        "recorded_at": datetime(2026, 8, 27, 18, tzinfo=UTC),
        "previous_revision_sha256": "sha256:" + "c" * 64,
        "previous_revision_mac": "d" * 64,
        "correction_reason": None,
        "lifecycle": "active",
        "finding_sha256": "sha256:" + "e" * 64,
        "revision_mac": "f" * 64,
        **content_fields,
    }
    with pytest.raises(ValidationError, match="only finding revision one"):
        EvidenceFindingRevision.model_validate(first_payload)

    first_with_correction = deepcopy(first_payload)
    first_with_correction["previous_revision_sha256"] = None
    first_with_correction["correction_reason"] = "not_allowed_on_first"
    with pytest.raises(ValidationError, match="only finding revision one"):
        EvidenceFindingRevision.model_validate(first_with_correction)

    second_payload = deepcopy(first_payload)
    second_payload["revision"] = 2
    second_payload["previous_revision_sha256"] = None
    second_payload["correction_reason"] = "corrected_observation"
    with pytest.raises(ValidationError, match="only finding revision one"):
        EvidenceFindingRevision.model_validate(second_payload)

    with pytest.raises(ValidationError, match="UTC offset"):
        EvidenceFindingRevision.model_validate(
            {
                **first_payload,
                "previous_revision_sha256": None,
                "recorded_at": "2026-08-27T18:00:00",
            }
        )

    assert FindingImpactSummary(finding_ids=(), actions=()).mutation_authority == "none"
    assert FindingIntegrityResult(
        finding_id="finding.null.1",
        verified_revisions=1,
        head_sha256="sha256:" + "1" * 64,
    ).valid
    report = AggregateReport(
        minimum_distinct_subjects=5,
        suppressed=False,
        total_findings=5,
        total_distinct_subjects=5,
        cells=(
            AggregateCell(
                kind=EvidenceFindingKind.NULL_RESULT,
                suppressed=False,
                finding_count=5,
                distinct_subjects=5,
                proportion=1.0,
            ),
        ),
    )
    assert report.cells[0].proportion == 1.0
    assert ImpactAction.NO_POSITIVE_EVIDENCE.value == "no_positive_evidence"


def test_generated_schema_accepts_exact_revision_and_rejects_extra_content() -> None:
    """The tracked Draft 2020-12 schema matches the canonical revision contract."""
    request = EvidenceFindingCreate.model_validate(_payload())
    content = request.model_dump(mode="python", exclude={"finding_id", "idempotency_key"})
    revision = build_revision(
        key=KEY,
        finding_id="finding.null.1",
        revision=1,
        operator_id="owner.1",
        recorded_at=datetime(2026, 8, 27, 18, tzinfo=UTC),
        previous_revision_sha256=None,
        previous_revision_mac=genesis_mac(KEY, "finding.null.1"),
        correction_reason=None,
        lifecycle=FindingLifecycle.ACTIVE,
        content=FindingContent.model_validate(content),
    )
    schema = json.loads(SCHEMA.read_text())
    validator = (
        "import json,sys; from jsonschema import Draft202012Validator as V; "
        "p=json.load(sys.stdin); V.check_schema(p['schema']); "
        "V(p['schema']).validate(p['instance'])"
    )
    valid = subprocess.run(
        [sys.executable, "-c", validator],
        input=json.dumps(
            {"schema": schema, "instance": revision.model_dump(mode="json", by_alias=True)}
        ),
        text=True,
        capture_output=True,
        check=False,
    )
    assert valid.returncode == 0, valid.stderr
    invalid = revision.model_dump(mode="json", by_alias=True)
    invalid["raw_waveform"] = [1, 2, 3]
    rejected = subprocess.run(
        [sys.executable, "-c", validator],
        input=json.dumps({"schema": schema, "instance": invalid}),
        text=True,
        capture_output=True,
        check=False,
    )
    assert rejected.returncode != 0
    assert "Additional properties are not allowed" in rejected.stderr
