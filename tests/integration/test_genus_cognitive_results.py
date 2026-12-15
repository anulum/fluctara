# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS cognitive results are kept only under PUR-COGNITIVE
"""Cognitive assessment results are kept under their own explicit choice, and only then.

Owner decision #23: the GENUS battery's results are health data, kept under
``PUR-COGNITIVE`` with an explicit grant and deleted when the grant ends. These tests drive
the real routes of a fresh application per account and check: no result without the choice,
also when only another purpose was granted; results survive a restart and stay the baseline;
another account never reads them; withdrawal and refusal delete them for good; a withdrawal
racing a write leaves nothing behind; every kept and erased result leaves a metadata-only
audit event; and the stored rows are sealed at rest.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.genus as genus_module
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.db.engine import get_session
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import PURPOSES, RETENTION_PROFILES, notice_version_for
from fluctara.server import create_app
from tests.report_order_support import withdraw_during_insert

_GENUS = "/api/v1/genus"
_CONSENT = "/api/v1/privacy/consent"
_COGNITIVE = "PUR-COGNITIVE"
_WRITES: dict[str, dict[str, object]] = {
    "/assess/pre": {"test_type": "digit_span_forward", "max_span": 5},
    "/assess/post": {"test_type": "digit_span_forward", "max_span": 7},
    "/score/face-name": {"correct": 6, "total": 8},
    "/score/trail-making": {"time_s": 31.0, "version": "A"},
    "/score/verbal-fluency": {"word_count": 17},
    "/score/stroop": {"congruent_time_s": 10.0, "incongruent_time_s": 22.0},
    "/score/n-back": {"hits": 9, "misses": 1, "false_alarms": 1},
    "/score/clock-drawing": {},
}


@pytest.fixture(autouse=True)
def _rights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give each test its own rights store, so choices never meet across tests."""

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "cognitive-rights.db"))
    reset_rights_store()
    try:
        yield
    finally:
        reset_rights_store()


@pytest.fixture
def app() -> FastAPI:
    """Build a fresh application for the test."""

    return create_app()


def _account() -> str:
    """Return a new account id of the platform's length."""

    return f"cog-{uuid4().hex[:12]}"


def _as(app: FastAPI, user: str) -> TestClient:
    """Return a client authenticated as ``user``."""

    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user, get_auth_secret())}"
    return client


def _choose(client: TestClient, purpose: str, granted: bool) -> None:
    """Record the caller's choice for ``purpose`` through the consent route."""

    reply = client.post(_CONSENT, json={"purpose": purpose, "granted": granted})
    assert reply.status_code == 200, reply.text


def _stored_rows(user: str) -> list[GenericStore]:
    """Return the account's stored cognitive rows, read directly from the database."""

    with get_session() as db:
        return (
            db.query(GenericStore)
            .filter_by(engine="cognitive_results", user_id=user)
            .order_by(GenericStore.id)
            .all()
        )


def _audit(client: TestClient) -> list[dict[str, object]]:
    """Return the caller's cognitive audit events from the privacy audit route."""

    events = client.get("/api/v1/privacy/audit").json()
    return [event for event in events if event["resource_type"] == "cognitive_result"]


def test_the_purpose_and_its_retention_are_registered_as_decided() -> None:
    """``PUR-COGNITIVE`` is optional, explicit and deletes on withdrawal, refusal or erasure."""

    purpose = PURPOSES[_COGNITIVE]
    assert purpose.optional
    assert purpose.grant_mode == "active_explicit_grant"
    assert purpose.retention_profile == "RET-COGNITIVE"
    assert notice_version_for(_COGNITIVE) == "2026-12-15.1"
    retention = RETENTION_PROFILES["RET-COGNITIVE"]
    assert (retention.action, retention.approved) == ("delete", True)


@pytest.mark.parametrize("granted_instead", [None, "PUR-BIOMETRIC", "PUR-PERSONALISE"])
def test_without_the_cognitive_choice_nothing_is_kept(
    app: FastAPI, granted_instead: str | None
) -> None:
    """Every scoring route refuses with 403 naming ``PUR-COGNITIVE``, also under another purpose."""

    user = _account()
    client = _as(app, user)
    if granted_instead is not None:
        _choose(client, granted_instead, True)
    for route, body in _WRITES.items():
        reply = client.post(f"{_GENUS}{route}", json=body)
        assert reply.status_code == 403, route
        detail = reply.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == _COGNITIVE
        assert detail["notice_version"] == "2026-12-15.1"
    assert client.get(f"{_GENUS}/results").json() == []
    assert _stored_rows(user) == []
    assert _audit(client) == []


def test_results_survive_a_restart_and_stay_the_baseline(app: FastAPI) -> None:
    """A result kept before a restart is read back after it and compared against."""

    user = _account()
    first = _as(app, user)
    _choose(first, _COGNITIVE, True)
    pre = first.post(f"{_GENUS}/assess/pre", json=_WRITES["/assess/pre"])
    assert pre.status_code == 200, pre.text
    assert pre.json()["result"]["baseline_score"] is None

    assert not hasattr(genus_module, "_battery")
    restarted = _as(create_app(), user)
    stored = restarted.get(f"{_GENUS}/results").json()
    assert [(r["test_type"], r["phase"], r["raw_score"]) for r in stored] == [
        ("digit_span_forward", "pre", 5.0)
    ]
    post = restarted.post(f"{_GENUS}/assess/post", json=_WRITES["/assess/post"]).json()
    assert post["result"]["baseline_score"] == stored[0]["normalized_score"]
    assert post["result"]["change_pct"] is not None
    assert len(restarted.get(f"{_GENUS}/results").json()) == 2


def test_another_account_never_reads_or_compares_against_them(app: FastAPI) -> None:
    """Results are scoped to their owner: no read, no shared baseline."""

    owner, other = _account(), _account()
    owner_client, other_client = _as(app, owner), _as(app, other)
    for client in (owner_client, other_client):
        _choose(client, _COGNITIVE, True)
    owner_client.post(f"{_GENUS}/assess/pre", json=_WRITES["/assess/pre"])
    assert other_client.get(f"{_GENUS}/results").json() == []
    first_of_other = other_client.post(f"{_GENUS}/assess/post", json=_WRITES["/assess/post"])
    assert first_of_other.json()["result"]["baseline_score"] is None
    assert [r["user_id"] for r in owner_client.get(f"{_GENUS}/results").json()] == [owner]


@pytest.mark.parametrize("ending", ["withdraw", "refuse"])
def test_ending_the_choice_deletes_every_result_for_good(app: FastAPI, ending: str) -> None:
    """Withdrawal or refusal deletes the results; a new grant does not bring them back."""

    user, neighbour = _account(), _account()
    client, neighbour_client = _as(app, user), _as(app, neighbour)
    for each in (client, neighbour_client):
        _choose(each, _COGNITIVE, True)
        for route, body in _WRITES.items():
            assert each.post(f"{_GENUS}{route}", json=body).status_code == 200, route
    assert len(_stored_rows(user)) == len(_WRITES)

    if ending == "withdraw":
        assert client.post(f"{_CONSENT}/withdraw/{_COGNITIVE}").json() == {"withdrawn": True}
    else:
        _choose(client, _COGNITIVE, False)

    assert _stored_rows(user) == []
    assert client.post(f"{_GENUS}/score/stroop", json=_WRITES["/score/stroop"]).status_code == 403
    _choose(client, _COGNITIVE, True)
    assert client.get(f"{_GENUS}/results").json() == []
    assert len(neighbour_client.get(f"{_GENUS}/results").json()) == len(_WRITES)


def test_a_withdrawal_racing_a_write_leaves_nothing_behind(app: FastAPI) -> None:
    """A write held at its insert while the withdrawal starts is deleted by that withdrawal."""

    user = _account()
    client = _as(app, user)
    _choose(client, _COGNITIVE, True)
    withdraw_during_insert(
        client,
        user,
        dict(client.headers),
        f"{_GENUS}/score/face-name",
        _WRITES["/score/face-name"],
        200,
        purpose=_COGNITIVE,
    )
    assert _stored_rows(user) == []
    _choose(client, _COGNITIVE, True)
    assert client.get(f"{_GENUS}/results").json() == []


def test_every_kept_and_erased_result_is_audited_without_scores(app: FastAPI) -> None:
    """The privacy audit names what was kept and erased, never a score."""

    user = _account()
    client = _as(app, user)
    _choose(client, _COGNITIVE, True)
    kept = client.post(f"{_GENUS}/score/face-name", json=_WRITES["/score/face-name"]).json()
    client.post(f"{_GENUS}/assess/pre", json=_WRITES["/assess/pre"])
    client.post(f"{_CONSENT}/withdraw/{_COGNITIVE}")

    events = _audit(client)
    assert [event["action"] for event in events] == [
        "cognitive_result_recorded",
        "cognitive_result_recorded",
        "cognitive_results_erased",
    ]
    assert events[0]["resource_id"] == kept["result_id"]
    assert json.loads(str(events[0]["details"])) == {"phase": "score", "test_type": "face_name"}
    assert json.loads(str(events[1]["details"])) == {
        "phase": "pre",
        "test_type": "digit_span_forward",
    }
    assert json.loads(str(events[2]["details"])) == {"count": 2}
    for event in events:
        assert "raw_score" not in str(event["details"])
        assert "normalized_score" not in str(event["details"])


def test_stored_results_are_sealed_at_rest(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """With a PHI key configured, the stored row holds no readable result field."""

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-cognitive-sealing-key")
    user = _account()
    client = _as(app, user)
    _choose(client, _COGNITIVE, True)
    client.post(f"{_GENUS}/score/verbal-fluency", json=_WRITES["/score/verbal-fluency"])
    (row,) = _stored_rows(user)
    for plain in ("verbal_fluency", "raw_score", "interpretation"):
        assert plain not in row.data_json
    assert client.get(f"{_GENUS}/results").json()[0]["test_type"] == "verbal_fluency"
