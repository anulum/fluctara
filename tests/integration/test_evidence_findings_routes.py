# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Route Tests
"""Authenticated HTTP proof for the evidence-finding commercial runtime."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.evidence_graph import reset_evidence_graph_store
from fluctara.contracts.evidence_findings import EvidenceFindingCreate
from fluctara.db.deps import get_db
from fluctara.db.models import Base, EvidenceFindingHeadRecord
from fluctara.evidence_findings.store import EvidenceFindingStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

ROOT = Path(__file__).resolve().parents[2]
GRAPH_FIXTURE = ROOT / "tests/fixtures/evidence_graph_v1_examples.json"
FINDING_FIXTURE = ROOT / "tests/fixtures/evidence_findings_v1_examples.json"


@pytest.fixture
def app_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[FastAPI, Engine, Path]]:
    """Create isolated real graph and relational stores behind the full app."""
    graph_path = tmp_path / "graphs.db"
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(graph_path))
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db() -> Iterator[Any]:
        with factory() as db:
            yield db

    reset_evidence_graph_store()
    app = create_app()
    app.dependency_overrides[get_db] = override_db
    try:
        yield app, engine, graph_path
    finally:
        reset_evidence_graph_store()
        engine.dispose()


def _client(app: FastAPI, owner: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, _AUTH_SECRET)}"
    return client


def _graph_request() -> dict[str, Any]:
    graph = json.loads(GRAPH_FIXTURE.read_text(encoding="utf-8"))["graph"]
    return {
        "subject_id": "private-subject-1",
        "idempotency_key": "finding-route-graph",
        "purpose_id": graph["purpose_id"],
        "objects": graph["objects"],
        "relations": graph["relations"],
    }


def _finding_request(graph: dict[str, Any], **updates: object) -> dict[str, Any]:
    payload = cast(
        dict[str, Any],
        deepcopy(json.loads(FINDING_FIXTURE.read_text(encoding="utf-8"))["null_result"]),
    )
    payload["subject_ref"] = graph["graph"]["subject_ref"]
    payload["source"] = {
        "object_id": "adverse_event-1",
        "version": "v1",
        "source_type": "evidence_graph_object",
        "sha256": f"sha256:{'a' * 64}",
    }
    payload["evidence_graph"] = {
        "graph_id": graph["graph"]["graph_id"],
        "revision": 1,
        "sha256": graph["revision_digest"],
    }
    payload.update(updates)
    return payload


def _revision_request(created: dict[str, Any]) -> dict[str, Any]:
    content = deepcopy(
        {
            key: value
            for key, value in created.items()
            if key
            not in {
                "schema",
                "finding_id",
                "revision",
                "operator_id",
                "recorded_at",
                "previous_revision_sha256",
                "previous_revision_mac",
                "correction_reason",
                "lifecycle",
                "finding_sha256",
                "revision_mac",
            }
        }
    )
    content["observation"]["reason_code"] = "source_reviewed"
    content.update(
        expected_revision=created["revision"],
        expected_sha256=created["finding_sha256"],
        correction_reason="source_review_completed",
    )
    return content


def test_authenticated_complete_finding_lifecycle_and_reports(
    app_context: tuple[FastAPI, Engine, Path],
) -> None:
    """One authenticated flow crosses every production finding route."""
    app, _engine, _graph_path = app_context
    client = _client(app, "owner")
    graph = client.post("/api/v1/evidence-graphs", json=_graph_request()).json()
    created_response = client.post("/api/v1/evidence-findings", json=_finding_request(graph))
    assert created_response.status_code == 201, created_response.text
    created = created_response.json()
    finding_id = created["finding_id"]

    assert client.get(f"/api/v1/evidence-findings/{finding_id}").json() == created
    assert client.get("/api/v1/evidence-findings").json() == [created]
    assert client.get(
        "/api/v1/evidence-findings",
        params={"kind": "null_result", "concern_level": "informational", "limit": 1},
    ).json() == [created]
    assert client.get("/api/v1/evidence-findings/impact-summary").json()["finding_ids"] == [
        finding_id
    ]
    assert (
        client.get(
            "/api/v1/evidence-findings/impact-summary", params={"claim_id": "absent"}
        ).json()["finding_ids"]
        == []
    )
    assert client.get("/api/v1/evidence-findings/aggregate").json()["suppressed"] is True
    assert (
        client.get(f"/api/v1/evidence-findings/{finding_id}/integrity").json()["verified_revisions"]
        == 1
    )
    assert client.get(f"/api/v1/evidence-findings/{finding_id}/export").json()["history"] == [
        created
    ]

    revised_response = client.post(
        f"/api/v1/evidence-findings/{finding_id}/revisions",
        json=_revision_request(created),
    )
    assert revised_response.status_code == 201, revised_response.text
    revised = revised_response.json()
    assert client.get(f"/api/v1/evidence-findings/{finding_id}/history").json() == [
        created,
        revised,
    ]
    withdrawn = client.post(
        f"/api/v1/evidence-findings/{finding_id}/withdrawals",
        json={
            "expected_revision": 2,
            "expected_sha256": revised["finding_sha256"],
            "reason_code": "owner_withdrawal",
        },
    )
    assert withdrawn.status_code == 201

    second = client.post(
        "/api/v1/evidence-findings",
        json=_finding_request(graph, finding_id="finding.rights", idempotency_key="request.rights"),
    ).json()
    pseudonymised = client.post(
        "/api/v1/evidence-findings/finding.rights/pseudonymisations",
        json={
            "expected_revision": 1,
            "expected_sha256": second["finding_sha256"],
            "reason_code": "rights_request_verified",
        },
    )
    assert pseudonymised.status_code == 201
    assert pseudonymised.json()["subject_ref"] == "subject:" + "0" * 32


def test_auth_owner_validation_and_mapped_failures(
    app_context: tuple[FastAPI, Engine, Path],
) -> None:
    """Authentication, isolation, conflict, size and relational integrity fail closed."""
    app, engine, _graph_path = app_context
    owner = _client(app, "owner")
    other = _client(app, "other")
    graph = owner.post("/api/v1/evidence-graphs", json=_graph_request()).json()
    payload = _finding_request(graph)
    created = owner.post("/api/v1/evidence-findings", json=payload).json()
    finding_id = created["finding_id"]

    assert TestClient(app).get("/api/v1/evidence-findings").status_code == 401
    foreign = other.get(f"/api/v1/evidence-findings/{finding_id}")
    assert (foreign.status_code, foreign.json()) == (404, {"detail": "evidence finding not found"})
    changed = deepcopy(payload)
    changed["observation"]["reason_code"] = "different"
    reused = owner.post("/api/v1/evidence-findings", json=changed)
    assert (reused.status_code, reused.json()) == (
        409,
        {"detail": "idempotency key conflicts with canonical request"},
    )
    absent_source = deepcopy(payload)
    absent_source["idempotency_key"] = "request.absent-source"
    absent_source["finding_id"] = "finding.absent-source"
    absent_source["source"]["object_id"] = "absent"
    missing_source = owner.post("/api/v1/evidence-findings", json=absent_source)
    assert (missing_source.status_code, missing_source.json()) == (
        404,
        {"detail": "exact evidence source object not found"},
    )
    stale = owner.post(
        f"/api/v1/evidence-findings/{finding_id}/revisions",
        json={**_revision_request(created), "expected_revision": 2},
    )
    assert (stale.status_code, stale.json()) == (
        409,
        {"detail": "evidence finding revision compare-and-set failed"},
    )

    # Add a thousand more valid, graph-backed findings to this owner's first one.
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        store = EvidenceFindingStore(db)
        for index in range(1000):
            request = EvidenceFindingCreate.model_validate(
                {
                    **payload,
                    "finding_id": f"finding.route.{index}",
                    "idempotency_key": f"request.route.{index}",
                }
            )
            store.create("owner", "owner", request)
    too_many = owner.get("/api/v1/evidence-findings")
    assert (too_many.status_code, too_many.json()) == (
        413,
        {"detail": "owner finding set exceeds bounded query limit"},
    )
    assert other.get("/api/v1/evidence-findings").status_code == 200
    with sessionmaker(bind=engine)() as db:
        db.execute(
            update(EvidenceFindingHeadRecord)
            .where(EvidenceFindingHeadRecord.finding_id == finding_id)
            .values(head_mac="0" * 64)
        )
        db.commit()
    assert owner.get(f"/api/v1/evidence-findings/{finding_id}").status_code == 503


def test_graph_integrity_failure_maps_to_service_unavailable(
    app_context: tuple[FastAPI, Engine, Path],
) -> None:
    """Authenticated evidence-graph corruption returns a bounded 503 response."""
    app, _engine, graph_path = app_context
    owner = _client(app, "owner")
    graph = owner.post("/api/v1/evidence-graphs", json=_graph_request()).json()
    import sqlite3

    with closing(sqlite3.connect(graph_path)) as conn, conn:
        conn.execute(
            "UPDATE evidence_graph_revisions SET revision_json='{}' WHERE graph_id=?",
            (graph["graph"]["graph_id"],),
        )
        conn.commit()
    response = owner.post("/api/v1/evidence-findings", json=_finding_request(graph))
    assert response.status_code == 503
    assert response.json() == {"detail": "Evidence finding integrity unavailable"}
