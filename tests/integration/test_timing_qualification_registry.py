# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Timing Qualification Registry Tests
"""Real relational composition of timing reports with V3 evidence history."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.measure_qualification import (
    DatasetCustodyClass,
    ExternalDatasetCustody,
    MeasureQualificationCreate,
    MetricKind,
    QualificationEvidenceResult,
)
from fluctara.contracts.qualification import QualificationClaimCreate
from fluctara.contracts.timing_qualification import TimingQualificationRequest
from fluctara.db.models import Base
from fluctara.qualification.measure_pipeline import MeasureQualificationPipeline
from fluctara.qualification.registry import QualificationRegistry
from fluctara.timing import (
    TimingRegistryConflictError,
    analyze_timing,
    append_timing_report,
)

TIMING_FIXTURE = Path("tests/fixtures/timing_qualification_v1_examples.json")
MEASURE_FIXTURE = Path("tests/fixtures/measure_qualification_v1_examples.json")
CLAIM_FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")
NOW = datetime(2026, 8, 27, 12, 0, tzinfo=UTC)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _json(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text()))


def _pipeline(db: Session) -> tuple[MeasureQualificationPipeline, Any]:
    def clock() -> datetime:
        """Return the recorded UTC instant shared by both registries."""
        return NOW

    claim = QualificationRegistry(db, now=clock).create_claim(
        "owner.research",
        "operator.alpha",
        QualificationClaimCreate.model_validate(_json(CLAIM_FIXTURE)["create_request"]),
    )
    create = deepcopy(_json(MEASURE_FIXTURE)["create_request"])
    create.update(
        measure_qualification_id="measure-qualification.alpha",
        base_claim_version=claim.version,
        base_claim_sha256=claim.claim_sha256,
    )
    pipeline = MeasureQualificationPipeline(db, now=clock)
    return pipeline, pipeline.create(
        "owner.research",
        "operator.alpha",
        MeasureQualificationCreate.model_validate(create),
    )


def _dataset() -> ExternalDatasetCustody:
    return ExternalDatasetCustody(
        dataset_id="timing-dataset.alpha",
        dataset_sha256="d" * 64,
        manifest_sha256="e" * 64,
        custody_class=DatasetCustodyClass.OWNER_CONTROLLED,
        storage_ref="sha256:" + "d" * 64,
        access_conditions="Authorized operators only",
        retention_policy="Retain immutable traces for the evidence validity period",
        deletion_or_withdrawal_policy="Owner-governed deletion with tombstone retention",
    )


def _report(current: Any, **changes: Any) -> Any:
    payload = deepcopy(_json(TIMING_FIXTURE)["request"])
    payload["phase"] = "instrumented"
    payload.update(
        base_revision=current.revision,
        base_revision_sha256=current.revision_sha256,
        **changes,
    )
    return analyze_timing(TimingQualificationRequest.model_validate(payload))


def test_positive_instrumented_report_is_retained_without_stage_promotion(db: Session) -> None:
    pipeline, current = _pipeline(db)
    report = _report(current)
    revised = append_timing_report(
        pipeline,
        owner_id="owner.research",
        operator_id="operator.alpha",
        report=report,
        dataset=_dataset(),
    )

    evidence = revised.evidence[-1]
    assert revised.revision == 2
    assert evidence.result is QualificationEvidenceResult.POSITIVE
    assert evidence.artifact_sha256 == report.report_sha256
    assert {item.kind for item in evidence.metrics} == {
        MetricKind.RELIABILITY,
        MetricKind.PRECISION,
    }
    assert evidence.limitations == ()
    assert revised.stages[0].state.value == "not_evaluated"


def test_replay_inferred_and_unavailable_reports_are_inconclusive(db: Session) -> None:
    pipeline, current = _pipeline(db)
    replay = _report(current, phase="replay")
    current = append_timing_report(
        pipeline,
        owner_id="owner.research",
        operator_id="operator.alpha",
        report=replay,
        dataset=_dataset(),
    )
    assert current.evidence[-1].result is QualificationEvidenceResult.INCONCLUSIVE
    assert "replay" in " ".join(current.evidence[-1].limitations)

    payload = deepcopy(_json(TIMING_FIXTURE)["request"])
    payload.update(
        base_revision=current.revision,
        base_revision_sha256=current.revision_sha256,
    )
    observation = payload["observations"][0]
    observation.update(authority="inferred", correction_ref="mapping.alpha")
    for field in ("started_at", "completed_at"):
        observation[field].update(role="experiment_corrected", origin="corrected_estimate")
    payload["observations"].pop()
    payload["budget"]["thresholds"][-1]["maximum_loss_fraction"] = 1.0
    inferred = analyze_timing(TimingQualificationRequest.model_validate(payload))
    revised = append_timing_report(
        pipeline,
        owner_id="owner.research",
        operator_id="operator.alpha",
        report=inferred,
        dataset=_dataset(),
    )
    evidence = revised.evidence[-1]
    assert evidence.result is QualificationEvidenceResult.INCONCLUSIVE
    assert "inferred timestamps" in " ".join(evidence.limitations)
    assert "unavailable" in " ".join(evidence.limitations)
    assert [item.kind for item in evidence.metrics] == [MetricKind.RELIABILITY]


def test_exceeded_report_is_negative_and_stale_base_is_rejected(db: Session) -> None:
    pipeline, current = _pipeline(db)
    stale = _report(current)
    payload = deepcopy(_json(TIMING_FIXTURE)["request"])
    payload["observations"][0]["completed_at"]["ticks"] = 3000
    payload.update(
        base_revision=current.revision,
        base_revision_sha256=current.revision_sha256,
    )
    negative = analyze_timing(TimingQualificationRequest.model_validate(payload))
    revised = append_timing_report(
        pipeline,
        owner_id="owner.research",
        operator_id="operator.alpha",
        report=negative,
        dataset=_dataset(),
    )
    assert revised.evidence[-1].result is QualificationEvidenceResult.NEGATIVE
    assert revised.evidence[-1].limitations

    with pytest.raises(TimingRegistryConflictError, match="does not match"):
        append_timing_report(
            pipeline,
            owner_id="owner.research",
            operator_id="operator.alpha",
            report=stale,
            dataset=_dataset(),
        )
