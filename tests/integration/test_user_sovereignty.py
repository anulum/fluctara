# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — User sovereignty integration tests
"""Real HTTP proof for inspection, selective deletion, export, authz, and restart."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.context.policy import CONTEXT_SCHEMA_VERSION
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for
from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def sovereignty_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Any, Path]]:
    """Start isolated primary and rights stores with real field encryption."""

    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    database = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "sovereignty-test-key")
    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    try:
        yield create_app(), database
    finally:
        reset_rights_store()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _client(app: Any, owner_id: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner_id, _AUTH_SECRET)}"
    return client


def _grant(client: TestClient, purpose: str) -> None:
    response = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": purpose, "granted": True},
    )
    assert response.status_code == 200, response.text


def _profile_request() -> dict[str, Any]:
    effective = datetime.now(UTC)
    return {
        "idempotency_key": "profile-1",
        "expected_revision": 0,
        "schema_version": PROFILE_SCHEMA_VERSION,
        "notice_version": notice_version_for("PUR-PERSONALISE"),
        "purpose_id": "PUR-PERSONALISE",
        "fields": [
            {
                "field_id": "FLD-AUD-BINAURAL",
                "state": "value",
                "value": "avoid",
                "provenance": "self_report",
                "confidence": "declared",
                "effective_at": effective.isoformat(),
                "expires_at": (effective + timedelta(hours=24)).isoformat(),
            },
            {
                "field_id": "FLD-VIS-MOTION",
                "state": "value",
                "value": "reduce",
                "provenance": "self_report",
                "confidence": "declared",
                "effective_at": effective.isoformat(),
                "expires_at": (effective + timedelta(hours=24)).isoformat(),
            },
        ],
    }


def _context_request() -> dict[str, Any]:
    observed = datetime.now(UTC)
    return {
        "idempotency_key": "context-1",
        "expected_revision": 0,
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "notice_version": PURPOSE_REGISTRY_VERSION,
        "fields": [
            {
                "field_id": "CTX-SELF-REPORT",
                "state": "value",
                "value": "ready",
                "source": "self_report",
                "quality": "declared",
                "observed_at": observed.isoformat(),
                "expires_at": (observed + timedelta(minutes=30)).isoformat(),
                "uncertainty": 0.1,
            },
            {
                "field_id": "CTX-ACTIVITY",
                "state": "value",
                "value": "resting",
                "source": "self_report",
                "quality": "declared",
                "observed_at": observed.isoformat(),
                "expires_at": (observed + timedelta(minutes=30)).isoformat(),
                "uncertainty": 0.1,
            },
        ],
    }


def _seed_personal_data(owner: TestClient) -> None:
    _grant(owner, "PUR-PERSONALISE")
    assert owner.post("/api/v1/body-profile/revisions", json=_profile_request()).status_code == 201
    assert owner.post("/api/v1/context-profile/events", json=_context_request()).status_code == 201


def test_owner_inspects_deletes_and_exports_with_explicit_boundaries(
    sovereignty_runtime: tuple[Any, Path],
) -> None:
    """Inspection explains fields; deletion is selective; both export formats are usable."""

    app, _ = sovereignty_runtime
    owner = _client(app, "owner-a")
    _seed_personal_data(owner)

    inspected = owner.get("/api/v1/privacy/sovereignty")
    assert inspected.status_code == 200, inspected.text
    body = inspected.json()
    field = body["body_and_sensory_profile"]["revisions"][0]["fields"][0]
    assert field["value"] == "avoid"
    assert field["provenance"] == "self_report"
    assert field["explanation"]
    assert field["allowed_values"]
    context = body["context_profile"]["snapshot"]["fields"][0]
    assert context["source"] == "self_report"
    assert context["explanation"]
    assert "copies already downloaded" in str(body["deletion_boundaries"])

    deleted = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "body_profile",
            "idempotency_key": "delete-binaural",
            "expected_revision": 1,
            "field_ids": ["FLD-AUD-BINAURAL"],
        },
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deletion"]["revision"] == 2
    assert deleted.json()["compiler_reset"]["required"] is True
    after = owner.get("/api/v1/privacy/sovereignty").json()
    revisions = after["body_and_sensory_profile"]["revisions"]
    assert all(
        "FLD-AUD-BINAURAL" not in {item["field_id"] for item in revision["fields"]}
        for revision in revisions
    )
    assert after["field_deletion_tombstones"][0]["field_ids"] == ["FLD-AUD-BINAURAL"]

    machine = owner.get(
        "/api/v1/privacy/sovereignty/export",
        params={"format": "machine", "idempotency_key": "machine-export"},
    )
    assert machine.status_code == 200, machine.text
    artifact = machine.json()["artifacts"]["CMP-ORM"]["personal_profiles"][0]
    assert artifact["field_deletion_tombstones"][0]["field_ids"] == ["FLD-AUD-BINAURAL"]
    human = owner.get(
        "/api/v1/privacy/sovereignty/export",
        params={"format": "human", "idempotency_key": "human-export"},
    )
    assert human.status_code == 200, human.text
    assert human.headers["content-type"].startswith("text/plain")
    assert "FLUCTARA PERSONAL DATA EXPORT" in human.text
    assert "RIGHTS RECEIPT (VALUE-FREE)" in human.text
    assert '"status": "completed"' in human.text
    assert "CMP-ORM" in human.text


def test_sovereignty_is_owner_scoped_and_restart_safe(
    sovereignty_runtime: tuple[Any, Path],
) -> None:
    """Foreign and anonymous callers see nothing, while tombstones survive a restart."""

    app, database = sovereignty_runtime
    owner = _client(app, "owner-a")
    stranger = _client(app, "owner-b")
    _seed_personal_data(owner)
    assert TestClient(app).get("/api/v1/privacy/sovereignty").status_code == 401
    foreign = stranger.get("/api/v1/privacy/sovereignty")
    assert foreign.status_code == 200
    assert foreign.json()["body_and_sensory_profile"] is None
    assert foreign.json()["context_profile"] is None
    assert foreign.json()["field_deletion_tombstones"] == []
    assert (
        stranger.post(
            "/api/v1/privacy/sovereignty/field-deletions",
            json={
                "domain": "context_profile",
                "idempotency_key": "foreign-delete",
                "expected_revision": 1,
                "field_ids": ["CTX-SELF-REPORT"],
            },
        ).status_code
        == 404
    )

    deleted = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "context_profile",
            "idempotency_key": "delete-context",
            "expected_revision": 1,
            "field_ids": ["CTX-SELF-REPORT"],
        },
    )
    assert deleted.status_code == 200, deleted.text

    engine_mod.init_db(sqlite_url_for_path(database))
    restarted = _client(create_app(), "owner-a")
    state = restarted.get("/api/v1/privacy/sovereignty")
    assert state.status_code == 200, state.text
    snapshot_ids = {
        item["field_id"] for item in state.json()["context_profile"]["snapshot"]["fields"]
    }
    assert snapshot_ids == {"CTX-ACTIVITY"}
    assert state.json()["field_deletion_tombstones"][0]["field_ids"] == ["CTX-SELF-REPORT"]
    replay = restarted.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "context_profile",
            "idempotency_key": "delete-context",
            "expected_revision": 1,
            "field_ids": ["CTX-SELF-REPORT"],
        },
    )
    assert replay.status_code == 200
    assert replay.json()["deletion"]["tombstone_id"] == deleted.json()["deletion"]["tombstone_id"]


def test_account_erasure_removes_active_personal_stores_without_false_global_claim(
    sovereignty_runtime: tuple[Any, Path],
) -> None:
    """Account deletion reports component states and removes active profile/context rows."""

    app, _ = sovereignty_runtime
    owner = _client(app, "owner-a")
    _seed_personal_data(owner)
    erased = owner.delete("/api/v1/privacy/data", params={"idempotency_key": "erase-owner"})
    assert erased.status_code == 200, erased.text
    receipt = erased.json()["receipt"]
    orm = next(item for item in receipt["components"] if item["component_id"] == "CMP-ORM")
    backup = next(item for item in receipt["components"] if item["component_id"] == "CMP-BACKUP")
    assert orm["component_status"] == "completed"
    assert backup["component_status"] == "delayed"
    assert backup["action_code"] == "backup.tombstone_recorded"
    state = owner.get("/api/v1/privacy/sovereignty").json()
    assert state["body_and_sensory_profile"] is None
    assert state["context_profile"] is None
    assert "deleted everywhere" not in str(erased.json()).lower()


def test_field_deletion_request_bounds_fail_at_the_http_boundary(
    sovereignty_runtime: tuple[Any, Path],
) -> None:
    """Malformed identifiers and oversized context requests return 422, never 500."""

    app, _ = sovereignty_runtime
    owner = _client(app, "owner-a")
    malformed = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "body_profile",
            "idempotency_key": "bad-field-id",
            "expected_revision": 1,
            "field_ids": ["not a controlled identifier"],
        },
    )
    assert malformed.status_code == 422
    oversized = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "context_profile",
            "idempotency_key": "too-many-fields",
            "expected_revision": 1,
            "field_ids": [f"CTX-BOUND-{index}" for index in range(17)],
        },
    )
    assert oversized.status_code == 422


def test_field_deletion_without_the_server_key_is_a_fixed_503(
    sovereignty_runtime: tuple[Any, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unset encryption key is server setup: the caller reads a fixed sentence."""

    app, _ = sovereignty_runtime
    owner = _client(app, "owner-key-gone")
    _seed_personal_data(owner)
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    route_logger = logging.getLogger("fluctara.api.v1.privacy_sovereignty")
    monkeypatch.setattr(route_logger, "handlers", [*route_logger.handlers, caplog.handler])
    caplog.set_level(logging.WARNING, logger="fluctara.api.v1.privacy_sovereignty")
    refused = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "body_profile",
            "idempotency_key": "delete-without-key",
            "expected_revision": 1,
            "field_ids": ["FLD-AUD-BINAURAL"],
        },
    )
    assert (refused.status_code, refused.json()) == (
        503,
        {"detail": "Private profiles are temporarily unavailable. Please try again later."},
    )
    assert "profile encryption key is required" in caplog.text
    inspected = owner.get("/api/v1/privacy/sovereignty")
    assert (inspected.status_code, inspected.json()) == (
        503,
        {"detail": "Private profiles are temporarily unavailable. Please try again later."},
    )


def test_field_deletion_rejects_duplicate_fields_conflicts_and_unknown_policy_fields(
    sovereignty_runtime: tuple[Any, Path],
) -> None:
    """Duplicate fields return 422; stale revisions/idempotency return 409; policy errors 422."""

    app, _ = sovereignty_runtime
    owner = _client(app, "owner-errors")
    _seed_personal_data(owner)

    duplicate = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "body_profile",
            "idempotency_key": "dup-fields",
            "expected_revision": 1,
            "field_ids": ["FLD-AUD-BINAURAL", "FLD-AUD-BINAURAL"],
        },
    )
    assert duplicate.status_code == 422
    assert "field_ids must be unique" in duplicate.text

    stale_profile = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "body_profile",
            "idempotency_key": "stale-profile-rev",
            "expected_revision": 99,
            "field_ids": ["FLD-AUD-BINAURAL"],
        },
    )
    assert stale_profile.status_code == 409

    unknown_profile_field = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "body_profile",
            "idempotency_key": "unknown-profile-field",
            "expected_revision": 1,
            "field_ids": ["FLD-UNKNOWN-POLICY-CHECK"],
        },
    )
    assert unknown_profile_field.status_code == 422

    first_ctx = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "context_profile",
            "idempotency_key": "ctx-del-key",
            "expected_revision": 1,
            "field_ids": ["CTX-SELF-REPORT"],
        },
    )
    assert first_ctx.status_code == 200
    reused_ctx_conflict = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "context_profile",
            "idempotency_key": "ctx-del-key",
            "expected_revision": 1,
            "field_ids": ["CTX-ACTIVITY"],
        },
    )
    assert reused_ctx_conflict.status_code == 409

    unknown_ctx_field = owner.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "context_profile",
            "idempotency_key": "unknown-ctx-field",
            "expected_revision": 2,
            "field_ids": ["CTX-UNKNOWN-POLICY-CHECK"],
        },
    )
    assert unknown_ctx_field.status_code == 422
