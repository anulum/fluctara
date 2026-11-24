# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy route integration tests
"""HTTP proof for owner-scoped, restart-safe cross-store privacy workflows."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.devices as devices_mod
from fluctara.api.v1.multiprotocolentrainmentcompat import forget_session_biofeedback
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import engine as engine_mod
from fluctara.db.models import Profile
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.platform.orm_store import ORMUserStore
from fluctara.privacy.adapters import BiometricForgetterRightsAdapter
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def privacy_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    provider.reset_user_store()
    reset_rights_store()
    engine_mod.init_db(f"sqlite:///{app_db}")
    try:
        yield create_app()
    finally:
        reset_rights_store()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()


def _seed_user(email: str = "subject@x.com") -> str:
    db = engine_mod.get_session()
    try:
        return ORMUserStore(db).create_user(email, "Subject", "pw123456").id
    finally:
        db.close()


def _seed_user_with_profile(**profile_kwargs: Any) -> str:
    db = engine_mod.get_session()
    try:
        user = ORMUserStore(db).create_user("subject@x.com", "Subject", "pw123456")
        db.add(Profile(user_id=user.id, **profile_kwargs))
        db.commit()
        return user.id
    finally:
        db.close()


def _client(app: Any, subject: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return client


def test_export_returns_subject_profile_and_value_free_receipt(privacy_app: Any) -> None:
    user_id = _seed_user_with_profile(
        birth_date="1988-03-14",
        birth_lat=47.3,
        birth_lon=9.5,
        has_pacemaker=True,
    )
    body = (
        _client(privacy_app, user_id)
        .get("/api/v1/privacy/export?idempotency_key=profile-export")
        .json()
    )
    profiles = body["artifacts"]["CMP-ORM"]["profiles"]
    assert profiles == [
        {
            **profiles[0],
            "birth_date": "1988-03-14",
            "birth_lat": 47.3,
            "birth_lon": 9.5,
            "has_pacemaker": True,
        }
    ]
    assert body["receipt"]["status"] == "completed"
    assert user_id not in str(body["receipt"])
    assert len(body["receipt"]["components"]) == 11


def test_export_is_scoped_to_jwt_subject_and_requires_authentication(privacy_app: Any) -> None:
    _seed_user_with_profile(birth_date="1988-03-14")
    body = _client(privacy_app, "stranger").get("/api/v1/privacy/export").json()
    assert "profiles" not in body["artifacts"]["CMP-ORM"]
    assert TestClient(privacy_app).get("/api/v1/privacy/export").status_code == 401


def test_consent_uses_live_registry_and_withdrawal_stops_processing(
    privacy_app: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = _seed_user()
    client = _client(privacy_app, user_id)
    disconnected: list[str] = []
    monkeypatch.setattr(
        devices_mod,
        "disconnect_physical_devices",
        lambda owner: disconnected.append(owner),
    )
    granted = client.post(
        "/api/v1/privacy/consent",
        json={
            "purpose": "PUR-DEVICE",
            "granted": True,
            "policy_region": "ch",
            "duration_days": 30,
        },
    )
    assert granted.status_code == 200
    assert granted.json()["notice_version"] == PURPOSE_REGISTRY_VERSION
    assert granted.json()["policy_region"] == "ch"
    assert granted.json()["decision_source"] == "user.explicit_choice"
    assert granted.json()["state"] == "granted"
    assert granted.json()["expires_at"] is not None
    allowed = client.post(
        "/api/v1/privacy/processing/check",
        json={"purpose": "PUR-DEVICE", "action": "collect"},
    ).json()
    assert allowed["allowed"] is True

    withdrawn = client.post("/api/v1/privacy/consent/withdraw/PUR-DEVICE")
    assert withdrawn.json() == {"withdrawn": True}
    assert disconnected == [user_id]
    denied = client.post(
        "/api/v1/privacy/processing/check",
        json={"purpose": "PUR-DEVICE", "action": "collect"},
    ).json()
    assert (denied["allowed"], denied["reason"]) == (False, "withdrawn")


def test_gpc_records_only_analytics_and_telemetry_denials(privacy_app: Any) -> None:
    client = _client(privacy_app, _seed_user())
    response = client.post(
        "/api/v1/privacy/consent",
        json={
            "purpose": "PUR-TELEMETRY",
            "granted": False,
            "policy_region": "unknown",
            "source": "browser.gpc",
        },
    )
    assert response.status_code == 200
    assert response.json()["decision_code"] == "deny.gpc"
    assert response.json()["decision_source"] == "browser.gpc"
    assert response.json()["state"] == "withdrawn"

    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-DEVICE", "granted": False, "source": "browser.gpc"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-ANALYTICS", "granted": True, "source": "browser.gpc"},
        ).status_code
        == 422
    )


def test_unapproved_or_non_optional_purpose_cannot_be_granted(privacy_app: Any) -> None:
    client = _client(privacy_app, _seed_user())
    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-ANALYTICS", "granted": True},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-ACCOUNT", "granted": True},
        ).status_code
        == 422
    )


def test_unknown_and_stale_consent_are_rejected(privacy_app: Any) -> None:
    client = _client(privacy_app, _seed_user())
    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "marketing", "granted": True},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={
                "purpose": "PUR-DEVICE",
                "granted": True,
                "notice_version": "stale",
            },
        ).status_code
        == 409
    )


def test_rights_jobs_are_idempotent_and_foreign_ids_are_indistinguishable(
    privacy_app: Any,
) -> None:
    owner = _client(privacy_app, _seed_user("owner@x.com"))
    attacker = _client(privacy_app, _seed_user("attacker@x.com"))
    payload = {"operation": "access", "idempotency_key": "request-42"}
    first = owner.post("/api/v1/privacy/rights/jobs", json=payload).json()
    replay = owner.post("/api/v1/privacy/rights/jobs", json=payload).json()
    assert replay["job_id"] == first["job_id"]
    assert attacker.get(f"/api/v1/privacy/rights/jobs/{first['job_id']}").status_code == 404
    assert attacker.post(f"/api/v1/privacy/rights/jobs/{first['job_id']}/run").status_code == 404
    assert (
        owner.post(
            "/api/v1/privacy/rights/jobs",
            json={"operation": "rectification", "idempotency_key": "unsafe-generic"},
        ).status_code
        == 422
    )


def test_delete_is_restart_safe_and_records_backup_tombstone(privacy_app: Any) -> None:
    user_id = _seed_user()
    client = _client(privacy_app, user_id)
    client.post(
        "/api/v1/privacy/consent",
        json={"purpose": "PUR-DEVICE", "granted": True},
    )
    first = client.delete("/api/v1/privacy/data?idempotency_key=erase-42")
    assert first.status_code == 200
    body = first.json()
    assert body["receipt"]["status"] == "completed"
    backup = next(
        row for row in body["receipt"]["components"] if row["component_id"] == "CMP-BACKUP"
    )
    assert backup["component_status"] == "delayed"
    assert backup["action_code"] == "backup.tombstone_recorded"
    assert get_rights_store().latest_grants(user_id) == []
    # Erasure ends the session on every route except the replay of this erasure.
    assert client.get("/api/v1/privacy/consent").status_code == 401

    replay = client.delete("/api/v1/privacy/data?idempotency_key=erase-42")
    assert replay.status_code == 200
    assert replay.json()["job"]["job_id"] == body["job"]["job_id"]
    assert replay.json()["receipt"]["receipt_digest"] == body["receipt"]["receipt_digest"]


def test_erasure_forgets_biometric_readings_held_in_process_memory(privacy_app: Any) -> None:
    """Erasure runs every biometric forgetter: a reading kept in memory leaves with the account."""
    user_id = _seed_user()
    client = _client(privacy_app, user_id)
    granted = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert granted.status_code == 200
    reading = client.post("/api/v2/phase14/biofeedback", json={"source": "hrv", "value": 7.0})
    assert reading.status_code == 200

    erased = client.delete("/api/v1/privacy/data?idempotency_key=erase-biometric")

    assert erased.status_code == 200
    biometric = next(
        row
        for row in erased.json()["receipt"]["components"]
        if row["component_id"] == "CMP-BIOMETRIC"
    )
    assert biometric["component_status"] == "completed"
    assert biometric["action_code"] == "biometric.forgotten"
    assert biometric["record_count"] >= 1
    # Nothing is left to forget: the in-memory reading went with the erasure.
    db = engine_mod.get_session()
    try:
        assert forget_session_biofeedback(user_id, db) == 0
    finally:
        db.close()


def test_the_biometric_component_applies_only_to_erasure(privacy_app: Any) -> None:
    """An export lists the biometric component as not applicable; the adapter agrees."""
    user_id = _seed_user()
    client = _client(privacy_app, user_id)
    exported = client.get("/api/v1/privacy/export")
    assert exported.status_code == 200
    biometric = next(
        row
        for row in exported.json()["receipt"]["components"]
        if row["component_id"] == "CMP-BIOMETRIC"
    )
    assert biometric["component_status"] == "not_applicable"
    db = engine_mod.get_session()
    try:
        direct = BiometricForgetterRightsAdapter(db).process(
            RightsOperation.ACCESS, user_id, "job-direct"
        )
    finally:
        db.close()
    assert (direct.status, direct.action_code) == (
        ComponentStatus.NOT_APPLICABLE,
        "biometric.no_action",
    )


def test_delete_requires_an_explicit_idempotency_key(privacy_app: Any) -> None:
    client = _client(privacy_app, _seed_user())
    assert client.delete("/api/v1/privacy/data").status_code == 422


@pytest.mark.parametrize(
    "operation",
    [
        "withdrawal",
        "restriction",
        "objection",
        "rectification",
        "retention",
        "restore_reconciliation",
    ],
)
def test_generic_job_endpoint_rejects_dedicated_or_operator_operations(
    privacy_app: Any,
    operation: str,
) -> None:
    client = _client(privacy_app, _seed_user())
    response = client.post(
        "/api/v1/privacy/rights/jobs",
        json={"operation": operation, "idempotency_key": f"reject-{operation}"},
    )
    assert response.status_code == 422


def test_restriction_kind_is_controlled(privacy_app: Any) -> None:
    client = _client(privacy_app, _seed_user())
    response = client.post(
        "/api/v1/privacy/restrictions",
        json={"purpose": "PUR-DEVICE", "kind": "free-text-reason"},
    )
    assert response.status_code == 422


def test_rectification_updates_only_the_authenticated_subject_profile(privacy_app: Any) -> None:
    owner_id = _seed_user_with_profile(birth_lat=47.3, has_pacemaker=False)
    owner = _client(privacy_app, owner_id)
    response = owner.patch(
        "/api/v1/privacy/rectification/profile",
        json={
            "idempotency_key": "rectify-1",
            "birth_lat": 48.2,
            "has_pacemaker": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["rectified_fields"] == ["birth_lat", "has_pacemaker"]
    assert body["receipt"]["status"] == "completed"
    orm_receipt = next(
        row for row in body["receipt"]["components"] if row["component_id"] == "CMP-ORM"
    )
    assert len(orm_receipt["prior_artifact_digest"]) == 64
    assert len(orm_receipt["artifact_digest"]) == 64
    assert orm_receipt["prior_artifact_digest"] != orm_receipt["artifact_digest"]
    exported = owner.get("/api/v1/privacy/export?idempotency_key=after-rectification").json()
    profile = exported["artifacts"]["CMP-ORM"]["profiles"][0]
    assert profile["birth_lat"] == 48.2
    assert profile["has_pacemaker"] is True
    conflict = owner.patch(
        "/api/v1/privacy/rectification/profile",
        json={"idempotency_key": "rectify-1", "birth_lat": 49.0},
    )
    assert conflict.status_code == 409


def test_rectification_can_clear_nullable_fields_but_not_safety_flags(privacy_app: Any) -> None:
    owner = _client(
        privacy_app,
        _seed_user_with_profile(chronotype="morning", has_epilepsy=False),
    )
    cleared = owner.patch(
        "/api/v1/privacy/rectification/profile",
        json={"idempotency_key": "clear-1", "chronotype": None},
    )
    assert cleared.status_code == 200
    rejected = owner.patch(
        "/api/v1/privacy/rectification/profile",
        json={"idempotency_key": "clear-2", "has_epilepsy": None},
    )
    assert rejected.status_code == 422


def test_registry_and_privacy_copy_share_live_versions(privacy_app: Any) -> None:
    client = _client(privacy_app, "registry-reader")
    registry = client.get("/api/v1/privacy/registry")
    copy = client.get("/api/v1/privacy/privacy-copy")
    assert registry.status_code == 200
    assert copy.status_code == 200
    assert (
        copy.json()["effective_versions"]["purposes"] == registry.json()["purpose_registry_version"]
    )


def test_anonymize_still_pseudonymizes_pii(privacy_app: Any) -> None:
    client = _client(privacy_app, "any-subject")
    record = {"email": "subject@x.com", "display_name": "Ada", "note": "keep me"}
    body = client.post("/api/v1/privacy/anonymize", json={"record": record}).json()
    assert body["email"] != record["email"]
    assert body["display_name"] != record["display_name"]
    assert body["note"] == "keep me"
