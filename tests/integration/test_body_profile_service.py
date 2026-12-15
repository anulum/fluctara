# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile service integration tests
"""Real HTTP, SQLite, encryption, isolation, replay, and restart profile tests."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.profiles.contracts import ProfileRevisionCreate
from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
from fluctara.profiles.store import BodyProfileStore, ProfileConflictError
from fluctara.server import _AUTH_SECRET, create_app

EFFECTIVE = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=1)


@pytest.fixture
def profile_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, Path]]:
    """Start an isolated application with real encrypted SQLite stores."""

    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    database = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "profile-test-key-material")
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


def _grant(client: TestClient) -> None:
    response = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": "PUR-PERSONALISE", "granted": True},
    )
    assert response.status_code == 200, response.text


def _request(*, key: str = "profile-1", revision: int = 0, value: str = "avoid") -> dict[str, Any]:
    return {
        "idempotency_key": key,
        "expected_revision": revision,
        "schema_version": PROFILE_SCHEMA_VERSION,
        "notice_version": notice_version_for("PUR-PERSONALISE"),
        "purpose_id": "PUR-PERSONALISE",
        "fields": [
            {
                "field_id": "FLD-AUD-BINAURAL",
                "state": "value",
                "value": value,
                "provenance": "self_report",
                "confidence": "declared",
                "effective_at": EFFECTIVE.isoformat(),
                "expires_at": (EFFECTIVE + timedelta(hours=24)).isoformat(),
            },
            {
                "field_id": "FLD-VIS-MOTION",
                "state": "prefer_not_to_say",
                "provenance": "self_report",
                "confidence": "declared",
                "effective_at": EFFECTIVE.isoformat(),
            },
        ],
    }


def test_http_snapshot_is_encrypted_replayable_and_selectively_disclosed(
    profile_runtime: tuple[Any, Path],
) -> None:
    """The production route persists ciphertext and returns purpose-limited state."""

    app, database = profile_runtime
    client = _client(app, "owner-a")
    _grant(client)
    request = _request()
    created = client.post("/api/v1/body-profile/revisions", json=request)
    assert created.status_code == 201, created.text
    assert created.json()["revision"] == 1
    assert created.json()["fields"][0]["value"] == "avoid"
    assert client.post("/api/v1/body-profile/revisions", json=request).json() == created.json()

    disclosed = client.get(
        "/api/v1/body-profile/disclosure", params={"purpose_id": "PUR-PERSONALISE"}
    )
    assert disclosed.status_code == 200, disclosed.text
    assert [field["field_id"] for field in disclosed.json()["fields"]] == [
        "FLD-AUD-BINAURAL",
        "FLD-VIS-MOTION",
    ]
    audit = client.get("/api/v1/body-profile/audit").json()
    assert audit[0]["field_count"] == 2
    assert "avoid" not in str(audit)

    with closing(sqlite3.connect(database)) as connection, connection:
        ciphertext = connection.execute(
            "SELECT fields_ciphertext FROM body_profile_revisions"
        ).fetchone()[0]
    assert ciphertext.startswith("phi1:")
    assert "avoid" not in ciphertext


def test_owner_scope_consent_and_policy_fail_closed(profile_runtime: tuple[Any, Path]) -> None:
    """Authentication, consent, owner isolation, stale versions, and gated fields deny."""

    app, _ = profile_runtime
    owner = _client(app, "owner-a")
    stranger = _client(app, "owner-b")
    anonymous = TestClient(app)
    schema = owner.get("/api/v1/body-profile/schema")
    assert schema.status_code == 200
    available = {field["field_id"]: field["available"] for field in schema.json()["fields"]}
    assert available["FLD-AUD-BINAURAL"] is True
    assert available["FLD-AUD-OUTPUT"] is False
    assert anonymous.get("/api/v1/body-profile/schema").status_code == 401
    assert owner.post("/api/v1/body-profile/revisions", json=_request()).status_code == 403
    _grant(owner)
    assert owner.post("/api/v1/body-profile/revisions", json=_request()).status_code == 201
    assert stranger.get("/api/v1/body-profile/audit").json() == []
    assert (
        stranger.get(
            "/api/v1/body-profile/disclosure", params={"purpose_id": "PUR-PERSONALISE"}
        ).status_code
        == 403
    )
    _grant(stranger)
    assert (
        stranger.get(
            "/api/v1/body-profile/disclosure", params={"purpose_id": "PUR-PERSONALISE"}
        ).status_code
        == 404
    )
    assert anonymous.get("/api/v1/body-profile/audit").status_code == 401

    stale = _request(key="stale")
    stale["schema_version"] = "stale"
    assert owner.post("/api/v1/body-profile/revisions", json=stale).status_code == 422
    gated = _request(key="gated", revision=1)
    gated["fields"] = [
        {
            **gated["fields"][0],
            "field_id": "FLD-AUD-OUTPUT",
            "provenance": "calibration",
            "confidence": "measured_with_quality",
            "measurement_method": "qualified-device-calibration-v1",
        }
    ]
    assert owner.post("/api/v1/body-profile/revisions", json=gated).status_code == 422
    arbitrary = _request(key="arbitrary", revision=1)
    arbitrary["fields"][0]["value"] = {"diagnosis": "must-not-be-stored"}
    assert owner.post("/api/v1/body-profile/revisions", json=arbitrary).status_code == 422
    reused = _request(key="profile-1", revision=1, value="high")
    assert owner.post("/api/v1/body-profile/revisions", json=reused).status_code == 409


def test_revision_conflicts_corrections_and_restart_survive(
    profile_runtime: tuple[Any, Path],
) -> None:
    """Optimistic concurrency, correction history, and reopened sessions retain state."""

    app, database = profile_runtime
    client = _client(app, "owner-a")
    _grant(client)
    assert client.post("/api/v1/body-profile/revisions", json=_request()).status_code == 201
    changed = _request(key="profile-2", revision=1, value="low")
    changed["fields"][0]["correction_of_revision"] = 1
    second = client.post("/api/v1/body-profile/revisions", json=changed)
    assert second.status_code == 201, second.text
    assert second.json()["revision"] == 2
    conflict = _request(key="profile-3", revision=1, value="high")
    assert client.post("/api/v1/body-profile/revisions", json=conflict).status_code == 409

    engine_mod.init_db(sqlite_url_for_path(database))
    restarted = _client(create_app(), "owner-a")
    disclosure = restarted.get(
        "/api/v1/body-profile/disclosure", params={"purpose_id": "PUR-PERSONALISE"}
    )
    assert disclosure.status_code == 200, disclosure.text
    binaural = next(
        field for field in disclosure.json()["fields"] if field["field_id"] == "FLD-AUD-BINAURAL"
    )
    assert (binaural["value"], binaural["correction_of_revision"]) == ("low", 1)

    future = _request(key="profile-4", revision=2, value="high")
    future["fields"][0]["correction_of_revision"] = 9
    assert restarted.post("/api/v1/body-profile/revisions", json=future).status_code == 422


def test_concurrent_writers_cannot_create_two_successor_revisions(
    profile_runtime: tuple[Any, Path],
) -> None:
    """Two real sessions racing from revision zero produce one winner and one conflict."""

    _, database = profile_runtime

    def append(key: str, value: str) -> str:
        session = engine_mod.get_session()
        try:
            BodyProfileStore(session).append(
                "owner-race",
                ProfileRevisionCreate.model_validate(_request(key=key, value=value)),
            )
        except ProfileConflictError:
            return "conflict"
        finally:
            session.close()
        return "created"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(lambda item: append(*item), (("race-a", "low"), ("race-b", "high")))
        )
    assert sorted(results) == ["conflict", "created"]
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute(
            "SELECT current_revision FROM body_profiles WHERE owner_id='owner-race'"
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT COUNT(*) FROM body_profile_revisions WHERE owner_id='owner-race'"
        ).fetchone() == (1,)


def _capture_route_log(name: str, monkeypatch: pytest.MonkeyPatch, caplog: Any) -> None:
    # create_app() reconfigures the root handlers, so capture on the route's own logger.
    route_logger = logging.getLogger(name)
    monkeypatch.setattr(route_logger, "handlers", [*route_logger.handlers, caplog.handler])
    caplog.set_level(logging.WARNING, logger=name)


def test_profile_write_requires_encryption_key(
    profile_runtime: tuple[Any, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Development cannot accidentally persist profile values as plaintext."""

    app, _ = profile_runtime
    client = _client(app, "owner-without-key")
    _grant(client)
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    _capture_route_log("fluctara.api.v1.body_profiles", monkeypatch, caplog)
    response = client.post("/api/v1/body-profile/revisions", json=_request(key="no-key"))
    # A missing server key is setup, not caller input: 503, fixed sentence, cause logged.
    assert (response.status_code, response.json()) == (
        503,
        {"detail": "Body profiles are temporarily unavailable. Please try again later."},
    )
    assert "profile encryption key is required" in caplog.text
