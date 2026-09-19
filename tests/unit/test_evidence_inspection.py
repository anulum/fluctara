# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Read-only evidence inspector projection tests
"""Stable, bounded graph projection with no private subject or metadata values."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.evidence_graph import EvidenceGraphRevision, evidence_graph_digest
from fluctara.inspection.evidence import project_evidence_graph

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/evidence_graph_v1_examples.json"


def _source() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_projection_stable_exact_redacted_and_stateful() -> None:
    source = _source()
    first = project_evidence_graph(source)
    second = project_evidence_graph(source)
    assert first == second
    assert first.graph_id == source["graph"]["graph_id"]
    assert first.revision == 1
    assert first.revision_digest == source["revision_digest"]
    assert [node.node_id for node in first.nodes] == sorted(
        node["object_id"] for node in source["graph"]["objects"]
    )
    assert [edge.edge_id for edge in first.edges] == sorted(
        edge["relation_id"] for edge in source["graph"]["relations"]
    )
    states = {node.node_id: node.status for node in first.nodes}
    assert states["measure-1"] == "missing"
    assert states["outcome-1"] == "withdrawn"
    assert first.causal_conclusion == "not_inferred"
    payload = first.model_dump_json()
    assert "subject:" not in payload
    assert "source_class" not in payload
    assert "revision_mac" not in payload
    assert "private-subject" not in payload


def test_projection_retains_cycles_and_rejects_unresolved_edges() -> None:
    source = _source()
    graph = source["graph"]
    graph["relations"].append(
        {
            "relation_id": "cycle-back",
            "source_object_id": "programme-1",
            "target_object_id": "context-1",
            "relation_type": "context_applies_to",
        }
    )
    # This function never traverses the graph; a cycle is represented once.
    source["revision_digest"] = evidence_graph_digest(EvidenceGraphRevision.model_validate(graph))
    assert len(project_evidence_graph(source).edges) == len(graph["relations"])
    graph["relations"][-1]["target_object_id"] = "not-present"
    with pytest.raises(ValidationError):
        project_evidence_graph(source)


def test_unit_metadata_is_included_only_when_it_is_a_bounded_unit_token() -> None:
    source = _source()
    node = source["graph"]["objects"][0]
    node["metadata"]["unit_ucum"] = "uV"
    source["revision_digest"] = evidence_graph_digest(
        EvidenceGraphRevision.model_validate(source["graph"])
    )
    assert project_evidence_graph(source).nodes[0].unit_ucum is None  # sorted by ID
    assert (
        next(
            item for item in project_evidence_graph(source).nodes if item.node_id == "profile-1"
        ).unit_ucum
        == "uV"
    )
    node["metadata"]["unit_ucum"] = "someone@example.test"
    source["revision_digest"] = evidence_graph_digest(
        EvidenceGraphRevision.model_validate(source["graph"])
    )
    assert (
        next(
            item for item in project_evidence_graph(source).nodes if item.node_id == "profile-1"
        ).unit_ucum
        is None
    )


def test_inspector_refuses_a_revision_digest_that_does_not_bind_its_graph() -> None:
    source = _source()
    source["revision_digest"] = f"sha256:{'0' * 64}"
    with pytest.raises(ValueError, match="digest mismatch"):
        project_evidence_graph(source)
