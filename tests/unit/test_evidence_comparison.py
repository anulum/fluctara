# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Historical evidence comparison projection tests
"""Validate the public immutable-revision projector against contract fixtures."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.evidence_graph import EvidenceGraphRevision, evidence_graph_digest
from fluctara.inspection.comparison import compare_evidence_revisions, redact_evidence_comparison

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/evidence_graph_v1_examples.json"


def _pair() -> tuple[dict[str, Any], dict[str, Any]]:
    base = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))
    target = deepcopy(base)
    target["graph"]["revision"] = 2
    target["graph"]["previous_revision_digest"] = base["revision_digest"]
    target["graph"]["correction_reason"] = "comparison-fixture-correction"
    target["revision_digest"] = evidence_graph_digest(
        EvidenceGraphRevision.model_validate(target["graph"])
    )
    return base, target


def test_projection_refuses_wrong_digest_graph_identity_and_revision_order() -> None:
    """No caller-supplied source envelope can replace a verified revision."""
    base, target = _pair()
    wrong_digest = deepcopy(target)
    wrong_digest["revision_digest"] = f"sha256:{'f' * 64}"
    with pytest.raises(ValueError, match="digest mismatch"):
        compare_evidence_revisions(base, wrong_digest, target)
    foreign = deepcopy(target)
    foreign["graph"]["graph_id"] = "different-graph"
    foreign["revision_digest"] = evidence_graph_digest(
        EvidenceGraphRevision.model_validate(foreign["graph"])
    )
    with pytest.raises(ValueError, match="identity mismatch"):
        compare_evidence_revisions(base, foreign, target)
    with pytest.raises(ValueError, match="ascending revisions"):
        compare_evidence_revisions(base, base, target)


def test_missing_withdrawn_and_invalid_intervals_are_explicit() -> None:
    """A missing source is not a zero interval, and withdrawn evidence stays visible."""
    base, target = _pair()
    graph = target["graph"]
    receipt = next(item for item in graph["objects"] if item["object_id"] == "delivery_receipt-1")
    receipt["state"] = "withdrawn"
    receipt["metadata"] = {"interval_start": "not-a-date", "interval_end": "2026-09-19T14:00:00Z"}
    graph["objects"] = [item for item in graph["objects"] if item["object_id"] != "measure-1"]
    graph["relations"] = [
        item for item in graph["relations"] if item["source_object_id"] != "measure-1"
    ]
    target["revision_digest"] = evidence_graph_digest(EvidenceGraphRevision.model_validate(graph))
    result = compare_evidence_revisions(base, target, target)
    assert result.delivery["receipt"].availability == "withdrawn"
    assert result.delivery["receipt"].interval_status == "unavailable"
    assert result.delivery["observation"].availability == "unavailable"
    assert result.evidence.unavailable == ["claim_state:claim_state-1"]
    assert "measure:measure-1" in {item.source_ref for item in result.objects}
    assert result.causal_conclusion == "not_inferred"
    shared = redact_evidence_comparison(result)
    assert shared.evidence.unavailable == 1
    assert "not-a-date" not in shared.model_dump_json()
    assert "delivery_receipt-1" not in shared.model_dump_json()


def test_naive_and_reversed_intervals_remain_unavailable() -> None:
    """Only ordered timezone-aware source intervals enter the projection."""
    base, target = _pair()
    receipt = next(
        item for item in target["graph"]["objects"] if item["object_id"] == "delivery_receipt-1"
    )
    for start, end in (
        ("2026-09-19T14:00:00", "2026-09-19T14:10:00"),
        ("2026-09-19T14:10:00Z", "2026-09-19T14:00:00Z"),
    ):
        receipt["metadata"] = {"interval_start": start, "interval_end": end}
        target["revision_digest"] = evidence_graph_digest(
            EvidenceGraphRevision.model_validate(target["graph"])
        )
        result = compare_evidence_revisions(base, target, target)
        assert result.delivery["receipt"].interval_status == "unavailable"


def test_unchanged_sources_are_not_reported_as_changes() -> None:
    """Revision metadata alone cannot fabricate per-source change rows."""
    base, target = _pair()
    result = compare_evidence_revisions(base, target, target)
    assert result.objects == []
    assert redact_evidence_comparison(result).objects == []
