# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Calibration-first onboarding composition test
"""Real HTTP proof of the onboarding, profile, consent, export, and revoke path."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def onboarding_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Create isolated real application, rights, auth, and encrypted profile stores."""

    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    database = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "onboarding-profile-test-key")
    user_store_provider.reset_user_store()
    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    try:
        yield create_app()
    finally:
        reset_rights_store()
        user_store_provider.reset_user_store()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _client(app: Any) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('owner', _AUTH_SECRET)}"
    return client


def test_calibration_first_onboarding_is_optional_receipted_and_revocable(
    onboarding_runtime: Any,
) -> None:
    """Compose the exact browser call sequence through production HTTP routes."""

    client = _client(onboarding_runtime)
    assert client.get("/api/v1/privacy/sovereignty").json()["body_and_sensory_profile"] is None

    granted = client.post(
        "/api/v1/privacy/consent",
        json={
            "purpose": "PUR-PERSONALISE",
            "granted": True,
            "notice_version": notice_version_for("PUR-PERSONALISE"),
            "policy_region": "unknown",
        },
    )
    assert granted.status_code == 200, granted.text
    assert granted.json()["state"] == "granted"

    effective = (datetime.now(UTC) - timedelta(minutes=1)).replace(microsecond=0).isoformat()
    fields = [
        ("FLD-AUD-BINAURAL", "prefer_not_to_say", None),
        ("FLD-VIS-MOTION", "value", "reduce"),
        ("FLD-ACCESS-SCREEN", "value", "system"),
        ("FLD-ACCESS-KEYBOARD", "value", "enabled"),
        ("FLD-ACCESS-CAPTIONS", "value", "when_available"),
        ("FLD-ACCESS-TOUCH", "value", "enlarged"),
        ("FLD-ACCESS-ALTERNATIVE", "value", "text"),
        ("FLD-PREF-EXPERIENCE", "value", "new"),
    ]
    revision = client.post(
        "/api/v1/body-profile/revisions",
        json={
            "idempotency_key": "onboarding-browser-draft-1",
            "expected_revision": 0,
            "schema_version": PROFILE_SCHEMA_VERSION,
            "notice_version": notice_version_for("PUR-PERSONALISE"),
            "purpose_id": "PUR-PERSONALISE",
            "fields": [
                {
                    "field_id": field_id,
                    "state": state,
                    **({"value": value} if state == "value" else {}),
                    "provenance": "self_report",
                    "measurement_method": None,
                    "confidence": "declared",
                    "effective_at": effective,
                }
                for field_id, state, value in fields
            ],
        },
    )
    assert revision.status_code == 201, revision.text
    receipt = revision.json()
    assert receipt["revision"] == 1
    assert len(receipt["digest"]) == 64
    assert {field["field_id"] for field in receipt["fields"]} == {
        field_id for field_id, _, _ in fields
    }
    assert "FLD-TACTILE-ENABLED" not in {field["field_id"] for field in receipt["fields"]}

    goal_catalogue = client.get("/api/v1/onboarding/goals")
    assert goal_catalogue.status_code == 200, goal_catalogue.text
    assert goal_catalogue.json()["goals"]["focus"] == "focus_attention"

    snapshot = client.get("/api/v1/privacy/sovereignty").json()
    profile = snapshot["body_and_sensory_profile"]
    assert profile["current_revision"] == 1
    assert profile["revisions"][0]["digest"] == receipt["digest"]
    audio = next(
        item for item in profile["revisions"][0]["fields"] if item["field_id"] == "FLD-AUD-BINAURAL"
    )
    assert audio["state"] == "prefer_not_to_say"

    exported = client.get(
        "/api/v1/privacy/sovereignty/export",
        params={"format": "machine", "idempotency_key": "onboarding-export-1"},
    )
    assert exported.status_code == 200, exported.text
    exported_profile = exported.json()["artifacts"]["CMP-ORM"]["personal_profiles"][0]
    assert exported_profile["body_and_sensory_profile"]["current_revision"] == 1

    withdrawn = client.post("/api/v1/privacy/consent/withdraw/PUR-PERSONALISE")
    assert withdrawn.json() == {"withdrawn": True}
    denied = client.post(
        "/api/v1/privacy/processing/check",
        json={"purpose": "PUR-PERSONALISE", "action": "collect"},
    )
    assert denied.json()["allowed"] is False

    deleted = client.post(
        "/api/v1/privacy/sovereignty/field-deletions",
        json={
            "domain": "body_profile",
            "idempotency_key": "onboarding-revoke-1",
            "expected_revision": 1,
            "field_ids": [field_id for field_id, _, _ in fields],
        },
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["compiler_reset"]["required"] is True
    after = client.get("/api/v1/privacy/sovereignty").json()
    assert all(not item["fields"] for item in after["body_and_sensory_profile"]["revisions"])
    assert after["field_deletion_tombstones"][0]["field_ids"] == sorted(
        field_id for field_id, _, _ in fields
    )
