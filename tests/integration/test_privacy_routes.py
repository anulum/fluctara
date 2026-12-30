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
from contextlib import ExitStack
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from starlette.websockets import WebSocketDisconnect

import fluctara.advancedai.suite as shared_advancedai
import fluctara.api.v1.advancedai as advancedai_mod
import fluctara.api.v1.braincoach as braincoach_mod
import fluctara.api.v1.devices as devices_mod
import fluctara.api.v1.educational as education_mod
import fluctara.api.v1.entrainment as entrainment_mod
import fluctara.api.v1.genus as genus_mod
import fluctara.api.v1.immersive as immersive_mod
import fluctara.api.v1.intelligence as intelligence_mod
import fluctara.api.v1.notifications as notifications_mod
from fluctara.api.v1.claims import existing_claim_lifecycle_store, reset_claim_lifecycle_store
from fluctara.api.v1.clinical import existing_outcome_tracker, reset_outcome_tracker
from fluctara.api.v1.delivery import existing_delivery_store, reset_delivery_store
from fluctara.api.v1.evidence_graph import (
    existing_evidence_graph_store,
    reset_evidence_graph_store,
)
from fluctara.api.v1.multiprotocolentrainmentcompat import forget_session_biofeedback
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore, Profile
from fluctara.entrainment.runner import _HAS_RUST as _HAS_PROTOCOL_RUNNER
from fluctara.intelligence.arsis import existing_arsis_service, reset_arsis_service
from fluctara.notifications.orm_store import ORMNotificationStore
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.platform.orm_store import ORMUserStore
from fluctara.privacy.adapters import BiometricForgetterRightsAdapter
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, PURPOSES, notice_version_for
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from fluctara.sacredgeometry import accounts as visualizers
from fluctara.sacredgeometry.visualizer import SacredGeometryState
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws import breath_pacer as ws_breath_pacer
from fluctara.ws import notifications as ws_notifications
from tests.evidence_rights_support import seed_evidence

pytestmark = pytest.mark.usefixtures("pro_members")

EVIDENCE_STORE_FILES = ("delivery.db", "evidence-graph.db", "claim-lifecycle.db")


def _reset_evidence_stores() -> None:
    reset_delivery_store()
    reset_evidence_graph_store()
    reset_claim_lifecycle_store()


def prepare_privacy_schema(path: Path) -> None:
    """Create all tables in one transaction before opening the isolated SQLite app."""
    engine = create_engine(sqlite_url_for_path(path))
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
            connection.commit()
            # SQLite legacy mode commits each CREATE separately without an explicit BEGIN.
            connection.exec_driver_sql("BEGIN")
            Base.metadata.create_all(connection)
            connection.commit()
    finally:
        engine.dispose()


@pytest.fixture
def privacy_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Start the privacy API with a fresh database and isolated account stores."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    for name in (
        "FLUCTARA_DELIVERY_DB_PATH",
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    provider.reset_user_store()
    reset_rights_store()
    reset_outcome_tracker()
    reset_arsis_service()
    _reset_evidence_stores()
    with ExitStack() as cleanup:
        cleanup.callback(provider.reset_user_store)
        cleanup.callback(setattr, engine_mod, "_SessionLocal", saved_factory)
        cleanup.callback(setattr, engine_mod, "_engine", saved_engine)
        cleanup.callback(provider.service_auth_cleanup())
        prepare_privacy_schema(app_db)
        engine_mod.init_db(sqlite_url_for_path(app_db))
        cleanup.callback(engine_mod.get_engine().dispose)
        cleanup.callback(reset_rights_store)
        cleanup.callback(_reset_evidence_stores)
        cleanup.callback(reset_arsis_service)
        cleanup.callback(reset_outcome_tracker)
        yield create_app()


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
    assert len(body["receipt"]["components"]) == 13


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
    assert granted.json()["notice_version"] == notice_version_for("PUR-DEVICE")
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


def test_a_revised_notice_requires_a_new_decision_for_that_purpose_only(
    privacy_app: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Revising one purpose's notice leaves the other purpose's consent in force."""
    client = _client(privacy_app, _seed_user())
    for purpose in ("PUR-DEVICE", "PUR-PERSONALISE"):
        granted = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
        assert granted.status_code == 200
        assert granted.json()["notice_version"] == notice_version_for(purpose)
    earlier = notice_version_for("PUR-DEVICE")
    monkeypatch.setitem(
        PURPOSES, "PUR-DEVICE", replace(PURPOSES["PUR-DEVICE"], notice_version="2026-12-15.1")
    )

    def check(purpose: str, **extra: str) -> tuple[bool, str]:
        body = client.post(
            "/api/v1/privacy/processing/check",
            json={"purpose": purpose, "action": "collect", **extra},
        ).json()
        return body["allowed"], body["reason"]

    assert check("PUR-PERSONALISE") == (True, "allow")
    assert check("PUR-DEVICE") == (False, "missing_grant")
    assert check("PUR-DEVICE", notice_version=earlier) == (False, "missing_or_stale_notice")
    listed = {row["purpose_id"]: row for row in client.get("/api/v1/privacy/consent").json()}
    assert listed["PUR-DEVICE"]["state"] == "missing"
    assert listed["PUR-DEVICE"]["notice_version"] == earlier
    assert listed["PUR-DEVICE"]["current_notice_version"] == "2026-12-15.1"
    assert listed["PUR-PERSONALISE"]["state"] == "granted"
    projection = client.get("/api/v1/privacy/registry").json()
    published = {row["id"]: row["notice_version"] for row in projection["purposes"]}
    assert published["PUR-DEVICE"] == "2026-12-15.1"

    stale = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": "PUR-DEVICE", "granted": True, "notice_version": earlier},
    )
    assert stale.status_code == 409
    renewed = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": "PUR-DEVICE", "granted": True, "notice_version": "2026-12-15.1"},
    )
    assert renewed.status_code == 200
    assert renewed.json()["state"] == "granted"
    assert check("PUR-DEVICE") == (True, "allow")

    assert client.post("/api/v1/privacy/consent/withdraw/PUR-DEVICE").json() == {"withdrawn": True}
    assert check("PUR-DEVICE") == (False, "withdrawn")
    withdrawn = {row["purpose_id"]: row for row in client.get("/api/v1/privacy/consent").json()}
    assert withdrawn["PUR-DEVICE"]["notice_version"] == "2026-12-15.1"
    assert check("PUR-PERSONALISE") == (True, "allow")


def test_a_refused_route_names_the_notice_version_to_decide_on(
    privacy_app: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal carries the purpose's own notice version, not only the registry's."""
    from fluctara.api.v1.privacy import require_processing_allowed
    from fluctara.privacy.registry import ProcessingAction

    user_id = _seed_user()
    monkeypatch.setitem(
        PURPOSES,
        "PUR-PERSONALISE",
        replace(PURPOSES["PUR-PERSONALISE"], notice_version="2026-12-15.1"),
    )
    with pytest.raises(HTTPException) as refusal:
        require_processing_allowed(
            user_id, "PUR-PERSONALISE", ProcessingAction.COLLECT, get_rights_store()
        )
    assert refusal.value.status_code == 403
    detail: object = refusal.value.detail
    assert detail == {
        "code": "privacy_choice_required",
        "purpose": "PUR-PERSONALISE",
        "reason": "missing_grant",
        "registry_version": PURPOSE_REGISTRY_VERSION,
        "notice_version": "2026-12-15.1",
    }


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


def test_erasure_clears_compat_memory_and_preserves_other_accounts(privacy_app: Any) -> None:
    """Account erasure clears loaded compat stores for the caller while keeping other accounts."""
    from fluctara.api.v1 import communitycompat, contentcompat, mobilecompat
    from fluctara.privacy.adapters import CompatMemoryRightsAdapter

    alice_id = _seed_user("alice-compat@example.com")
    bob_id = _seed_user("bob-compat@example.com")
    alice = _client(privacy_app, alice_id)
    bob = _client(privacy_app, bob_id)

    try:
        orig_item = bob.get("/api/v3/content/item/sleep_deep_01").json()
        orig_count = int(orig_item["rating_count"])
        orig_rating = float(orig_item["rating"])

        # Seed public contentcompat routes for both Alice and Bob
        assert alice.post(f"/api/v3/content/favorites/{alice_id}/sleep_deep_01").status_code == 200
        assert bob.post(f"/api/v3/content/favorites/{bob_id}/sleep_deep_01").status_code == 200
        assert (
            alice.post(
                "/api/v3/content/play",
                json={
                    "content_id": "sleep_deep_01",
                    "completed": True,
                    "duration_listened": 10,
                    "rating": 1,
                },
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/content/play",
                json={
                    "content_id": "sleep_deep_01",
                    "completed": True,
                    "duration_listened": 15,
                    "rating": 5,
                },
            ).status_code
            == 200
        )
        assert int(bob.get("/api/v3/content/item/sleep_deep_01").json()["rating_count"]) == (
            orig_count + 2
        )

        # Seed public communitycompat profile + shared protocol for both Alice and Bob
        assert (
            alice.post(
                "/api/v3/community/profile", json={"display_name": "AliceCompat"}
            ).status_code
            == 200
        )
        assert (
            bob.post("/api/v3/community/profile", json={"display_name": "BobCompat"}).status_code
            == 200
        )
        alice_pid = alice.post(
            "/api/v3/community/marketplace/share",
            json={
                "name": "Alice Erase Proto",
                "description": "Alice focus protocol for erasure test",
                "goal": "focus",
                "parameters": {},
                "visibility": "public",
            },
        ).json()["protocol"]["protocol_id"]
        bob_pid = bob.post(
            "/api/v3/community/marketplace/share",
            json={
                "name": "Bob Keep Proto",
                "description": "Bob focus protocol for erasure test",
                "goal": "focus",
                "parameters": {},
                "visibility": "public",
            },
        ).json()["protocol"]["protocol_id"]

        # Seed mobilecompat push token for both accounts
        assert (
            alice.post(
                "/api/v3/mobile/device/dev-a/push-token",
                json={"push_token": "tok-a"},
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/mobile/device/dev-b/push-token",
                json={"push_token": "tok-b"},
            ).status_code
            == 200
        )

        # Erase Alice via the real HTTP privacy erasure route
        erased = alice.delete("/api/v1/privacy/data?idempotency_key=erase-compat-mem")
        assert erased.status_code == 200
        compat_row = next(
            row
            for row in erased.json()["receipt"]["components"]
            if row["component_id"] == "CMP-COMPAT-MEMORY"
        )
        assert compat_row["component_status"] == "completed"
        assert compat_row["action_code"] == "compat_memory.erased"
        # Exact count: contentcompat (fav + history + played_id + rating = 4)
        # + communitycompat (profile + protocol = 2) + mobilecompat (push token = 1) = 7.
        assert compat_row["record_count"] == 7

        # Alice's session is revoked, her public community records are gone,
        # sleep_deep_01's rating drops Alice's vote, and replay erasure is 0.
        assert alice.get(f"/api/v3/content/favorites/{alice_id}").status_code == 401
        assert bob.get(f"/api/v3/community/profile/{alice_id}").status_code == 404
        assert bob.get(f"/api/v3/community/marketplace/protocol/{alice_pid}").status_code == 404
        after_item = bob.get("/api/v3/content/item/sleep_deep_01").json()
        assert int(after_item["rating_count"]) == orig_count + 1
        expected_rating = round((orig_rating * orig_count + 5) / (orig_count + 1), 2)
        assert float(after_item["rating"]) == pytest.approx(expected_rating, abs=0.01)
        assert contentcompat.erase_user_data(alice_id) == 0
        assert communitycompat.erase_user_data(alice_id) == 0
        assert mobilecompat.erase_user_data(alice_id) == 0

        # Bob's data remains intact via public routes
        bob_favs = bob.get(f"/api/v3/content/favorites/{bob_id}")
        assert bob_favs.status_code == 200
        assert "sleep_deep_01" in [item["content_id"] for item in bob_favs.json()["favorites"]]
        assert bob.get(f"/api/v3/community/profile/{bob_id}").status_code == 200
        assert bob.get(f"/api/v3/community/marketplace/protocol/{bob_pid}").status_code == 200

        # Non-erasure rights operations report CMP-COMPAT-MEMORY as not_applicable
        exported = bob.get("/api/v1/privacy/export")
        assert exported.status_code == 200
        compat_export = next(
            row
            for row in exported.json()["receipt"]["components"]
            if row["component_id"] == "CMP-COMPAT-MEMORY"
        )
        assert compat_export["component_status"] == "not_applicable"
        direct = CompatMemoryRightsAdapter().process(
            RightsOperation.ACCESS, bob_id, "job-compat-acc"
        )
        assert (direct.status, direct.action_code) == (
            ComponentStatus.NOT_APPLICABLE,
            "compat_memory.no_action",
        )
    finally:
        for mod in (contentcompat, communitycompat, mobilecompat):
            mod.erase_user_data(alice_id)
            mod.erase_user_data(bob_id)


def test_export_and_erasure_reach_the_outcome_and_arsis_side_stores(privacy_app: Any) -> None:
    """Access exports the outcome rows and ARSIS profile; erasure removes them, others stay."""
    alice_id = _seed_user("alice-side@example.com")
    bob_id = _seed_user("bob-side@example.com")
    alice, bob = _client(privacy_app, alice_id), _client(privacy_app, bob_id)
    for client in (alice, bob):
        record = {"protocol_id": "calm", "duration_s": 600}
        assert client.post("/api/v1/clinical/record", json=record).status_code == 200
        goals = {"preferred_goals": ["focus"]}
        assert client.post("/api/v1/arsis/preferences", json=goals).status_code == 200

    exported = alice.get("/api/v1/privacy/export?idempotency_key=side-export")
    assert exported.status_code == 200
    rows = exported.json()["artifacts"]["CMP-AUXILIARY"]
    outcomes = [
        row["clinical_session_outcome"] for row in rows if "clinical_session_outcome" in row
    ]
    assert [outcome["protocol_id"] for outcome in outcomes] == ["calm"]
    assert [row["arsis_profile"]["user_id"] for row in rows if "arsis_profile" in row] == [alice_id]
    assert bob_id not in str(rows)

    erased = alice.delete("/api/v1/privacy/data?idempotency_key=side-erase")
    assert erased.status_code == 200
    auxiliary = next(
        row
        for row in erased.json()["receipt"]["components"]
        if row["component_id"] == "CMP-AUXILIARY"
    )
    assert (auxiliary["component_status"], auxiliary["action_code"], auxiliary["record_count"]) == (
        "completed",
        "auxiliary.erased",
        2,
    )

    tracker, arsis = existing_outcome_tracker(), existing_arsis_service()
    assert tracker is not None and arsis is not None
    assert tracker.export_subject(alice_id) == []
    assert arsis.export_user(alice_id) is None
    kept = bob.get("/api/v1/clinical/outcomes").json()["outcomes"]
    assert [outcome["protocol_id"] for outcome in kept] == ["calm"]
    assert bob.get("/api/v1/arsis/preferences").json()["preferred_goals"] == ["focus"]


def test_export_and_erasure_create_no_side_store_that_was_never_used(
    privacy_app: Any, tmp_path: Path
) -> None:
    """With neither side store in use, a full export and erasure leave no new database behind."""
    client = _client(privacy_app, _seed_user())
    assert client.get("/api/v1/privacy/export?idempotency_key=none-export").status_code == 200
    erased = client.delete("/api/v1/privacy/data?idempotency_key=none-erase")
    assert erased.status_code == 200
    auxiliary = next(
        row
        for row in erased.json()["receipt"]["components"]
        if row["component_id"] == "CMP-AUXILIARY"
    )
    assert (auxiliary["component_status"], auxiliary["record_count"]) == ("completed", 0)
    integrity = next(
        row
        for row in erased.json()["receipt"]["components"]
        if row["component_id"] == "CMP-INTEGRITY"
    )
    assert (integrity["component_status"], integrity["action_code"]) == (
        "completed",
        "integrity.no_subject_rows",
    )
    for name in ("outcomes.db", "arsis_profiles.db", *EVIDENCE_STORE_FILES):
        assert not (tmp_path / name).exists(), name
    assert existing_outcome_tracker() is None
    assert existing_arsis_service() is None
    assert existing_delivery_store() is None
    assert existing_evidence_graph_store() is None
    assert existing_claim_lifecycle_store() is None


def test_export_and_erasure_reach_the_evidence_stores(privacy_app: Any) -> None:
    """Export lists the subject's receipt, graph and claim; erasure keeps them under a basis."""
    alice_id = _seed_user("alice-evidence@example.com")
    bob_id = _seed_user("bob-evidence@example.com")
    alice, bob = _client(privacy_app, alice_id), _client(privacy_app, bob_id)
    mine = seed_evidence(alice, "alice")
    theirs = seed_evidence(bob, "bob")

    exported = alice.get("/api/v1/privacy/export?idempotency_key=evidence-export")
    assert exported.status_code == 200
    records = exported.json()["artifacts"]["CMP-INTEGRITY"]
    assert [row["receipt_id"] for row in records["delivery_receipts"]] == [mine["receipt_id"]]
    assert [row["graph_id"] for row in records["evidence_graphs"]] == [mine["graph_id"]]
    assert [history[-1]["claim_id"] for history in records["claim_lifecycles"]] == [
        mine["claim_id"]
    ]
    assert bob_id not in str(records)
    assert not set(theirs.values()) & set(str(records).split("'"))

    erased = alice.delete("/api/v1/privacy/data?idempotency_key=evidence-erase")
    assert erased.status_code == 200
    integrity = next(
        row
        for row in erased.json()["receipt"]["components"]
        if row["component_id"] == "CMP-INTEGRITY"
    )
    assert (
        integrity["component_status"],
        integrity["action_code"],
        integrity["record_count"],
        integrity["next_review_at"],
    ) == ("retained", "integrity.retained_under_ret-integrity", 3, "owner_decision_required")
    delivery = existing_delivery_store()
    graphs = existing_evidence_graph_store()
    claims = existing_claim_lifecycle_store()
    assert delivery is not None and graphs is not None and claims is not None
    assert delivery.get_receipt(alice_id, mine["receipt_id"]) is not None
    assert graphs.export_graph(alice_id, mine["graph_id"]) is not None
    assert claims.get_claim(alice_id, mine["claim_id"]) is not None
    assert bob.get(f"/api/v1/delivery/receipts/{theirs['receipt_id']}").status_code == 200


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


def test_iaf_rectification_preserves_safety_on_withdrawal(privacy_app: Any) -> None:
    """A profile correction cannot reintroduce an alpha anchor without consent."""
    owner = _client(privacy_app, _seed_user_with_profile(has_pacemaker=True))
    endpoint = "/api/v1/privacy/rectification/profile"
    correction = {"idempotency_key": "alpha-correction", "iaf_hz": 10.25}
    assert owner.patch(endpoint, json=correction).status_code == 403
    choice = "/api/v1/privacy/consent"
    assert owner.post(choice, json={"purpose": "PUR-BIOMETRIC", "granted": True}).status_code == 200
    assert owner.patch(endpoint, json=correction).status_code == 200
    assert owner.post(choice + "/withdraw/PUR-BIOMETRIC").json()["withdrawn"]
    export = owner.get("/api/v1/privacy/export?idempotency_key=withdrawn-alpha").json()
    profile = export["artifacts"]["CMP-ORM"]["profiles"][0]
    assert profile.get("iaf_hz") is None
    assert profile["has_pacemaker"] is True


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


def test_anonymize_pseudonymises_device_and_voice_identifiers(privacy_app: Any) -> None:
    client = _client(privacy_app, "any-subject")
    record = {
        "device_id": "phone-7",
        "mac_address": "00:11:22:33:44:55",
        "audio_samples": [0.1, -0.2],
        "heart_rate": 64.0,
    }
    body = client.post("/api/v1/privacy/anonymize", json={"record": record}).json()
    for name in ("device_id", "mac_address", "audio_samples"):
        assert body[name] != record[name]
        assert len(body[name]) == 12
    assert body["heart_rate"] == 64.0


def test_account_erasure_clears_both_in_memory_notification_centres_and_keeps_others(
    privacy_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Account erasure distinguishes durable notifications from explicit local deliveries.

    Each transport writes two messages to the database per account. Separately exercise
    the centre's own inbox to verify withdrawal and account erasure for local users.
    """
    monkeypatch.setattr(notifications_mod, "_inmem", None)
    monkeypatch.setattr(ws_notifications, "_engine", None)
    monkeypatch.setattr(ws_notifications, "_subscribers", {})
    plain = {"alert_title": "Plain", "alert_body": "Calm"}
    reading = {"alert_title": "Check-in", "vitals": [{"Pulse": 61}]}
    owner = _seed_user("owner@x.com")
    other = _seed_user("other@x.com")
    clients = {user: _client(privacy_app, user) for user in (owner, other)}
    for user, client in clients.items():
        granted = client.post(
            "/api/v1/privacy/consent",
            json={
                "purpose": "PUR-BIOMETRIC",
                "granted": True,
                "notice_version": notice_version_for("PUR-BIOMETRIC"),
            },
        )
        assert granted.status_code == 200, granted.text
        for context in (plain, reading):
            sent = client.post(
                "/api/v1/notifications/send",
                json={"template_id": "system_alert", "context": context},
            )
            assert sent.status_code == 200, sent.text
        token = create_token(user, _AUTH_SECRET)
        with client.websocket_connect(f"/ws/notifications?token={token}") as ws:
            ws.send_json({"action": "subscribe", "user_id": user})
            assert ws.receive_json()["type"] == "subscribed"
            for context in (plain, reading):
                ws.send_json({"action": "send", "template_id": "system_alert", "context": context})
                assert ws.receive_json()["type"] == "notification"
                assert ws.receive_json()["type"] == "sent"

    engine = ws_notifications._engine
    rest = notifications_mod._inmem
    assert engine is not None and rest is not None
    for centre in (engine, rest):
        for user in (owner, other):
            assert centre.list_notifications(user) == []
            centre.send(user, "system_alert", plain)
            centre.send(user, "system_alert", reading)
    erased = clients[owner].delete("/api/v1/privacy/data?idempotency_key=erase-socket-memory")
    assert erased.status_code == 200, erased.text
    receipt = erased.json()["receipt"]
    assert receipt["status"] == "completed"
    compat = next(
        row for row in receipt["components"] if row["component_id"] == "CMP-COMPAT-MEMORY"
    )
    assert compat["component_status"] == "completed"
    # Only the two local, ordinary deliveries reach the memory eraser.
    assert compat["record_count"] == 2

    with engine_mod.get_session() as db:
        store = ORMNotificationStore(db)
        assert store.list_for_user(owner) == []
        durable = [item["metadata"] for item in store.list_for_user(other)]
        assert len(durable) == 4
        assert durable.count(plain) == 2
        assert durable.count(reading) == 2

    for centre in (engine, rest):
        assert centre.list_notifications(owner) == []
        kept = [item["metadata"] for item in centre.list_notifications(other)]
        assert len(kept) == 2
        assert plain in kept
        assert reading in kept


def _seed_noncompat_route_memory(client: TestClient, user_id: str) -> dict[str, str]:
    seeded: tuple[tuple[str, dict[str, object]], ...] = (
        ("/api/v1/advancedai/biorhythm/set-birthdate", {"birth_date": "1990-01-02"}),
        (
            "/api/v1/advancedai/learn/session",
            {"goal": "focus", "protocol": "calm", "effectiveness": 0.7, "duration": 20},
        ),
        ("/api/v1/education/lessons/intro/complete?quiz_score=0.9", {}),
        ("/api/v1/privacy/consent", {"purpose": "PUR-COGNITIVE", "granted": True}),
        ("/api/v1/genus/score/face-name", {"correct": 6, "total": 8}),
        ("/api/v1/intelligence/optimize", {"goal": "maximize_coherence"}),
        ("/api/v1/vibrana/configure", {"mode": "focus"}),
        ("/api/v1/vibrana/session/start", {}),
    )
    for endpoint, payload in seeded:
        response = client.post(endpoint, json=payload)
        assert response.status_code == 200, response.text
    coach = client.post("/api/v1/coach/start", json={})
    assert coach.status_code == 200, coach.text
    immersive = client.post("/api/v1/immersive/sessions/start", json={})
    assert immersive.status_code == 200, immersive.text
    runner = client.post("/api/v1/entrainment/start", json={"session_id": "erasure-test"})
    assert runner.status_code == (200 if _HAS_PROTOCOL_RUNNER else 503), runner.text

    token = create_token(user_id, _AUTH_SECRET)
    with client.websocket_connect(f"/ws/breath-pacer/seed?token={token}") as breath:
        breath.send_json({"action": "start"})
        session = breath.receive_json()
        assert session["type"] == "started"
        breath.send_json({"action": "resonance_start"})
        resonance = breath.receive_json()
        assert resonance["type"] == "resonance_started"
    return {
        "coach": coach.json()["session_id"],
        "immersive": immersive.json()["session_id"],
        "breath": session["session_id"],
        "resonance": resonance["test_id"],
    }


def test_account_erasure_clears_noncompat_live_state_and_preserves_other_account(
    privacy_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seed the public account surfaces and verify scoped erasure on the real rights route."""
    monkeypatch.setattr(shared_advancedai, "_instance", None)
    monkeypatch.setattr(advancedai_mod, "_inmem", None)
    monkeypatch.setattr(braincoach_mod, "_coach", None)
    monkeypatch.setattr(education_mod, "_edu", None)
    monkeypatch.setattr(entrainment_mod, "_sessions", {})
    monkeypatch.setattr(immersive_mod, "_inmem", None)
    monkeypatch.setattr(immersive_mod, "_session_owner", {})
    monkeypatch.setattr(intelligence_mod, "_optimizer", None)
    monkeypatch.setattr(intelligence_mod, "_hydrated", set())
    monkeypatch.setattr(ws_breath_pacer, "_engine", None)
    monkeypatch.setattr(visualizers, "_visualizers", {})
    monkeypatch.delenv("FLUCTARA_ARCANE_MODEL", raising=False)

    owner = _seed_user("erasure-owner@x.com")
    other = _seed_user("erasure-other@x.com")
    clients = {user_id: _client(privacy_app, user_id) for user_id in (owner, other)}
    records = {
        user_id: _seed_noncompat_route_memory(client, user_id)
        for user_id, client in clients.items()
    }
    shared_suite = shared_advancedai.get_suite()
    for user_id in (owner, other):
        shared_suite.set_user_birth_date(user_id, date(1994, 6, 15))
        shared_suite.record_session_outcome(user_id, "focus", "preset", 0.65, 30)

    owner_visualizer = visualizers.visualizer_for(owner)
    other_visualizer = visualizers.visualizer_for(other)
    token = create_token(owner, _AUTH_SECRET)
    with clients[owner].websocket_connect(f"/ws/vibrana?token={token}") as realtime:
        realtime.send_json({"action": "state"})
        before = realtime.receive_json()
        assert before["mode"] == "focus"
        assert before["is_active"] is True
        erased = clients[owner].delete(
            "/api/v1/privacy/data?idempotency_key=erase-noncompat-memory"
        )
        assert erased.status_code == 200, erased.text
        receipt = erased.json()["receipt"]
        assert receipt["status"] == "completed"
        compat = next(
            row for row in receipt["components"] if row["component_id"] == "CMP-COMPAT-MEMORY"
        )
        assert compat["component_status"] == "completed"
        # GENUS results are stored under PUR-COGNITIVE now; CMP-GENERIC erases them.
        assert compat["record_count"] == 13 + int(_HAS_PROTOCOL_RUNNER)
        assert owner_visualizer.state == SacredGeometryState()
        realtime.send_json({"action": "state"})
        with pytest.raises(WebSocketDisconnect) as disconnected:
            realtime.receive_json()
        assert disconnected.value.code == 1008

    advanced = advancedai_mod._inmem
    coach = braincoach_mod._coach
    education = education_mod._edu
    immersive_suite = immersive_mod._inmem
    assert advanced is not None and coach is not None and education is not None
    assert immersive_suite is not None
    assert advanced.get_biorhythm(owner, date(2026, 12, 1)) is None
    assert advanced.get_user_patterns(owner) == {"sessions": 0, "patterns": []}
    assert shared_suite.get_biorhythm(owner) is None
    assert shared_suite.get_user_patterns(owner)["sessions"] == 0
    assert shared_suite.get_biorhythm(other) is not None
    assert shared_suite.get_user_patterns(other)["sessions"] == 1
    assert coach.get_session(records[owner]["coach"], owner) is None
    assert education.get_progress(owner) == []
    assert owner not in entrainment_mod._sessions
    assert immersive_suite.list_sessions(owner_ids={records[owner]["immersive"]}) == []
    assert records[owner]["immersive"] not in immersive_mod._session_owner
    assert owner not in visualizers._visualizers
    assert other_visualizer.state.is_active
    assert other_visualizer.state.mode.value == "focus"
    optimizer = intelligence_mod._optimizer
    pacer = ws_breath_pacer._engine
    assert optimizer is not None and pacer is not None
    assert not hasattr(genus_mod, "_battery")
    with engine_mod.get_session() as db:
        stored = db.query(GenericStore).filter_by(engine="cognitive_results")
        assert stored.filter_by(user_id=owner).count() == 0
        assert stored.filter_by(user_id=other).count() == 1
    assert owner not in optimizer._profiles
    assert (owner, "maximize_coherence") not in intelligence_mod._hydrated
    assert (other, "maximize_coherence") in intelligence_mod._hydrated
    assert other in optimizer._profiles
    assert records[owner]["breath"] not in pacer._sessions
    assert records[owner]["resonance"] not in pacer._tests
    assert records[other]["breath"] in pacer._sessions
    assert records[other]["resonance"] in pacer._tests

    other_client = clients[other]
    assert len(other_client.get("/api/v1/genus/results").json()) == 1
    assert other_client.get("/api/v1/advancedai/biorhythm").status_code == 200
    assert other_client.get("/api/v1/advancedai/learn/patterns").json()["sessions"] == 1
    assert other_client.get(f"/api/v1/coach/{records[other]['coach']}/debrief").status_code == 200
    assert len(other_client.get("/api/v1/education/progress").json()["progress"]) == 1
    other_sessions = other_client.get("/api/v1/immersive/sessions").json()["sessions"]
    assert [session["session_id"] for session in other_sessions] == [records[other]["immersive"]]
    if _HAS_PROTOCOL_RUNNER:
        assert other_client.get("/api/v1/entrainment/snapshot/erasure-test").status_code == 200
