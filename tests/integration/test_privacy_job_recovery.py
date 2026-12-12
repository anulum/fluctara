# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy job recovery integration tests
"""Exercise durable privacy jobs through the authenticated application and SQLite."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.engine import get_engine, get_session
from fluctara.db.models import Profile
from fluctara.privacy.orm_store import ORMPrivacyStore
from fluctara.privacy.rights import RightsJobStore, RightsOperation
from tests.conftest import make_authed_client
from tests.integration import test_privacy_routes

privacy_app = test_privacy_routes.privacy_app
ROOT = "/api/v1/privacy"
JOBS = f"{ROOT}/rights/jobs"
RECTIFY = f"{ROOT}/rectification/profile"
SUBJECT = "test_user"


@pytest.fixture
def client(privacy_app: FastAPI) -> Iterator[TestClient]:
    """Use the same isolated application for the request and its backing stores."""
    with closing(make_authed_client(privacy_app)) as http:
        yield http


def create_export(client: TestClient, key: str) -> str:
    """Request an access job and return its status URL."""
    result = client.post(JOBS, json={"operation": "access", "idempotency_key": key})
    assert result.is_success
    job = result.json()
    assert job["status"] == "pending"
    return f"{JOBS}/{job['job_id']}"


def add_profile() -> None:
    """Record a consent decision to anchor the account before storing its profile."""
    with get_session() as db:
        ORMPrivacyStore(db).record_consent(SUBJECT, "PUR-DEVICE", True)
        db.add(Profile(user_id=SUBJECT, chronotype="morning"))
        db.commit()


def test_export_receipt_survives_reopen_and_changed_source(client: TestClient) -> None:
    """A completed export may replay only while its source still matches the receipt."""
    add_profile()
    url = create_export(client, "profile-export")
    pending = client.get(f"{url}/receipt").json()
    assert pending["status"] == "pending"
    assert pending["receipt_digest"] is None and pending["completed_at"] is None
    run = client.post(f"{url}/run")
    assert run.status_code == 200
    body = run.json()
    assert body["artifacts"]["CMP-ORM"]["profiles"][0]["chronotype"] == "morning"
    receipt = body["receipt"]
    assert receipt["status"] == "completed"
    reset_rights_store()
    completed = client.get(url).json()
    assert completed["status"] == "completed"
    assert client.get(f"{url}/receipt").json() == receipt
    assert client.post(f"{url}/run").json()["receipt"] == receipt

    changed = client.patch(RECTIFY, json={"idempotency_key": "edit", "chronotype": "evening"})
    assert changed.status_code == 200
    stale = client.post(f"{url}/run")
    assert stale.status_code == 409
    assert "original digest" in stale.json()["detail"]
    assert client.get(url).json() == completed
    assert client.get(f"{url}/receipt").json() == receipt
    fresh = client.post(f"{create_export(client, 'updated')}/run").json()
    assert fresh["artifacts"]["CMP-ORM"]["profiles"][0]["chronotype"] == "evening"


def test_leased_export_cannot_be_finalized_by_a_second_runner(client: TestClient) -> None:
    """A second runner must leave the active lease and unfinished job alone."""
    assert client.get(f"{JOBS}/missing/receipt").status_code == 404
    url = create_export(client, "leased")
    job_id = client.get(url).json()["job_id"]
    assert get_rights_store().acquire_lease(SUBJECT, job_id) is not None
    running = client.get(url).json()
    assert running["status"] == "running"
    conflict = client.post(f"{url}/run")
    assert conflict.status_code == 409
    assert "already running" in conflict.json()["detail"]
    assert client.get(url).json() == running
    progress = client.get(f"{url}/receipt").json()
    assert progress["status"] == "running"
    assert progress["receipt_digest"] is None and progress["completed_at"] is None


def test_export_recovers_an_abandoned_component(client: TestClient) -> None:
    """Resume a partially processed export and reject late writes from its former runner."""
    add_profile()
    earlier = datetime.now(UTC) - timedelta(minutes=5)
    with closing(RightsJobStore(get_rights_store().path, clock=lambda: earlier)) as worker:
        job = worker.create_job(SUBJECT, RightsOperation.ACCESS, "interrupted")
        job_id = job["job_id"]
        token = worker.acquire_lease(SUBJECT, job_id, lease_seconds=30)
        assert token is not None
        worker.mark_component_running(SUBJECT, job_id, "CMP-ORM", token)
        reset_rights_store()
        url = f"{JOBS}/{job_id}"
        assert client.get(url).json()["status"] == "running"
        result = client.post(f"{url}/run")
        assert result.status_code == 200
        receipt = result.json()["receipt"]
        assert receipt["status"] == "completed"
        assert result.json()["artifacts"]["CMP-ORM"]["profiles"][0]["chronotype"] == "morning"
        with pytest.raises(RuntimeError, match="rights job lease lost"):
            worker.mark_component_running(SUBJECT, job_id, "CMP-ORM", token)
        with pytest.raises(RuntimeError, match="rights job lease lost"):
            worker.finalize(SUBJECT, job_id, token)
    reset_rights_store()
    assert client.get(f"{url}/receipt").json() == receipt


def test_rectification_recovers_after_writer_releases_database(client: TestClient) -> None:
    """A failed commit leaves the original profile readable and the same request retryable."""
    update = {"idempotency_key": "retry-edit", "chronotype": "evening"}
    assert client.patch(RECTIFY, json={"idempotency_key": "empty"}).status_code == 422
    assert client.patch(RECTIFY, json=update).status_code == 404
    add_profile()
    with get_engine().connect() as writer:
        writer.exec_driver_sql("BEGIN IMMEDIATE")
        with pytest.raises(OperationalError, match="database is locked"):
            client.patch(RECTIFY, json=update)
    with get_session() as db:
        assert db.query(Profile).filter_by(user_id=SUBJECT).one().chronotype == "morning"
    retry = client.patch(RECTIFY, json=update)
    assert retry.status_code == 200
    assert retry.json()["receipt"]["status"] == "completed"
    with get_session() as db:
        assert db.query(Profile).filter_by(user_id=SUBJECT).one().chronotype == "evening"


def test_audit_tail_tracks_subject_decisions(client: TestClient) -> None:
    """Audit reads retain chronological order and limit the newest subject records."""
    with get_session() as db:
        store = ORMPrivacyStore(db)
        store.record_consent(SUBJECT, "PUR-DEVICE", True)
        store.record_consent(SUBJECT, "PUR-BIOMETRIC", False)
        store.record_consent("other", "PUR-DEVICE", False)
    records = client.get(f"{ROOT}/audit").json()
    assert [row["resource_id"] for row in records] == ["PUR-DEVICE", "PUR-BIOMETRIC"]
    assert client.get(f"{ROOT}/audit?limit=1").json() == records[-1:]


def test_global_restriction_can_be_lifted_without_regranting(client: TestClient) -> None:
    """Repeated withdrawal is inert and a blanket restriction preserves existing grants."""
    purpose = "PUR-DEVICE"
    check = {"purpose": purpose, "action": "collect"}
    assert client.post(f"{ROOT}/consent", json={"purpose": purpose, "granted": True}).is_success
    for active in (True, False):
        restriction = client.post(
            f"{ROOT}/restrictions", json={"purpose": "*", "kind": "restriction", "active": active}
        )
        assert restriction.json()["active"] is active
        decision = client.post(f"{ROOT}/processing/check", json=check).json()
        assert decision["allowed"] is not active
    withdraw = f"{ROOT}/consent/withdraw/{purpose}"
    assert client.post(withdraw).json() == {"withdrawn": True}
    assert client.post(withdraw).json() == {"withdrawn": False}
    assert client.post(f"{ROOT}/processing/check", json=check).json()["reason"] == "withdrawn"
