# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Lifecycle Route Tests
"""Real FastAPI, auth, Evidence Graph and SQLite claim workflow proof."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.claims import get_claim_lifecycle_store, reset_claim_lifecycle_store
from fluctara.api.v1.evidence_graph import reset_evidence_graph_store
from fluctara.claims.contracts import ClaimPromotion, ClaimSubmission
from fluctara.claims.store import ClaimLifecycleStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

NOW = datetime(2026, 8, 26, 12, tzinfo=UTC)
DIGEST = f"sha256:{'a' * 64}"
API = "/api/v1/claims"
UNREPRESENTABLE_UTC = ("9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+01:00")
JSON_LONE_SURROGATE = chr(92) + "ud800"
REPLACEMENT = chr(0xFFFD)


@pytest.fixture
def claim_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Create one isolated real app with durable claim and evidence stores."""

    monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", str(tmp_path / "claims.db"))
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(tmp_path / "evidence.db"))
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "reviewer")
    reset_claim_lifecycle_store()
    reset_evidence_graph_store()
    try:
        yield create_app()
    finally:
        reset_claim_lifecycle_store()
        reset_evidence_graph_store()


def _client(app: Any, user_id: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _create_graph(
    client: TestClient,
    identity: str,
    *,
    claim_id: str | None = None,
    state: str = "present",
    contradict: bool = False,
) -> dict[str, object]:
    objects: list[dict[str, object]] = [
        {
            "object_id": f"source-{identity}",
            "kind": "measure",
            "version": "1",
            "state": state,
            "digest": None if state == "missing" else DIGEST,
            "recorded_at": NOW.isoformat(),
            "metadata": {},
        }
    ]
    relations: list[dict[str, str]] = []
    if claim_id is not None:
        objects.append(
            {
                "object_id": claim_id,
                "kind": "claim_state",
                "version": "1",
                "state": "present",
                "digest": DIGEST,
                "recorded_at": NOW.isoformat(),
                "metadata": {},
            }
        )
        relations.append(
            {
                "relation_id": f"relation-{identity}",
                "source_object_id": f"source-{identity}",
                "target_object_id": claim_id,
                "relation_type": "contradicts_claim" if contradict else "supports_claim",
            }
        )
    response = client.post(
        "/api/v1/evidence-graphs",
        json={
            "subject_id": "claim-subject",
            "idempotency_key": f"graph-{identity}",
            "purpose_id": "claim-review",
            "objects": objects,
            "relations": relations,
        },
    )
    assert response.status_code == 201
    envelope = response.json()
    return {
        "graph_id": envelope["graph"]["graph_id"],
        "graph_revision": envelope["graph"]["revision"],
        "graph_sha256": envelope["revision_digest"],
    }


def _submission(evidence: dict[str, object], **changes: object) -> dict[str, object]:
    body: dict[str, object] = {
        "idempotency_key": "claim-submission-1",
        "statement": "A bounded non-clinical product statement.",
        "origin": "evidence_review",
        "intended_use": "product_claim",
        "stage": "speculative",
        "source": {
            "source_id": "research-record-1",
            "source_version": "1",
            "source_sha256": DIGEST,
        },
        "evidence": [evidence],
        "expires_at": (NOW + timedelta(days=365)).isoformat(),
    }
    body.update(changes)
    return body


def _promotion(
    revision: int,
    target: str,
    evidence: dict[str, object],
    **changes: object,
) -> dict[str, object]:
    body: dict[str, object] = {
        "expected_revision": revision,
        "target_stage": target,
        "evidence": [evidence],
        "reason": f"Accountable review for {target}",
        "expires_at": (NOW + timedelta(days=365)).isoformat(),
        "reviewer_kind": "accountable_human",
    }
    body.update(changes)
    return body


def test_real_routes_cover_submission_human_promotion_history_and_revocation(
    claim_app: Any,
) -> None:
    """One real HTTP flow crosses auth, evidence, persistence and every mutation."""

    owner = _client(claim_app, "owner")
    reviewer = _client(claim_app, "reviewer")
    non_operator = _client(claim_app, "other")
    anonymous = TestClient(claim_app)
    initial_evidence = _create_graph(owner, "initial")

    assert anonymous.get(API).status_code == 401
    created_response = owner.post(API, json=_submission(initial_evidence))
    assert created_response.status_code == 201
    current = created_response.json()
    claim_id = current["claim_id"]
    assert current["stage"] == "speculative"
    assert owner.post(API, json=_submission(initial_evidence)).json() == current
    assert owner.get(API).json()["items"] == [current]
    assert owner.get(f"{API}/{claim_id}").json() == current
    assert non_operator.get(f"{API}/{claim_id}").status_code == 404
    assert non_operator.get(f"{API}/review-queue").status_code == 403
    assert reviewer.get(f"{API}/review-queue").json()["items"] == [current]

    for number, target in enumerate(
        ("exploratory", "measured", "analysed", "replicated", "product_supported"),
        start=2,
    ):
        evidence = _create_graph(owner, f"promotion-{number}", claim_id=claim_id)
        response = reviewer.post(
            f"{API}/{claim_id}/promotions",
            json=_promotion(current["revision"], target, evidence),
        )
        assert response.status_code == 201
        current = response.json()
        assert current["stage"] == target
        assert current["reviewer_id"] == "reviewer"

    history = owner.get(f"{API}/{claim_id}/history").json()
    assert [item["revision"] for item in history] == [1, 2, 3, 4, 5, 6]
    correction_evidence = _create_graph(owner, "correction")
    corrected = owner.post(
        f"{API}/{claim_id}/corrections",
        json={
            "expected_revision": 6,
            "statement": "A corrected evidence statement.",
            "intended_use": "evidence_statement",
            "evidence": [correction_evidence],
            "reason": "Source correction",
            "expires_at": (NOW + timedelta(days=300)).isoformat(),
        },
    )
    assert corrected.status_code == 201
    assert corrected.json()["stage"] == "speculative"
    revoked = owner.post(
        f"{API}/{claim_id}/revocations",
        json={"expected_revision": 7, "reason": "Evidence withdrawn"},
    )
    assert revoked.status_code == 201
    assert revoked.json()["disposition"] == "revoked"


def test_routes_reject_automation_bad_evidence_origins_and_conflicts(
    claim_app: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Automation, stale evidence, contradiction, Lab relabelling and BOLA fail closed."""

    owner = _client(claim_app, "owner")
    reviewer = _client(claim_app, "reviewer")
    initial = _create_graph(owner, "valid-initial")
    created = owner.post(API, json=_submission(initial)).json()
    claim_id = created["claim_id"]

    fresh = _create_graph(owner, "automation", claim_id=claim_id)
    automated = reviewer.post(
        f"{API}/{claim_id}/promotions",
        json=_promotion(1, "exploratory", fresh, reviewer_kind="automated_system"),
    )
    assert (automated.status_code, automated.json()) == (
        422,
        {"detail": "only an accountable human may approve a promotion"},
    )

    contradicted = _create_graph(owner, "contradicted", claim_id=claim_id, contradict=True)
    contradiction = reviewer.post(
        f"{API}/{claim_id}/promotions",
        json=_promotion(1, "exploratory", contradicted),
    )
    assert (contradiction.status_code, contradiction.json()) == (
        422,
        {"detail": "promotion evidence is missing, withdrawn, or contradictory"},
    )
    unlinked = _create_graph(owner, "unlinked")
    unlinked_response = reviewer.post(
        f"{API}/{claim_id}/promotions",
        json=_promotion(1, "exploratory", unlinked),
    )
    assert (unlinked_response.status_code, unlinked_response.json()) == (
        422,
        {"detail": "promotion evidence is missing, withdrawn, or contradictory"},
    )

    missing = _create_graph(owner, "missing", state="missing")
    assert (
        owner.post(
            API,
            json=_submission(missing, idempotency_key="missing-evidence"),
        ).status_code
        == 422
    )
    assert (
        owner.post(
            f"{API}/{claim_id}/corrections",
            json={
                "expected_revision": 1,
                "statement": "Correction",
                "intended_use": "evidence_statement",
                "evidence": [missing],
                "reason": "Missing evidence",
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            },
        ).status_code
        == 422
    )
    assert (
        owner.post(
            f"{API}/{claim_id}/corrections",
            json={
                "expected_revision": 2,
                "statement": "Correction",
                "intended_use": "evidence_statement",
                "evidence": [initial],
                "reason": "Stale revision",
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            },
        ).status_code
        == 409
    )
    assert (
        owner.post(
            f"{API}/{claim_id}/revocations",
            json={"expected_revision": 2, "reason": "Stale revision"},
        ).status_code
        == 409
    )
    stale = dict(initial)
    stale["graph_revision"] = 2
    assert (
        owner.post(
            API,
            json=_submission(stale, idempotency_key="stale-evidence"),
        ).status_code
        == 422
    )
    absent = dict(initial)
    absent["graph_id"] = "graph-absent"
    assert (
        owner.post(
            API,
            json=_submission(absent, idempotency_key="absent-evidence"),
        ).status_code
        == 422
    )

    lab = owner.post(
        API,
        json=_submission(
            initial,
            idempotency_key="lab-relabel",
            origin="experimental_lab",
            intended_use="product_claim",
            stage="product_supported",
        ),
    )
    assert (lab.status_code, lab.json()) == (
        422,
        {"detail": "cultural and Experimental Lab origins have fixed uses and stages"},
    )
    cultural = owner.post(
        API,
        json=_submission(
            initial,
            idempotency_key="cultural",
            origin="cultural_record",
            intended_use="cultural_context",
            stage="cultural",
        ),
    )
    assert cultural.status_code == 201
    cultural_id = cultural.json()["claim_id"]
    cultural_evidence = _create_graph(owner, "cultural-promotion", claim_id=cultural_id)
    assert (
        reviewer.post(
            f"{API}/{cultural_id}/promotions",
            json=_promotion(1, "exploratory", cultural_evidence),
        ).status_code
        == 422
    )

    assert (
        reviewer.post(
            f"{API}/missing/promotions",
            json=_promotion(1, "exploratory", fresh),
        ).status_code
        == 409
    )
    assert owner.get(f"{API}/missing").status_code == 404
    assert owner.get(f"{API}/missing/history").status_code == 404
    assert (
        owner.post(
            f"{API}/missing/corrections",
            json={
                "expected_revision": 1,
                "statement": "Correction",
                "intended_use": "evidence_statement",
                "evidence": [initial],
                "reason": "Correction",
                "expires_at": (NOW + timedelta(days=10)).isoformat(),
            },
        ).status_code
        == 404
    )
    assert (
        owner.post(
            f"{API}/missing/revocations",
            json={"expected_revision": 1, "reason": "Withdraw"},
        ).status_code
        == 404
    )

    promo_source = {
        "source_id": "disclosure-promo-source",
        "source_version": "1",
        "source_sha256": DIGEST,
    }
    promo_created = owner.post(
        API,
        json=_submission(initial, idempotency_key="disclosure-promo-claim", source=promo_source),
    )
    assert promo_created.status_code == 201
    promo_id = promo_created.json()["claim_id"]
    promo_ev = _create_graph(owner, "disclosure-promo-ev", claim_id=promo_id)
    promoted = reviewer.post(
        f"{API}/{promo_id}/promotions",
        json=_promotion(1, "exploratory", promo_ev),
    )
    assert promoted.status_code == 201

    truncated_page = owner.get(f"{API}/disclosures", params={"limit": 1})
    assert truncated_page.status_code == 200
    assert len(truncated_page.json()["items"]) == 1
    assert truncated_page.json()["truncated"] is True

    by_source = owner.get(f"{API}/disclosures", params={"source_id": "disclosure-promo-source"})
    assert by_source.status_code == 200
    assert by_source.json()["truncated"] is False
    assert [
        (item["claim_id"], item["active_for_disclosure"]) for item in by_source.json()["items"]
    ] == [(promo_id, True)]

    by_graph = owner.get(
        f"{API}/disclosures", params={"evidence_graph_id": str(promo_ev["graph_id"])}
    )
    assert by_graph.status_code == 200
    assert [item["claim_id"] for item in by_graph.json()["items"]] == [promo_id]

    by_multi_graph = owner.get(
        f"{API}/disclosures", params=[("evidence_graph_ids", str(promo_ev["graph_id"]))]
    )
    assert by_multi_graph.status_code == 200
    assert [item["claim_id"] for item in by_multi_graph.json()["items"]] == [promo_id]

    by_initial_graph = owner.get(
        f"{API}/disclosures", params={"evidence_graph_id": str(initial["graph_id"])}
    )
    assert by_initial_graph.status_code == 200
    assert {
        (item["claim_id"], item["active_for_disclosure"])
        for item in by_initial_graph.json()["items"]
    } == {(claim_id, True), (cultural_id, True)}

    advanced = owner.post(
        f"/api/v1/evidence-graphs/{initial['graph_id']}/revisions",
        json={
            "expected_revision": 1,
            "correction_reason": "advance-initial-revision",
            "objects": [
                {
                    "object_id": "source-valid-initial",
                    "kind": "measure",
                    "version": "2",
                    "state": "present",
                    "digest": DIGEST,
                    "recorded_at": NOW.isoformat(),
                    "metadata": {},
                }
            ],
            "relations": [],
        },
    )
    assert advanced.status_code == 201
    stale_disclosures = owner.get(
        f"{API}/disclosures", params={"evidence_graph_id": str(initial["graph_id"])}
    )
    assert stale_disclosures.status_code == 200
    stale_by_id = {
        item["claim_id"]: item["active_for_disclosure"]
        for item in stale_disclosures.json()["items"]
    }
    assert stale_by_id[cultural_id] is False
    assert stale_by_id[claim_id] is False

    contradicted_correction = owner.post(
        f"{API}/{claim_id}/corrections",
        json={
            "expected_revision": 1,
            "statement": "Corrected with contradicting evidence graph.",
            "intended_use": "evidence_statement",
            "evidence": [contradicted],
            "reason": "Attach contradicting graph",
            "expires_at": (NOW + timedelta(days=365)).isoformat(),
        },
    )
    assert contradicted_correction.status_code == 201
    contradicted_disclosures = owner.get(
        f"{API}/disclosures", params={"evidence_graph_id": str(contradicted["graph_id"])}
    )
    assert contradicted_disclosures.status_code == 200
    assert [
        (item["claim_id"], item["active_for_disclosure"])
        for item in contradicted_disclosures.json()["items"]
    ] == [(claim_id, False)]

    missing_claim = get_claim_lifecycle_store().submit_claim(
        "owner",
        ClaimSubmission.model_validate(
            _submission(missing, idempotency_key="direct-missing-disclosure")
        ),
    )
    missing_disclosures = owner.get(
        f"{API}/disclosures", params={"evidence_graph_id": str(missing["graph_id"])}
    )
    assert missing_disclosures.status_code == 200
    assert [
        (item["claim_id"], item["active_for_disclosure"])
        for item in missing_disclosures.json()["items"]
    ] == [(missing_claim.claim_id, False)]

    get_claim_lifecycle_store().promote_claim(
        "reviewer",
        promo_id,
        ClaimPromotion.model_validate(_promotion(2, "measured", unlinked)),
        evidence_clear=True,
    )
    unlinked_disclosures = owner.get(
        f"{API}/disclosures", params={"source_id": "disclosure-promo-source"}
    )
    assert unlinked_disclosures.status_code == 200
    assert [
        (item["claim_id"], item["revision"], item["active_for_disclosure"])
        for item in unlinked_disclosures.json()["items"]
    ] == [(promo_id, 3, False)]

    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(tmp_path / "empty-evidence.db"))
    reset_evidence_graph_store()
    detached_disclosures = owner.get(f"{API}/disclosures")
    assert detached_disclosures.status_code == 200
    assert detached_disclosures.json()["items"]
    assert all(
        item["active_for_disclosure"] is False for item in detached_disclosures.json()["items"]
    )


def test_routes_fail_closed_on_claim_storage_tamper(claim_app: Any, tmp_path: Path) -> None:
    """Authenticated route reads and writes translate persisted tamper to 503."""

    owner = _client(claim_app, "owner")
    initial = _create_graph(owner, "tamper")
    claim = owner.post(API, json=_submission(initial)).json()
    with closing(sqlite3.connect(tmp_path / "claims.db")) as connection, connection:
        connection.execute(
            "UPDATE claim_lifecycle_heads SET head_mac='tampered' WHERE claim_id=?",
            (claim["claim_id"],),
        )
    tampered = {"detail": "Claim integrity unavailable"}
    for response in (
        owner.get(API),
        owner.get(f"{API}/disclosures"),
        _client(claim_app, "reviewer").get(f"{API}/review-queue"),
        owner.get(f"{API}/{claim['claim_id']}"),
        owner.get(f"{API}/{claim['claim_id']}/history"),
    ):
        assert (response.status_code, response.json()) == (503, tampered)
        assert "head_mac" not in response.text


def test_write_routes_translate_real_evidence_integrity_and_unexpected_store_failure(
    claim_app: Any,
    tmp_path: Path,
) -> None:
    """Public writes expose authenticated corruption as 503 and unexpected faults as 500."""

    owner = _client(claim_app, "owner")
    evidence = _create_graph(owner, "evidence-tamper")
    disclosure_evidence = _create_graph(owner, "disclosure-evidence-tamper")
    assert (
        owner.post(
            API,
            json=_submission(disclosure_evidence, idempotency_key="disclosure-evidence-tamper"),
        ).status_code
        == 201
    )
    with closing(sqlite3.connect(tmp_path / "evidence.db")) as connection, connection:
        connection.execute(
            "UPDATE evidence_graph_revisions SET revision_json='{}' WHERE graph_id IN (?, ?)",
            (evidence["graph_id"], disclosure_evidence["graph_id"]),
        )
    corrupted = owner.post(API, json=_submission(evidence))
    assert (corrupted.status_code, corrupted.json()) == (
        503,
        {"detail": "Claim or evidence integrity unavailable"},
    )
    corrupted_disclosures = owner.get(f"{API}/disclosures")
    assert (corrupted_disclosures.status_code, corrupted_disclosures.json()) == (
        503,
        {"detail": "Claim or evidence integrity unavailable"},
    )

    reset_evidence_graph_store()
    clean_evidence = _create_graph(owner, "unexpected-store")
    closed_store = ClaimLifecycleStore(":memory:", integrity_key=b"x" * 32)
    closed_store.close()
    claim_app.dependency_overrides[get_claim_lifecycle_store] = lambda: closed_store
    failing_client = TestClient(claim_app, raise_server_exceptions=False)
    failing_client.headers["Authorization"] = owner.headers["Authorization"]
    try:
        assert (
            failing_client.post(
                API,
                json=_submission(clean_evidence, idempotency_key="unexpected-store"),
            ).status_code
            == 500
        )
    finally:
        claim_app.dependency_overrides.clear()


def test_claim_store_rotates_when_configured_path_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lazy process authority closes and replaces a stale configured path."""

    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", str(first))
    reset_claim_lifecycle_store()
    initial = get_claim_lifecycle_store()
    monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", str(second))
    replacement = get_claim_lifecycle_store()
    try:
        assert replacement is not initial
        assert replacement.path == str(second)
    finally:
        reset_claim_lifecycle_store()


def _post_with_lone_surrogate(
    client: TestClient,
    url: str,
    body: dict[str, object],
    field: str,
) -> Any:
    """POST ``body`` with ``field`` holding a lone UTF-16 surrogate escape, as JSON text."""

    text = json.dumps({**body, field: "@@field@@"}).replace(
        '"@@field@@"', f'"text {JSON_LONE_SURROGATE} end"'
    )
    return client.post(
        url, content=text.encode("ascii"), headers={"Content-Type": "application/json"}
    )


def _assert_field_refusal(response: Any, field: str, message: str) -> None:
    assert response.status_code == 422, response.text
    response.content.decode("utf-8")
    detail = response.json()["detail"]
    assert detail[0]["loc"] == ["body", field]
    assert message in detail[0]["msg"]
    assert "Overflow" not in response.text
    assert "codec" not in response.text


def test_writes_refuse_unrepresentable_expiry_and_lone_surrogates_without_mutation(
    claim_app: Any,
) -> None:
    """Malformed timestamps and text are 422 on every write route and change nothing."""

    owner = _client(claim_app, "owner")
    reviewer = _client(claim_app, "reviewer")
    evidence = _create_graph(owner, "boundary")
    for index, instant in enumerate(UNREPRESENTABLE_UTC):
        refused = owner.post(
            API,
            json=_submission(evidence, idempotency_key=f"edge-{index}", expires_at=instant),
        )
        _assert_field_refusal(refused, "expires_at", "outside the representable UTC range")
    lone_statement = _post_with_lone_surrogate(
        owner, API, _submission(evidence, idempotency_key="lone-text"), "statement"
    )
    _assert_field_refusal(lone_statement, "statement", "")
    assert REPLACEMENT in lone_statement.json()["detail"][0]["input"]
    lone_key = _post_with_lone_surrogate(owner, API, _submission(evidence), "idempotency_key")
    _assert_field_refusal(lone_key, "idempotency_key", "")
    assert owner.get(API).json()["items"] == []

    claim_id = owner.post(API, json=_submission(evidence)).json()["claim_id"]
    fresh = _create_graph(owner, "boundary-fresh", claim_id=claim_id)
    replacement = _create_graph(owner, "boundary-replacement")
    correction = {
        "expected_revision": 1,
        "statement": "Corrected statement",
        "intended_use": "evidence_statement",
        "evidence": [replacement],
        "reason": "Corrected source",
    }
    for instant in UNREPRESENTABLE_UTC:
        _assert_field_refusal(
            reviewer.post(
                f"{API}/{claim_id}/promotions",
                json=_promotion(1, "exploratory", fresh, expires_at=instant),
            ),
            "expires_at",
            "outside the representable UTC range",
        )
        _assert_field_refusal(
            owner.post(f"{API}/{claim_id}/corrections", json={**correction, "expires_at": instant}),
            "expires_at",
            "outside the representable UTC range",
        )
    _assert_field_refusal(
        _post_with_lone_surrogate(
            reviewer, f"{API}/{claim_id}/promotions", _promotion(1, "exploratory", fresh), "reason"
        ),
        "reason",
        "",
    )
    _assert_field_refusal(
        _post_with_lone_surrogate(
            owner, f"{API}/{claim_id}/revocations", {"expected_revision": 1}, "reason"
        ),
        "reason",
        "",
    )
    assert len(owner.get(f"{API}/{claim_id}/history").json()) == 1

    promoted = reviewer.post(
        f"{API}/{claim_id}/promotions", json=_promotion(1, "exploratory", fresh)
    )
    assert promoted.status_code == 201
    assert promoted.json()["revision"] == 2
    revoked = owner.post(
        f"{API}/{claim_id}/revocations", json={"expected_revision": 2, "reason": "Withdrawn"}
    )
    assert revoked.status_code == 201
    assert revoked.json()["disposition"] == "revoked"
