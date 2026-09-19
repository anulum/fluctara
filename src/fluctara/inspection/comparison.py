# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Historical evidence revision comparison
"""Compare authenticated graph revisions without inventing source measurements.

Only the graph revision chain is verified here. A referenced delivery, study,
qualification or claim may have changed in its own authority after recording.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from fluctara.contracts.evidence_graph import (
    EvidenceGraphRevision,
    EvidenceObject,
    EvidenceObjectKind,
    EvidenceObjectState,
    EvidenceRelationType,
    evidence_graph_digest,
)

_UNIT = re.compile(r"[A-Za-z0-9.%/*^_+\-]{1,64}\Z")
_ROUTE = re.compile(r"[A-Za-z0-9._:\-]{1,128}\Z")


class _Projection(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceInterval(_Projection):
    """An exact source-declared interval; absence is not a zero-length interval."""

    start: str
    end: str


class ComparisonValue(_Projection):
    """Allowed source fields at one immutable graph revision."""

    kind: EvidenceObjectKind
    version: str
    state: EvidenceObjectState
    digest: str | None
    recorded_at: str
    unit_ucum: str | None
    parameter_status: Literal["recorded", "unavailable"]
    route_ref: str | None
    interval: EvidenceInterval | None


class ObjectComparison(_Projection):
    """An added, removed or field-changed graph-local source reference."""

    source_ref: str
    base: ComparisonValue | None
    target: ComparisonValue | None
    changed_fields: list[str]
    old_evidence_transfer: Literal["not_affected", "requires_new_evidence"]
    qualification_implication: Literal["recheck_required", "not_assessed"]


class RelationComparison(_Projection):
    """An exact edge addition, removal or changed typed relationship."""

    relation_id: str
    base: tuple[str, str, EvidenceRelationType] | None
    target: tuple[str, str, EvidenceRelationType] | None


class DeliveryStage(_Projection):
    """Recorded stage inventory, not independent delivery verification."""

    availability: Literal["present", "missing", "withdrawn", "unavailable"]
    source_refs: list[str]
    exact_intervals: list[EvidenceInterval]
    interval_status: Literal["recorded", "unavailable"]


class EvidenceLens(_Projection):
    """Graph-declared claim support, contradiction and unavailable references."""

    supports: list[str]
    contradicts: list[str]
    unavailable: list[str]
    adverse_events: list[str]
    outcomes: list[str]


class EvidenceComparison(_Projection):
    """Owner-scoped exact two-revision diff with no inferred causal outcome."""

    schema_version: Literal["fluctara.evidence-comparison.v1"] = Field(alias="schema")
    base_revision: int
    base_revision_digest: str
    target_revision: int
    target_revision_digest: str
    current_revision: int
    current_revision_digest: str
    causal_conclusion: Literal["not_inferred"] = "not_inferred"
    inference_status: Literal["unavailable"] = "unavailable"
    source_state_basis: Literal["recorded_graph_only"] = "recorded_graph_only"
    delivery: dict[str, DeliveryStage]
    evidence: EvidenceLens
    objects: list[ObjectComparison]
    relations: list[RelationComparison]


class RedactedObjectChange(_Projection):
    """Share-safe field change without caller-supplied source identifiers."""

    handle: str
    kind: EvidenceObjectKind
    changed_fields: list[str]
    base_state: EvidenceObjectState | None
    target_state: EvidenceObjectState | None
    base_digest: str | None
    target_digest: str | None
    old_evidence_transfer: Literal["not_affected", "requires_new_evidence"]
    qualification_implication: Literal["recheck_required", "not_assessed"]


class RedactedDeliveryStage(_Projection):
    """Recorded stage state without subject, route or interval values."""

    availability: Literal["present", "missing", "withdrawn", "unavailable"]
    source_count: int
    interval_status: Literal["recorded", "unavailable"]


class RedactedEvidenceCounts(_Projection):
    """Counts retain negative and adverse evidence without exposing identities."""

    supports: int
    contradicts: int
    unavailable: int
    adverse_events: int
    outcomes: int


class EvidenceComparisonExport(_Projection):
    """Digest-bound machine-readable diff with private source values removed."""

    schema_version: Literal["fluctara.evidence-comparison-export.v1"] = Field(alias="schema")
    base_revision: int
    base_revision_digest: str
    target_revision: int
    target_revision_digest: str
    current_revision: int
    current_revision_digest: str
    causal_conclusion: Literal["not_inferred"] = "not_inferred"
    inference_status: Literal["unavailable"] = "unavailable"
    source_state_basis: Literal["recorded_graph_only"] = "recorded_graph_only"
    delivery: dict[str, RedactedDeliveryStage]
    evidence: RedactedEvidenceCounts
    objects: list[RedactedObjectChange]
    changed_relation_count: int


def _interval(metadata: Mapping[str, object]) -> EvidenceInterval | None:
    start = metadata.get("interval_start")
    end = metadata.get("interval_end")
    if not isinstance(start, str) or not isinstance(end, str):
        return None
    try:
        first = datetime.fromisoformat(start.replace("Z", "+00:00"))
        last = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError:
        return None
    if first.tzinfo is None or last.tzinfo is None or first >= last:
        return None
    return EvidenceInterval(start=start, end=end)


def _value(item: EvidenceObject) -> ComparisonValue:
    unit = item.metadata.get("unit_ucum")
    route = item.metadata.get("route_ref")
    parameter = item.metadata.get("parameter_value")
    return ComparisonValue(
        kind=item.kind,
        version=item.version,
        state=item.state,
        digest=item.digest,
        recorded_at=item.recorded_at,
        unit_ucum=unit if isinstance(unit, str) and _UNIT.fullmatch(unit) else None,
        parameter_status="recorded" if parameter is not None else "unavailable",
        route_ref=route if isinstance(route, str) and _ROUTE.fullmatch(route) else None,
        interval=_interval(item.metadata),
    )


def _delivery(graph: EvidenceGraphRevision) -> dict[str, DeliveryStage]:
    stages = {
        "programme": EvidenceObjectKind.PROGRAMME,
        "compiler": EvidenceObjectKind.COMPILER_RUN,
        "qualification": EvidenceObjectKind.SETUP_QUALIFICATION,
        "receipt": EvidenceObjectKind.DELIVERY_RECEIPT,
        "observation": EvidenceObjectKind.MEASURE,
    }
    result: dict[str, DeliveryStage] = {}
    for name, kind in stages.items():
        items = sorted(
            (item for item in graph.objects if item.kind is kind), key=lambda x: x.object_id
        )
        states = {item.state for item in items}
        if EvidenceObjectState.PRESENT in states:
            availability: Literal["present", "missing", "withdrawn", "unavailable"] = "present"
        elif EvidenceObjectState.WITHDRAWN in states:
            availability = "withdrawn"
        elif EvidenceObjectState.MISSING in states:
            availability = "missing"
        else:
            availability = "unavailable"
        intervals = [interval for item in items if (interval := _interval(item.metadata))]
        result[name] = DeliveryStage(
            availability=availability,
            source_refs=[f"{kind.value}:{item.object_id}" for item in items],
            exact_intervals=intervals,
            interval_status="recorded" if intervals else "unavailable",
        )
    return result


def _evidence(graph: EvidenceGraphRevision) -> EvidenceLens:
    objects = {item.object_id: item for item in graph.objects}
    supports: set[str] = set()
    contradicts: set[str] = set()
    unavailable: set[str] = set()
    for relation in graph.relations:
        if relation.relation_type not in {
            EvidenceRelationType.SUPPORTS_CLAIM,
            EvidenceRelationType.CONTRADICTS_CLAIM,
        }:
            continue
        source = objects[relation.source_object_id]
        target = objects[relation.target_object_id]
        claim = f"{target.kind.value}:{target.object_id}"
        if (
            source.state is not EvidenceObjectState.PRESENT
            or target.state is not EvidenceObjectState.PRESENT
        ):
            unavailable.add(claim)
        elif relation.relation_type is EvidenceRelationType.SUPPORTS_CLAIM:
            supports.add(claim)
        else:
            contradicts.add(claim)
    return EvidenceLens(
        supports=sorted(supports),
        contradicts=sorted(contradicts),
        unavailable=sorted(unavailable),
        adverse_events=sorted(
            f"{item.kind.value}:{item.object_id}"
            for item in graph.objects
            if item.kind is EvidenceObjectKind.ADVERSE_EVENT
        ),
        outcomes=sorted(
            f"{item.kind.value}:{item.object_id}"
            for item in graph.objects
            if item.kind is EvidenceObjectKind.OUTCOME
        ),
    )


def compare_evidence_revisions(
    base_source: Mapping[str, Any],
    target_source: Mapping[str, Any],
    current_source: Mapping[str, Any],
) -> EvidenceComparison:
    """Validate digest-bound source revisions and compare every allowed field.

    Call only after one owner-scoped, integrity-checked store snapshot. No raw
    metadata, subject mapping, chain MAC or study inference enters the result.
    """
    graphs = [
        EvidenceGraphRevision.model_validate(source["graph"])
        for source in (base_source, target_source, current_source)
    ]
    for source, graph in zip((base_source, target_source, current_source), graphs, strict=True):
        if evidence_graph_digest(graph) != source.get("revision_digest"):
            raise ValueError("evidence comparison source digest mismatch")
    base, target, current = graphs
    if not (base.graph_id == target.graph_id == current.graph_id):
        raise ValueError("evidence comparison graph identity mismatch")
    if not 1 <= base.revision < target.revision <= current.revision:
        raise ValueError("evidence comparison requires ascending revisions")
    base_objects = {item.object_id: item for item in base.objects}
    target_objects = {item.object_id: item for item in target.objects}
    before = {object_id: _value(item) for object_id, item in base_objects.items()}
    after = {object_id: _value(item) for object_id, item in target_objects.items()}
    objects: list[ObjectComparison] = []
    for object_id in sorted(before.keys() | after.keys()):
        prior = before.get(object_id)
        newer = after.get(object_id)
        changed = [
            field
            for field in ComparisonValue.model_fields
            if prior is None or newer is None or getattr(prior, field) != getattr(newer, field)
        ]
        base_parameter = (
            base_objects[object_id].metadata.get("parameter_value")
            if object_id in base_objects
            else None
        )
        target_parameter = (
            target_objects[object_id].metadata.get("parameter_value")
            if object_id in target_objects
            else None
        )
        if base_parameter != target_parameter:
            changed.append("parameter_value")
        if not changed:
            continue
        source_object = (
            target_objects[object_id] if object_id in target_objects else base_objects[object_id]
        )
        objects.append(
            ObjectComparison(
                source_ref=f"{source_object.kind.value}:{object_id}",
                base=prior,
                target=newer,
                changed_fields=sorted(changed),
                old_evidence_transfer=(
                    "requires_new_evidence"
                    if any(
                        field in changed
                        for field in (
                            "kind",
                            "version",
                            "state",
                            "digest",
                            "route_ref",
                            "interval",
                            "parameter_value",
                            "unit_ucum",
                        )
                    )
                    else "not_affected"
                ),
                qualification_implication=(
                    "recheck_required"
                    if source_object.kind
                    in {
                        EvidenceObjectKind.PROGRAMME,
                        EvidenceObjectKind.PROTOCOL_PACKAGE,
                        EvidenceObjectKind.COMPILER_RUN,
                        EvidenceObjectKind.SETUP_QUALIFICATION,
                        EvidenceObjectKind.DELIVERY_RECEIPT,
                    }
                    and any(
                        field in changed
                        for field in (
                            "version",
                            "digest",
                            "state",
                            "kind",
                            "route_ref",
                            "interval",
                            "parameter_value",
                            "unit_ucum",
                        )
                    )
                    else "not_assessed"
                ),
            )
        )
    prior_relations = {
        item.relation_id: (item.source_object_id, item.target_object_id, item.relation_type)
        for item in base.relations
    }
    new_relations = {
        item.relation_id: (item.source_object_id, item.target_object_id, item.relation_type)
        for item in target.relations
    }
    relations = [
        RelationComparison(
            relation_id=relation_id,
            base=prior_relations.get(relation_id),
            target=new_relations.get(relation_id),
        )
        for relation_id in sorted(prior_relations.keys() | new_relations.keys())
        if prior_relations.get(relation_id) != new_relations.get(relation_id)
    ]
    return EvidenceComparison(
        schema="fluctara.evidence-comparison.v1",
        base_revision=base.revision,
        base_revision_digest=str(base_source["revision_digest"]),
        target_revision=target.revision,
        target_revision_digest=str(target_source["revision_digest"]),
        current_revision=current.revision,
        current_revision_digest=str(current_source["revision_digest"]),
        delivery=_delivery(target),
        evidence=_evidence(target),
        objects=objects,
        relations=relations,
    )


def redact_evidence_comparison(comparison: EvidenceComparison) -> EvidenceComparisonExport:
    """Remove graph-local IDs, versions, routes, intervals and metadata values.

    Handles are stable only within this exact two-revision export. Digests and
    field names remain so a recipient can check which evidence version changed.
    """
    redacted_objects: list[RedactedObjectChange] = []
    for index, change in enumerate(comparison.objects, start=1):
        source = cast(ComparisonValue, change.target or change.base)
        redacted_objects.append(
            RedactedObjectChange(
                handle=f"object-{index:03d}",
                kind=source.kind,
                changed_fields=change.changed_fields,
                base_state=change.base.state if change.base is not None else None,
                target_state=change.target.state if change.target is not None else None,
                base_digest=change.base.digest if change.base is not None else None,
                target_digest=change.target.digest if change.target is not None else None,
                old_evidence_transfer=change.old_evidence_transfer,
                qualification_implication=change.qualification_implication,
            )
        )
    return EvidenceComparisonExport(
        schema="fluctara.evidence-comparison-export.v1",
        base_revision=comparison.base_revision,
        base_revision_digest=comparison.base_revision_digest,
        target_revision=comparison.target_revision,
        target_revision_digest=comparison.target_revision_digest,
        current_revision=comparison.current_revision,
        current_revision_digest=comparison.current_revision_digest,
        delivery={
            name: RedactedDeliveryStage(
                availability=stage.availability,
                source_count=len(stage.source_refs),
                interval_status=stage.interval_status,
            )
            for name, stage in comparison.delivery.items()
        },
        evidence=RedactedEvidenceCounts(
            supports=len(comparison.evidence.supports),
            contradicts=len(comparison.evidence.contradicts),
            unavailable=len(comparison.evidence.unavailable),
            adverse_events=len(comparison.evidence.adverse_events),
            outcomes=len(comparison.evidence.outcomes),
        ),
        objects=redacted_objects,
        changed_relation_count=len(comparison.relations),
    )


__all__ = [
    "EvidenceComparison",
    "EvidenceComparisonExport",
    "compare_evidence_revisions",
    "redact_evidence_comparison",
]
