# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Graph Route Tests
"""Authenticated HTTP proof for graph correction, query, export, and privacy."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.evidence_graph import (
    get_evidence_graph_store,
    reset_evidence_graph_store,
)
from fluctara.evidence.graph import EvidenceGraphStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/evidence_graph_v1_examples.json"


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


@pytest.fixture
def evidence_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Create an app with a file-backed isolated evidence authority."""
    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        str(tmp_path / "evidence.db"),
    )
    reset_evidence_graph_store()
    try:
        yield create_app()
    finally:
        reset_evidence_graph_store()


def _client(app: Any, owner: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, _AUTH_SECRET)}"
    return client


def _create_request() -> dict[str, Any]:
    graph = _fixture()["graph"]
    return {
        "subject_id": "private-subject-1",
        "idempotency_key": "http-graph-1",
        "purpose_id": graph["purpose_id"],
        "objects": graph["objects"],
        "relations": graph["relations"],
    }


def _correction(created: dict[str, Any]) -> dict[str, Any]:
    objects = created["graph"]["objects"]
    objects[7]["state"] = "present"
    objects[7]["digest"] = f"sha256:{'d' * 64}"
    return {
        "expected_revision": 1,
        "correction_reason": "measure-recovered",
        "objects": objects,
        "relations": created["graph"]["relations"],
    }


def test_evidence_routes_create_correct_query_export_and_pseudonymise(
    evidence_app: Any,
) -> None:
    """One authenticated flow crosses every production evidence boundary."""
    client = _client(evidence_app, "owner")
    created_response = client.post("/api/v1/evidence-graphs", json=_create_request())
    assert created_response.status_code == 201
    created = created_response.json()
    graph_id = created["graph"]["graph_id"]
    assert created["summary"]["missing_object_ids"] == ["measure-1"]
    assert created["summary"]["contradictory_claim_ids"] == ["claim_state-1"]
    assert created["graph"]["causal_conclusion"] == "not_inferred"

    corrected_response = client.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json=_correction(created),
    )
    assert corrected_response.status_code == 201
    corrected = corrected_response.json()
    assert corrected["graph"]["revision"] == 2
    assert corrected["summary"]["missing_object_ids"] == []

    assert client.get(f"/api/v1/evidence-graphs/{graph_id}").json() == corrected
    history = client.get(f"/api/v1/evidence-graphs/{graph_id}/history").json()
    assert [item["graph"]["revision"] for item in history] == [1, 2]
    queried = client.get(
        "/api/v1/evidence-graphs",
        params={
            "object_kind": "claim_state",
            "relation_type": "contradicts_claim",
        },
    ).json()
    assert [item["graph"]["graph_id"] for item in queried] == [graph_id]
    exported = client.get(f"/api/v1/evidence-graphs/{graph_id}/export").json()
    assert exported["subject_identity_included"] is False
    assert "private-subject-1" not in json.dumps(exported)
    integrity = client.get(f"/api/v1/evidence-graphs/{graph_id}/integrity").json()
    assert integrity["valid"] is True
    assert integrity["verified_revisions"] == 2
    pseudonymised = client.post(
        "/api/v1/evidence-graphs/subjects/pseudonymise",
        json={"subject_id": "private-subject-1"},
    ).json()
    assert pseudonymised == {"mapping_deleted": True, "retained_graphs": 1}


def test_evidence_routes_enforce_auth_owner_scope_and_conflicts(
    evidence_app: Any,
) -> None:
    """Anonymous, foreign, idempotency, and stale-writer paths fail closed."""
    owner = _client(evidence_app, "owner")
    attacker = _client(evidence_app, "attacker")
    created = owner.post("/api/v1/evidence-graphs", json=_create_request()).json()
    graph_id = created["graph"]["graph_id"]
    assert TestClient(evidence_app).get(f"/api/v1/evidence-graphs/{graph_id}").status_code == 401
    for suffix in ("", "/history", "/export", "/integrity"):
        assert attacker.get(f"/api/v1/evidence-graphs/{graph_id}{suffix}").status_code == 404
    replay = owner.post("/api/v1/evidence-graphs", json=_create_request())
    assert replay.status_code == 201
    assert replay.json()["graph"]["graph_id"] == graph_id
    changed = _create_request()
    changed["purpose_id"] = "different-purpose"
    reused = owner.post("/api/v1/evidence-graphs", json=changed)
    assert (reused.status_code, reused.json()) == (
        409,
        {"detail": "evidence graph idempotency key conflicts with canonical request"},
    )
    corrected = owner.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json=_correction(created),
    )
    assert corrected.status_code == 201
    stale = _correction(created)
    stale["correction_reason"] = "stale-writer"
    stale_response = owner.post(f"/api/v1/evidence-graphs/{graph_id}/revisions", json=stale)
    assert (stale_response.status_code, stale_response.json()) == (
        409,
        {"detail": "expected revision 1, current revision is 2"},
    )


def test_evidence_routes_reject_causal_and_fail_closed_on_tamper(
    evidence_app: Any,
    tmp_path: Path,
) -> None:
    """Client causal fields are forbidden and storage tamper returns 503."""
    client = _client(evidence_app, "owner")
    request = _create_request()
    request["causal_conclusion"] = "causal"
    assert client.post("/api/v1/evidence-graphs", json=request).status_code == 422
    request.pop("causal_conclusion")
    graph_id = client.post("/api/v1/evidence-graphs", json=request).json()["graph"]["graph_id"]
    with closing(sqlite3.connect(tmp_path / "evidence.db")) as conn, conn:
        conn.execute(
            "UPDATE evidence_graph_revisions SET revision_json='{}' WHERE graph_id=?",
            (graph_id,),
        )
    assert client.get(f"/api/v1/evidence-graphs/{graph_id}").status_code == 503


def test_evidence_routes_translate_every_integrity_failure(
    evidence_app: Any,
    tmp_path: Path,
) -> None:
    """A missing revision denies replay, correction, query, history and export until restored."""
    client = _client(evidence_app, "owner")
    collection = "/api/v1/evidence-graphs"
    request = _create_request()
    created = client.post(collection, json=request)
    assert created.status_code == 201
    graph_id = created.json()["graph"]["graph_id"]
    resource = f"{collection}/{graph_id}"
    correction = _correction(created.json())

    with closing(sqlite3.connect(tmp_path / "evidence.db")) as conn:
        # Simulate an incomplete restore in which the head survived but its revision did not.
        with conn:
            conn.execute(
                "CREATE TEMP TABLE saved_revision AS SELECT * FROM evidence_graph_revisions "
                "WHERE graph_id=? AND revision=1",
                (graph_id,),
            )
            removed = conn.execute(
                "DELETE FROM evidence_graph_revisions WHERE graph_id=? AND revision=1", (graph_id,)
            )
            assert removed.rowcount == 1

        for response in (
            client.post(collection, json=request),
            client.post(f"{resource}/revisions", json=correction),
            client.get(collection),
            client.get(f"{resource}/history"),
            client.get(f"{resource}/export"),
        ):
            assert (response.status_code, response.json()) == (
                503,
                {"detail": "Evidence graph integrity unavailable"},
            )

        with conn:
            conn.execute("INSERT INTO evidence_graph_revisions SELECT * FROM saved_revision")

    # No failed operation should have advanced the head or consumed the retry.
    replay = client.post(collection, json=request)
    assert replay.status_code == 201
    assert replay.json() == created.json()
    corrected = client.post(f"{resource}/revisions", json=correction)
    assert corrected.status_code == 201
    assert corrected.json()["graph"]["revision"] == 2
    assert client.get(f"{resource}/export").status_code == 200


def test_evidence_routes_return_not_found_for_absent_correction(
    evidence_app: Any,
) -> None:
    """Correction preserves the same foreign-or-absent 404 boundary as reads."""
    client = _client(evidence_app, "owner")
    response = client.post(
        "/api/v1/evidence-graphs/absent/revisions",
        json={
            "expected_revision": 1,
            "correction_reason": "correction",
            "objects": _create_request()["objects"],
            "relations": _create_request()["relations"],
        },
    )
    assert response.status_code == 404


def test_evidence_store_rotates_when_runtime_path_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lazy process authority closes and replaces a stale configured path."""
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(first))
    reset_evidence_graph_store()
    initial = get_evidence_graph_store()
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(second))
    replacement = get_evidence_graph_store()
    try:
        assert replacement is not initial
        assert replacement.path == str(second)
    finally:
        reset_evidence_graph_store()


def test_inspection_and_comparison_routes_fail_closed_with_503_on_tamper(
    evidence_app: Any,
    tmp_path: Path,
) -> None:
    """Real SQLite tamper on a multi-revision graph causes 503 on inspection and comparison."""
    client = _client(evidence_app, "owner")
    created = client.post("/api/v1/evidence-graphs", json=_create_request())
    assert created.status_code == 201
    graph_id = created.json()["graph"]["graph_id"]
    corrected = client.post(
        f"/api/v1/evidence-graphs/{graph_id}/revisions",
        json=_correction(created.json()),
    )
    assert corrected.status_code == 201

    class _DriftedDigestStore(EvidenceGraphStore):
        def get_graph(self, owner_id: str, gid: str) -> dict[str, Any] | None:
            envelope = super().get_graph(owner_id, gid)
            if envelope is not None:
                envelope = {**envelope, "revision_digest": f"sha256:{'0' * 64}"}
            return envelope

        def comparison_sources(
            self,
            owner_id: str,
            gid: str,
            base_revision: int,
            target_revision: int,
            expected_current_revision: int,
        ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
            sources = super().comparison_sources(
                owner_id,
                gid,
                base_revision,
                target_revision,
                expected_current_revision,
            )
            if sources is not None:
                base_src, target_src, current_src = sources
                sources = (
                    {**base_src, "revision_digest": f"sha256:{'0' * 64}"},
                    target_src,
                    current_src,
                )
            return sources

    drifted_store = _DriftedDigestStore(str(tmp_path / "evidence.db"))
    evidence_app.dependency_overrides[get_evidence_graph_store] = lambda: drifted_store
    try:
        drifted_inspection = client.get(
            f"/api/v1/evidence-graphs/{graph_id}/inspection",
            params={"expected_revision": 2},
        )
        assert (drifted_inspection.status_code, drifted_inspection.json()) == (
            503,
            {"detail": "Evidence graph inspection unavailable"},
        )
        assert "mismatch" not in drifted_inspection.text

        drifted_comparison = client.get(
            f"/api/v1/evidence-graphs/{graph_id}/comparison",
            params={"base_revision": 1, "target_revision": 2, "expected_current_revision": 2},
        )
        assert (drifted_comparison.status_code, drifted_comparison.json()) == (
            503,
            {"detail": "Evidence graph comparison unavailable"},
        )
        assert "mismatch" not in drifted_comparison.text
    finally:
        evidence_app.dependency_overrides.clear()
        drifted_store.close()

    with closing(sqlite3.connect(tmp_path / "evidence.db")) as conn, conn:
        conn.execute(
            "UPDATE evidence_graph_revisions SET revision_json='{}' "
            "WHERE graph_id=? AND revision=1",
            (graph_id,),
        )

    inspection = client.get(
        f"/api/v1/evidence-graphs/{graph_id}/inspection",
        params={"expected_revision": 2},
    )
    assert (inspection.status_code, inspection.json()) == (
        503,
        {"detail": "Evidence graph integrity unavailable"},
    )

    comparison = client.get(
        f"/api/v1/evidence-graphs/{graph_id}/comparison",
        params={"base_revision": 1, "target_revision": 2, "expected_current_revision": 2},
    )
    assert (comparison.status_code, comparison.json()) == (
        503,
        {"detail": "Evidence graph integrity unavailable"},
    )
