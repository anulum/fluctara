# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Owner-scoped evidence inspector API tests
"""Exercise real auth, immutable store, latest revision and redacted projection."""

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
    """Create a real app with an isolated file-backed graph authority."""
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(tmp_path / "evidence.db"))
    reset_evidence_graph_store()
    try:
        yield create_app()
    finally:
        reset_evidence_graph_store()


def _client(app: Any, owner: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, _AUTH_SECRET)}"
    return client


def _request() -> dict[str, Any]:
    graph = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))["graph"]
    return {
        "subject_id": "private-subject-map-1",
        "idempotency_key": "map-01-create",
        "purpose_id": graph["purpose_id"],
        "objects": graph["objects"],
        "relations": graph["relations"],
    }


def test_inspection_is_exact_latest_owner_scoped_and_redacted(app: Any) -> None:
    """Foreign and anonymous callers never receive graph IDs or node details."""
    owner = _client(app, "map-owner")
    foreign = _client(app, "map-foreign")
    created = owner.post("/api/v1/evidence-graphs", json=_request()).json()
    graph_id = created["graph"]["graph_id"]
    path = f"/api/v1/evidence-graphs/{graph_id}/inspection"
    assert TestClient(app).get(path, params={"expected_revision": 1}).status_code == 401
    assert foreign.get(path, params={"expected_revision": 1}).status_code == 404
    assert owner.get(path).status_code == 422
    response = owner.get(path, params={"expected_revision": 1})
    assert response.status_code == 200
    projection = response.json()
    assert projection["revision_digest"] == created["revision_digest"]
    assert len(projection["nodes"]) == len(created["graph"]["objects"])
    assert len(projection["edges"]) == len(created["graph"]["relations"])
    assert [node["node_id"] for node in projection["nodes"]] == sorted(
        node["object_id"] for node in created["graph"]["objects"]
    )
    assert "subject_ref" not in response.text
    assert "private-subject-map-1" not in response.text
    assert "source_class" not in response.text
    assert "revision_mac" not in response.text
    assert owner.get(path, params={"expected_revision": 1}).json() == projection


def test_inspection_rejects_stale_revision_after_correction(app: Any) -> None:
    """A correction updates current state without rewriting prior revision."""
    owner = _client(app, "map-owner")
    created = owner.post("/api/v1/evidence-graphs", json=_request()).json()
    graph_id = created["graph"]["graph_id"]
    objects = created["graph"]["objects"]
    missing = next(item for item in objects if item["object_id"] == "measure-1")
    missing["state"] = "present"
    missing["digest"] = f"sha256:{'d' * 64}"
    correction = owner.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json={
            "expected_revision": 1,
            "correction_reason": "measure-restored",
            "objects": objects,
            "relations": created["graph"]["relations"],
        },
    )
    assert correction.status_code == 201
    path = f"/api/v1/evidence-graphs/{graph_id}/inspection"
    assert owner.get(path, params={"expected_revision": 1}).status_code == 409
    projection = owner.get(path, params={"expected_revision": 2}).json()
    assert projection["revision"] == 2
    assert projection["revision_digest"] == correction.json()["revision_digest"]
    assert (
        next(item for item in projection["nodes"] if item["node_id"] == "measure-1")["status"]
        == "present"
    )
