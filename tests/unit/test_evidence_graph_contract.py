# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Graph Contract Tests
"""Shared fixture, schema, correction, privacy, and causal-boundary tests."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.evidence_graph import (
    EvidenceGraphRevision,
    EvidenceObjectKind,
    EvidenceRelationType,
    canonical_evidence_graph_json,
    evidence_graph_digest,
    parse_evidence_graph,
    summarize_evidence_graph,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/evidence_graph_v1_examples.json"
SCHEMA_PATH = ROOT / "schemas/fluctara.evidence-graph.v1.schema.json"
Draft202012Validator = cast(Any, importlib.import_module("jsonschema")).Draft202012Validator
JsonSchemaValidationError = cast(
    Any,
    importlib.import_module("jsonschema").exceptions.ValidationError,
)


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


def test_fixture_validates_schema_digest_and_complete_vocabulary() -> None:
    """The shared example covers every object and relation kind."""
    value = _fixture()
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(value["graph"])
    graph = parse_evidence_graph(value["graph"])
    assert evidence_graph_digest(graph) == value["revision_digest"]
    assert summarize_evidence_graph(graph).model_dump(mode="json") == value["summary"]
    assert {item.kind for item in graph.objects} == set(EvidenceObjectKind)
    assert {item.relation_type for item in graph.relations} == set(EvidenceRelationType)
    assert json.loads(canonical_evidence_graph_json(graph)) == value["graph"]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("correction_reason",), "not-a-correction"),
        (("objects", 0, "state"), "missing"),
        (("objects", 7, "state"), "present"),
        (("objects", 0, "metadata"), {"subject_name": "forbidden"}),
    ],
)
def test_schema_rejects_lineage_availability_and_private_metadata(
    path: tuple[str | int, ...],
    value: object,
) -> None:
    """Portable schema enforcement matches the executable contract boundaries."""
    graph = _fixture()["graph"]
    cursor: Any = graph
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    with pytest.raises(JsonSchemaValidationError):
        Draft202012Validator(schema).validate(graph)


def test_parser_accepts_json_bytes_and_never_infers_causation() -> None:
    """All parser forms retain the fixed non-causal conclusion."""
    encoded = json.dumps(_fixture()["graph"]).encode()
    graph = parse_evidence_graph(encoded)
    assert isinstance(graph, EvidenceGraphRevision)
    assert graph.causal_conclusion == "not_inferred"
    assert "causes" not in {item.value for item in EvidenceRelationType}


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("objects", 0, "state"), "missing"),
        (("objects", 7, "state"), "present"),
        (("objects", 0, "metadata"), {"subject_name": "forbidden"}),
        (("relations", 0, "target_object_id"), "absent"),
        (("relations", 0, "source_object_id"), "context-1"),
        (("causal_conclusion",), "causal"),
    ],
)
def test_contract_rejects_false_availability_privacy_and_causal_state(
    path: tuple[str | int, ...],
    value: object,
) -> None:
    """Malformed evidence cannot cross the contract boundary."""
    graph = _fixture()["graph"]
    cursor: Any = graph
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value
    with pytest.raises(ValidationError):
        EvidenceGraphRevision.model_validate(graph)


def test_corrections_require_exact_lineage_and_unique_ids() -> None:
    """Revision and graph identity rules reject incomplete corrections."""
    graph = _fixture()["graph"]
    graph["correction_reason"] = "not-a-correction"
    with pytest.raises(ValidationError, match="revision one"):
        EvidenceGraphRevision.model_validate(graph)

    graph = _fixture()["graph"]
    graph["revision"] = 2
    with pytest.raises(ValidationError, match="previous digest"):
        EvidenceGraphRevision.model_validate(graph)
    graph["previous_revision_digest"] = f"sha256:{'d' * 64}"
    graph["correction_reason"] = "source-version-corrected"
    assert EvidenceGraphRevision.model_validate(graph).revision == 2

    graph = _fixture()["graph"]
    graph["objects"][1]["object_id"] = graph["objects"][0]["object_id"]
    with pytest.raises(ValidationError, match="object IDs"):
        EvidenceGraphRevision.model_validate(graph)

    graph = _fixture()["graph"]
    graph["relations"][1]["relation_id"] = graph["relations"][0]["relation_id"]
    with pytest.raises(ValidationError, match="relation IDs"):
        EvidenceGraphRevision.model_validate(graph)
