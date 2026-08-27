# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Timing Qualification Registry Composition
"""Append timing reports to the independent verification evidence history."""

from __future__ import annotations

import hashlib
import json

from fluctara.contracts.measure_qualification import (
    ExternalDatasetCustody,
    MeasureQualificationEvidenceAppend,
    MeasureQualificationRevision,
    MetricCriterion,
    MetricKind,
    QualificationEvidence,
    QualificationEvidenceResult,
    QualificationStage,
)
from fluctara.contracts.timing_qualification import (
    EvidencePhase,
    TimingQualificationReport,
    TimingResultState,
)
from fluctara.qualification.measure_pipeline import MeasureQualificationPipeline


class TimingRegistryConflictError(RuntimeError):
    """A timing report does not bind to the current immutable qualification revision."""


def _budget_digest(report: TimingQualificationReport) -> str:
    payload = report.budget.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _evidence_result(report: TimingQualificationReport) -> QualificationEvidenceResult:
    if report.total.state is TimingResultState.EXCEEDS_BUDGET:
        return QualificationEvidenceResult.NEGATIVE
    fully_measured = all(
        item.measured_count == report.trace_count
        and item.inferred_count == 0
        and item.unavailable_count == 0
        for item in report.stages
    )
    if (
        report.phase is EvidencePhase.INSTRUMENTED
        and report.total.state is TimingResultState.WITHIN_BUDGET
        and fully_measured
    ):
        return QualificationEvidenceResult.POSITIVE
    return QualificationEvidenceResult.INCONCLUSIVE


def _metrics(report: TimingQualificationReport) -> tuple[MetricCriterion, ...]:
    passing_stages = sum(item.state is TimingResultState.WITHIN_BUDGET for item in report.stages)
    metrics = [
        MetricCriterion(
            kind=MetricKind.RELIABILITY,
            estimate=passing_stages / len(report.stages),
            unit="fraction of timing stages",
            acceptance_minimum=1.0,
            method="Timing-path stage conformance to prespecified budgets",
        )
    ]
    if report.total.maximum_uncertainty_ns is not None:
        metrics.append(
            MetricCriterion(
                kind=MetricKind.PRECISION,
                estimate=float(report.total.maximum_uncertainty_ns),
                unit="nanoseconds",
                acceptance_maximum=float(report.budget.maximum_total_uncertainty_ns),
                method="Conservative sum of per-stage maximum interval uncertainty",
            )
        )
    return tuple(metrics)


def _limitations(
    report: TimingQualificationReport,
) -> tuple[str, ...]:
    limitations = list(report.total.limitations)
    inferred = sum(item.inferred_count for item in report.stages)
    unavailable = sum(item.unavailable_count for item in report.stages)
    if inferred:
        limitations.append(f"{inferred} stage intervals use inferred timestamps")
    if unavailable:
        limitations.append(f"{unavailable} stage intervals are unavailable")
    return tuple(dict.fromkeys(limitations))


def append_timing_report(
    pipeline: MeasureQualificationPipeline,
    *,
    owner_id: str,
    operator_id: str,
    report: TimingQualificationReport,
    dataset: ExternalDatasetCustody,
) -> MeasureQualificationRevision:
    """Retain one digest-addressed report without promoting a V3 stage state."""
    current = pipeline.get(owner_id, report.measure_qualification_id)
    if (
        current.revision != report.base_revision
        or current.revision_sha256 != report.base_revision_sha256
    ):
        raise TimingRegistryConflictError(
            "timing report base does not match the current qualification revision"
        )
    result = _evidence_result(report)
    limitations = _limitations(report)
    evidence = QualificationEvidence(
        evidence_id=f"timing-evidence.{report.report_sha256[:32]}",
        stage=QualificationStage.VERIFICATION,
        result=result,
        artifact_sha256=report.report_sha256,
        protocol_sha256=_budget_digest(report),
        analysis_code_sha256=report.analysis_code_sha256,
        environment_sha256=report.environment_sha256,
        observed_at=report.observed_at,
        expires_at=report.expires_at,
        reference_standard=(
            f"Exact setup {report.exact_setup_ref}; timing budget {report.budget.budget_id}"
        ),
        population_context=current.population_context,
        dataset=dataset,
        metrics=_metrics(report),
        limitations=limitations,
    )
    return pipeline.append_evidence(
        owner_id,
        operator_id,
        report.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=current.revision,
            evidence=(evidence,),
        ),
    )
