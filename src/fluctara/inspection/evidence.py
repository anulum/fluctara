# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Read-only evidence inspector projection
"""Project one exact evidence revision without revealing private source values.

The evidence graph is the authority for *references*, not for the current
contents of every referenced record. A relationship is explicitly non-causal.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from fluctara.contracts.evidence_graph import (
    EvidenceGraphRevision,
    EvidenceObjectState,
    EvidenceRelationType,
    evidence_graph_digest,
)


class _StrictProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InspectionNode(_StrictProjection):
    """Stable graph-local ID and redacted exact-source reference."""

    node_id: str
    kind: str
    version: str
    status: EvidenceObjectState
    unit_ucum: str | None
    source_ref: str
    evidence_digest: str | None
    contract_schema: Literal["fluctara.evidence-graph.v1/EvidenceObject"] = (
        "fluctara.evidence-graph.v1/EvidenceObject"
    )


class InspectionEdge(_StrictProjection):
    """One direct non-causal relation; no graph traversal is performed."""

    edge_id: str
    source_node_id: str
    target_node_id: str
    relation_type: EvidenceRelationType
    source_status: EvidenceObjectState
    target_status: EvidenceObjectState


class EvidenceInspection(_StrictProjection):
    """Bounded public shape of one owner-authorised latest graph revision."""

    schema_version: Literal["fluctara.evidence-inspection.v1"] = Field(alias="schema")
    graph_id: str
    revision: int
    revision_digest: str
    causal_conclusion: Literal["not_inferred"] = "not_inferred"
    nodes: list[InspectionNode]
    edges: list[InspectionEdge]
    limits: dict[str, int]


def project_evidence_graph(source: Mapping[str, Any]) -> EvidenceInspection:
    """Validate the exact revision and retain only stable, privacy-bounded fields.

    The caller must perform owner-scoped store retrieval before calling this
    function. The graph contract rejects dangling endpoints and bounds object
    and relation counts. A stale or wrong digest fails closed.
    """

    graph = EvidenceGraphRevision.model_validate(source["graph"])
    digest = evidence_graph_digest(graph)
    if digest != source.get("revision_digest"):
        raise ValueError("evidence inspection source revision digest mismatch")
    states = {item.object_id: item.state for item in graph.objects}
    nodes: list[InspectionNode] = []
    for item in sorted(graph.objects, key=lambda value: value.object_id):
        unit = item.metadata.get("unit_ucum")
        safe_unit = (
            unit
            if isinstance(unit, str) and re.fullmatch(r"[A-Za-z0-9.%/*^_+\-]{1,64}", unit)
            else None
        )
        nodes.append(
            InspectionNode(
                node_id=item.object_id,
                kind=item.kind.value,
                version=item.version,
                status=item.state,
                unit_ucum=safe_unit,
                source_ref=f"{item.kind.value}:{item.object_id}@{item.version}",
                evidence_digest=item.digest,
            )
        )
    edges = [
        InspectionEdge(
            edge_id=item.relation_id,
            source_node_id=item.source_object_id,
            target_node_id=item.target_object_id,
            relation_type=item.relation_type,
            source_status=states[item.source_object_id],
            target_status=states[item.target_object_id],
        )
        for item in sorted(graph.relations, key=lambda value: value.relation_id)
    ]
    return EvidenceInspection(
        schema="fluctara.evidence-inspection.v1",
        graph_id=graph.graph_id,
        revision=graph.revision,
        revision_digest=digest,
        nodes=nodes,
        edges=edges,
        limits={"max_nodes": 256, "max_edges": 512},
    )


__all__ = ["EvidenceInspection", "InspectionEdge", "InspectionNode", "project_evidence_graph"]
