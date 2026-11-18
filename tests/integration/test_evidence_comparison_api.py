# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence comparison HTTP contract tests
"""Exercise authenticated historical comparison through the immutable graph store."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.evidence_graph import reset_evidence_graph_store
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/evidence_graph_v1_examples.json"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Run the public HTTP router against an isolated durable graph authority."""
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(tmp_path / "comparison.db"))
    reset_evidence_graph_store()
    try:
        yield create_app()
    finally:
        reset_evidence_graph_store()


def _client(app: Any, owner: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, _AUTH_SECRET)}"
    return client


def _create(owner: TestClient) -> dict[str, Any]:
    graph = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))["graph"]
    response = owner.post(
        "/api/v1/evidence-graphs",
        json={
            "subject_id": "private-map-comparison-subject",
            "idempotency_key": "comparison-create",
            "purpose_id": graph["purpose_id"],
            "objects": graph["objects"],
            "relations": graph["relations"],
        },
    )
    assert response.status_code == 201
    return cast(dict[str, Any], response.json())


def test_comparison_reports_exact_changed_fields_and_withdrawal(app: Any) -> None:
    """The current revision and historical correction remain distinct and redacted."""
    owner = _client(app, "comparison-owner")
    created = _create(owner)
    graph_id = created["graph"]["graph_id"]
    objects = created["graph"]["objects"]
    programme = next(item for item in objects if item["object_id"] == "programme-1")
    programme["version"] = "v2"
    programme["digest"] = f"sha256:{'d' * 64}"
    outcome = next(item for item in objects if item["object_id"] == "outcome-1")
    outcome["state"] = "present"
    corrected = owner.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json={
            "expected_revision": 1,
            "correction_reason": "exact-programme-correction",
            "objects": objects,
            "relations": created["graph"]["relations"],
        },
    )
    assert corrected.status_code == 201
    path = f"/api/v1/evidence-graphs/{graph_id}/comparison"
    response = owner.get(
        path,
        params={"base_revision": 1, "target_revision": 2, "expected_current_revision": 2},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["schema"] == "fluctara.evidence-comparison.v1"
    assert body["base_revision_digest"] == created["revision_digest"]
    assert body["target_revision_digest"] == corrected.json()["revision_digest"]
    assert body["causal_conclusion"] == "not_inferred"
    changes = {change["source_ref"]: change for change in body["objects"]}
    assert changes["programme:programme-1"]["changed_fields"] == ["digest", "version"]
    assert changes["programme:programme-1"]["qualification_implication"] == "recheck_required"
    assert changes["outcome:outcome-1"]["changed_fields"] == ["state"]
    assert changes["outcome:outcome-1"]["qualification_implication"] == "not_assessed"
    assert changes["outcome:outcome-1"]["base"]["state"] == "withdrawn"
    assert changes["outcome:outcome-1"]["target"]["state"] == "present"
    assert body["delivery"]["observation"]["availability"] == "missing"
    assert body["delivery"]["receipt"]["availability"] == "present"
    assert body["inference_status"] == "unavailable"
    assert "private-map-comparison-subject" not in response.text
    assert "subject_ref" not in response.text
    assert "source_class" not in response.text
    assert "revision_mac" not in response.text
    shared = owner.get(
        f"{path}/export",
        params={"base_revision": 1, "target_revision": 2, "expected_current_revision": 2},
    )
    assert shared.status_code == 200
    assert shared.json()["schema"] == "fluctara.evidence-comparison-export.v1"
    assert shared.json()["target_revision_digest"] == corrected.json()["revision_digest"]
    assert shared.json()["changed_relation_count"] == 0
    assert shared.json()["evidence"]["adverse_events"] == 1
    assert shared.json()["objects"][0]["handle"] == "object-001"
    for private_value in (
        "private-map-comparison-subject",
        "programme-1",
        "outcome-1",
        "source_class",
        "subject_ref",
        "revision_mac",
    ):
        assert private_value not in shared.text
    assert "version" not in shared.json()["objects"][0]
    assert "route_ref" not in shared.json()["objects"][0]
    assert "interval" not in shared.json()["objects"][0]


def test_comparison_refuses_foreign_stale_and_invalid_pairs(app: Any) -> None:
    """No historical comparison bypasses owner isolation or current-head binding."""
    owner = _client(app, "comparison-owner")
    foreign = _client(app, "comparison-foreign")
    created = _create(owner)
    graph_id = created["graph"]["graph_id"]
    path = f"/api/v1/evidence-graphs/{graph_id}/comparison"
    params = {"base_revision": 1, "target_revision": 1, "expected_current_revision": 1}
    assert TestClient(app).get(path, params=params).status_code == 401
    valid_shape = {"base_revision": 1, "target_revision": 2, "expected_current_revision": 2}
    assert foreign.get(path, params=valid_shape).status_code == 404
    assert owner.get(path, params=params).status_code == 422
    assert owner.get(path, params={**params, "target_revision": 2}).status_code == 422
    moved = owner.get(path, params=valid_shape)
    assert (moved.status_code, moved.json()) == (
        409,
        {"detail": "Evidence graph revision changed; reload comparison"},
    )


def test_comparison_tracks_recorded_interval_route_parameter_and_relation(app: Any) -> None:
    """Typed metadata changes are visible while parameter values stay private."""
    owner = _client(app, "comparison-owner")
    created = _create(owner)
    graph_id = created["graph"]["graph_id"]
    objects = created["graph"]["objects"]
    receipt = next(item for item in objects if item["object_id"] == "delivery_receipt-1")
    receipt["metadata"] = {
        "interval_start": "2026-09-19T14:00:00+02:00",
        "interval_end": "2026-09-19T14:10:00+02:00",
        "parameter_value": 10,
        "route_ref": "route-a",
        "unit_ucum": "Hz",
    }
    first = owner.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json={
            "expected_revision": 1,
            "correction_reason": "recorded-delivery-fields",
            "objects": objects,
            "relations": created["graph"]["relations"],
        },
    )
    assert first.status_code == 201
    receipt["metadata"] = {
        "interval_start": "2026-09-19T14:15:00+02:00",
        "interval_end": "2026-09-19T14:25:00+02:00",
        "parameter_value": 20,
        "route_ref": "route-b",
        "unit_ucum": "ms",
    }
    relations = [
        item for item in created["graph"]["relations"] if item["relation_id"] != "receipt-supports"
    ]
    second = owner.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json={
            "expected_revision": 2,
            "correction_reason": "recorded-route-correction",
            "objects": objects,
            "relations": relations,
        },
    )
    assert second.status_code == 201
    response = owner.get(
        f"/api/v1/evidence-graphs/{graph_id}/comparison",
        params={"base_revision": 2, "target_revision": 3, "expected_current_revision": 3},
    )
    assert response.status_code == 200
    body = response.json()
    receipt_change = next(
        item
        for item in body["objects"]
        if item["source_ref"] == "delivery_receipt:delivery_receipt-1"
    )
    assert receipt_change["changed_fields"] == [
        "interval",
        "parameter_value",
        "route_ref",
        "unit_ucum",
    ]
    assert receipt_change["base"]["interval"]["start"] == "2026-09-19T14:00:00+02:00"
    assert receipt_change["target"]["route_ref"] == "route-b"
    assert receipt_change["old_evidence_transfer"] == "requires_new_evidence"
    assert receipt_change["qualification_implication"] == "recheck_required"
    assert body["delivery"]["receipt"]["interval_status"] == "recorded"
    assert body["delivery"]["receipt"]["exact_intervals"][0]["end"] == "2026-09-19T14:25:00+02:00"
    assert body["relations"] == [
        {
            "relation_id": "receipt-supports",
            "base": ["delivery_receipt-1", "claim_state-1", "supports_claim"],
            "target": None,
        }
    ]
    assert body["evidence"]["supports"] == []
    assert '"parameter_value":20' not in response.text


def test_redacted_export_never_shares_caller_supplied_source_ids(app: Any) -> None:
    """Even an identifying graph-local ID is absent from the share projection."""
    owner = _client(app, "comparison-owner")
    created = _create(owner)
    graph_id = created["graph"]["graph_id"]
    objects = created["graph"]["objects"]
    next(item for item in objects if item["object_id"] == "programme-1")["object_id"] = (
        "private@example.test"
    )
    relations = created["graph"]["relations"]
    for relation in relations:
        if relation["source_object_id"] == "programme-1":
            relation["source_object_id"] = "private@example.test"
        if relation["target_object_id"] == "programme-1":
            relation["target_object_id"] = "private@example.test"
    correction = owner.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json={
            "expected_revision": 1,
            "correction_reason": "source-identifier-correction",
            "objects": objects,
            "relations": relations,
        },
    )
    assert correction.status_code == 201
    shared = owner.get(
        f"/api/v1/evidence-graphs/{graph_id}/comparison/export",
        params={"base_revision": 1, "target_revision": 2, "expected_current_revision": 2},
    )
    assert shared.status_code == 200
    assert "private@example.test" not in shared.text
    assert "programme-1" not in shared.text
    assert "subject:" not in shared.text
    assert len(shared.json()["objects"]) == 2
