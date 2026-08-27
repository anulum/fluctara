# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Read Policy
"""Deterministic non-mutating impact and privacy-threshold projections."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from fluctara.contracts.evidence_findings import (
    AggregateCell,
    AggregateReport,
    ConcernLevel,
    EvidenceFindingKind,
    EvidenceFindingRevision,
    FindingImpactSummary,
    FindingLifecycle,
    ImpactAction,
)

_CURRENT = {FindingLifecycle.ACTIVE, FindingLifecycle.CORRECTED}
_ACTION_ORDER = tuple(ImpactAction)


def impact_summary(
    findings: Sequence[EvidenceFindingRevision],
) -> FindingImpactSummary:
    """Project review proposals from current findings without mutating authority."""
    actions: set[ImpactAction] = set()
    finding_ids: list[str] = []
    for finding in findings:
        if finding.lifecycle not in _CURRENT:
            continue
        finding_ids.append(finding.finding_id)
        if finding.kind is EvidenceFindingKind.CONTRADICTORY_REPLICATION:
            actions.add(ImpactAction.PROMOTION_HOLD)
        if (
            finding.kind
            in {
                EvidenceFindingKind.SAFETY_SIGNAL,
                EvidenceFindingKind.WORSENING_OBSERVATION,
                EvidenceFindingKind.INTOLERANCE_REPORT,
            }
            and finding.concern_level is ConcernLevel.URGENT_REVIEW
        ):
            actions.update(
                {
                    ImpactAction.PROMOTION_HOLD,
                    ImpactAction.SAFETY_REVIEW_PROPOSED,
                }
            )
        if (
            finding.kind is EvidenceFindingKind.PROTOCOL_DEVIATION
            and finding.observation.affects_prespecified_endpoint
        ):
            actions.add(ImpactAction.ANALYSIS_QUALIFICATION_REVIEW)
        if finding.kind is EvidenceFindingKind.NULL_RESULT:
            actions.add(ImpactAction.NO_POSITIVE_EVIDENCE)
        if finding.kind in {
            EvidenceFindingKind.NON_ADHERENCE,
            EvidenceFindingKind.DEVICE_ARTIFACT,
        }:
            actions.add(ImpactAction.INTERPRETATION_LIMITED)
    return FindingImpactSummary(
        finding_ids=tuple(sorted(finding_ids)),
        actions=tuple(action for action in _ACTION_ORDER if action in actions),
    )


def aggregate_findings(
    findings: Sequence[EvidenceFindingRevision],
    minimum_distinct_subjects: int,
) -> AggregateReport:
    """Aggregate current findings with per-cell and complementary suppression."""
    current = tuple(item for item in findings if item.lifecycle in _CURRENT)
    all_subjects = {item.subject_ref for item in current}
    if len(all_subjects) < minimum_distinct_subjects:
        return AggregateReport(
            minimum_distinct_subjects=minimum_distinct_subjects,
            suppressed=True,
            cells=(),
        )

    grouped: dict[
        tuple[EvidenceFindingKind, str | None, str | None],
        list[EvidenceFindingRevision],
    ] = defaultdict(list)
    for finding in current:
        key = (
            finding.kind,
            finding.protocol.version if finding.protocol is not None else None,
            finding.setup.version if finding.setup is not None else None,
        )
        grouped[key].append(finding)

    cells: list[AggregateCell] = []
    for (kind, protocol_version, setup_version), members in sorted(
        grouped.items(),
        key=lambda item: (item[0][0].value, item[0][1] or "", item[0][2] or ""),
    ):
        subjects = {item.subject_ref for item in members}
        complement = len(all_subjects - subjects)
        hidden = len(subjects) < minimum_distinct_subjects or (
            0 < complement < minimum_distinct_subjects
        )
        cells.append(
            AggregateCell(
                kind=kind,
                protocol_version=None if hidden else protocol_version,
                setup_version=None if hidden else setup_version,
                suppressed=hidden,
                finding_count=None if hidden else len(members),
                distinct_subjects=None if hidden else len(subjects),
                proportion=None if hidden else len(members) / len(current),
            )
        )
    return AggregateReport(
        minimum_distinct_subjects=minimum_distinct_subjects,
        suppressed=False,
        total_findings=len(current),
        total_distinct_subjects=len(all_subjects),
        cells=tuple(cells),
    )


__all__ = ["aggregate_findings", "impact_summary"]
