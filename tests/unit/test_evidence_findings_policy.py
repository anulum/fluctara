# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Policy Tests
"""Read-only impact and subtraction-resistant aggregation tests."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from fluctara.contracts.evidence_findings import (
    EvidenceFindingCreate,
    EvidenceFindingKind,
    EvidenceFindingRevision,
    FindingContent,
    FindingLifecycle,
    ImpactAction,
)
from fluctara.evidence_findings.integrity import build_revision, genesis_mac
from fluctara.evidence_findings.policy import aggregate_findings, impact_summary

FIXTURE = Path("tests/fixtures/evidence_findings_v1_examples.json")
KEY = b"policy-integrity-key-material-at-least-32-bytes"
NOW = datetime(2026, 8, 27, 18, tzinfo=UTC)


def _finding(
    finding_id: str,
    kind: EvidenceFindingKind,
    subject_digit: str,
    *,
    lifecycle: FindingLifecycle = FindingLifecycle.ACTIVE,
    urgent: bool = False,
    affects_endpoint: bool = False,
    protocol_version: str = "protocol-v2",
) -> EvidenceFindingRevision:
    payload = deepcopy(json.loads(FIXTURE.read_text())["null_result"])
    payload["finding_id"] = finding_id
    payload["idempotency_key"] = f"request.{finding_id}"
    payload["subject_ref"] = f"subject:{subject_digit * 32}"
    payload["kind"] = kind.value
    payload["concern_level"] = "urgent_review" if urgent else "review"
    payload["protocol"]["version"] = protocol_version
    payload["observation"]["affects_prespecified_endpoint"] = affects_endpoint
    if kind is not EvidenceFindingKind.NULL_RESULT:
        payload["observation"]["direction"] = "not_assessed"
    if kind is EvidenceFindingKind.NON_ADHERENCE:
        payload["observation"]["adherence"] = "non_adherent"
    if kind is EvidenceFindingKind.CONTRADICTORY_REPLICATION:
        payload["contradicts_finding_id"] = "finding.original"
    request = EvidenceFindingCreate.model_validate(payload)
    content = FindingContent.model_validate(
        request.model_dump(mode="python", exclude={"finding_id", "idempotency_key"})
    )
    return build_revision(
        key=KEY,
        finding_id=finding_id,
        revision=1,
        operator_id="owner.policy",
        recorded_at=NOW,
        previous_revision_sha256=None,
        previous_revision_mac=genesis_mac(KEY, finding_id),
        correction_reason=None,
        lifecycle=lifecycle,
        content=content,
    )


def test_impact_projection_emits_every_defined_action_without_mutation_authority() -> None:
    """Current findings map to bounded proposals and terminal records do not act."""
    findings = (
        _finding("finding.contradiction", EvidenceFindingKind.CONTRADICTORY_REPLICATION, "1"),
        _finding("finding.safety", EvidenceFindingKind.SAFETY_SIGNAL, "2", urgent=True),
        _finding("finding.worsening", EvidenceFindingKind.WORSENING_OBSERVATION, "3", urgent=True),
        _finding("finding.intolerance", EvidenceFindingKind.INTOLERANCE_REPORT, "4", urgent=True),
        _finding(
            "finding.deviation",
            EvidenceFindingKind.PROTOCOL_DEVIATION,
            "5",
            affects_endpoint=True,
        ),
        _finding("finding.null", EvidenceFindingKind.NULL_RESULT, "6"),
        _finding("finding.adherence", EvidenceFindingKind.NON_ADHERENCE, "7"),
        _finding("finding.artifact", EvidenceFindingKind.DEVICE_ARTIFACT, "8"),
        _finding(
            "finding.withdrawn",
            EvidenceFindingKind.SAFETY_SIGNAL,
            "9",
            lifecycle=FindingLifecycle.WITHDRAWN,
            urgent=True,
        ),
        _finding(
            "finding.pseudonymised",
            EvidenceFindingKind.NULL_RESULT,
            "a",
            lifecycle=FindingLifecycle.PSEUDONYMISED_BY_RIGHTS_REQUEST,
        ),
    )
    summary = impact_summary(findings)

    assert summary.actions == tuple(ImpactAction)
    assert summary.mutation_authority == "none"
    assert "finding.withdrawn" not in summary.finding_ids
    assert "finding.pseudonymised" not in summary.finding_ids
    assert impact_summary(()).actions == ()


def test_aggregate_suppresses_owner_and_small_cells_without_existence_leak() -> None:
    """Owner-level and cell-level thresholds omit all sensitive counts and labels."""
    four = tuple(
        _finding(f"finding.small.{digit}", EvidenceFindingKind.NULL_RESULT, digit)
        for digit in "1234"
    )
    hidden_owner = aggregate_findings(four, 5)
    assert hidden_owner.suppressed
    assert hidden_owner.total_findings is None
    assert hidden_owner.total_distinct_subjects is None
    assert hidden_owner.cells == ()

    six = tuple(
        _finding(
            f"finding.complement.{digit}",
            EvidenceFindingKind.NULL_RESULT
            if digit != "6"
            else EvidenceFindingKind.DEVICE_ARTIFACT,
            digit,
        )
        for digit in "123456"
    )
    hidden_cells = aggregate_findings(six, 5)
    assert not hidden_cells.suppressed
    assert hidden_cells.total_findings == 6
    assert all(cell.suppressed for cell in hidden_cells.cells)
    assert all(cell.finding_count is None for cell in hidden_cells.cells)
    assert all(cell.protocol_version is None for cell in hidden_cells.cells)


def test_aggregate_reveals_only_cells_whose_members_and_complement_meet_threshold() -> None:
    """Two disjoint threshold-sized cells expose exact versions and proportions."""
    nulls = tuple(
        _finding(f"finding.null.{digit}", EvidenceFindingKind.NULL_RESULT, digit)
        for digit in "12345"
    )
    artifacts = tuple(
        _finding(
            f"finding.artifact.{digit}",
            EvidenceFindingKind.DEVICE_ARTIFACT,
            digit,
            protocol_version="protocol-v3",
        )
        for digit in "abcde"
    )
    withdrawn = _finding(
        "finding.withdrawn",
        EvidenceFindingKind.SAFETY_SIGNAL,
        "f",
        lifecycle=FindingLifecycle.WITHDRAWN,
    )
    report = aggregate_findings((*nulls, *artifacts, withdrawn), 5)

    assert report.total_findings == 10
    assert report.total_distinct_subjects == 10
    assert len(report.cells) == 2
    assert all(not cell.suppressed for cell in report.cells)
    assert {cell.finding_count for cell in report.cells} == {5}
    assert {cell.distinct_subjects for cell in report.cells} == {5}
    assert {cell.proportion for cell in report.cells} == {0.5}
    assert {cell.protocol_version for cell in report.cells} == {"protocol-v2", "protocol-v3"}
    assert {cell.setup_version for cell in report.cells} == {"setup-v4"}
