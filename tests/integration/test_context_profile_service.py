# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile service integration tests
"""Real HTTP, SQLite, encryption, authz, restart, and concurrency context tests."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.context.contracts import ContextEventCreate
from fluctara.context.policy import CONTEXT_SCHEMA_VERSION
from fluctara.context.store import ContextConflictError, ContextProfileStore
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def context_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, Path]]:
    """Start an isolated application with real encrypted SQLite stores."""

    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    database = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "context-api-test-key")
    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    try:
        yield create_app(), database
    finally:
        reset_rights_store()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _client(app: Any, owner_id: str) -> TestClient:
    """Return one authenticated owner client."""

    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner_id, _AUTH_SECRET)}"
    return client


def _grant_device(client: TestClient, granted: bool = True) -> None:
    """Set the optional connected-device purpose for one owner."""

    response = client.post(
        "/api/v1/privacy/consent",
        json={"purpose": "PUR-DEVICE", "granted": granted},
    )
    assert response.status_code == 200, response.text


def _field(field_id: str, observed: datetime, value: Any) -> dict[str, Any]:
    """Build one API field from the three readiness-required classes."""

    common: dict[str, Any] = {
        "field_id": field_id,
        "state": "value",
        "value": value,
        "observed_at": observed.isoformat(),
        "expires_at": (observed + timedelta(minutes=30)).isoformat(),
        "uncertainty": 0.1,
    }
    if field_id == "CTX-SENSOR-QUALITY":
        common.update(
            {
                "source": "device_import",
                "quality": "measured_with_quality",
                "method": "frame-quality-v1",
                "frame_id": "frame-api-1",
            }
        )
    else:
        common.update({"source": "self_report", "quality": "declared"})
    return common


def _request(
    *,
    key: str = "event-1",
    revision: int = 0,
    observed: datetime | None = None,
    self_report: str = "ready",
) -> dict[str, Any]:
    """Build a complete readiness-input context event."""

    observed = observed or datetime.now(UTC)
    return {
        "idempotency_key": key,
        "expected_revision": revision,
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "notice_version": PURPOSE_REGISTRY_VERSION,
        "fields": [
            _field("CTX-SELF-REPORT", observed, self_report),
            _field("CTX-ACTIVITY", observed, "resting"),
            _field("CTX-SENSOR-QUALITY", observed, "good"),
        ],
    }


def test_http_context_is_encrypted_gated_and_safety_dominant(
    context_runtime: tuple[Any, Path],
) -> None:
    """The production route gates device input and never lets context beat stop inputs."""

    app, database = context_runtime
    owner = _client(app, "owner-a")
    stranger = _client(app, "owner-b")
    anonymous = TestClient(app)

    schema = owner.get("/api/v1/context-profile/schema")
    assert schema.status_code == 200
    assert schema.json()["readiness_score"] is None
    assert len(schema.json()["fields"]) == 12
    assert anonymous.get("/api/v1/context-profile/schema").status_code == 401
    assert owner.post("/api/v1/context-profile/events", json=_request()).status_code == 403

    _grant_device(owner)
    created = owner.post("/api/v1/context-profile/events", json=_request())
    assert created.status_code == 201, created.text
    assert created.json()["revision"] == 1
    assert owner.get("/api/v1/context-profile/events").status_code == 200
    snapshot = owner.get("/api/v1/context-profile/snapshot")
    assert snapshot.status_code == 200, snapshot.text
    assert len(snapshot.json()["fields"]) == 3
    assert "CTX-POSTURE" in snapshot.json()["missing_field_ids"]

    readiness = owner.post(
        "/api/v1/context-profile/readiness-inputs",
        json={"context_revision": 1, "user_stop_active": False},
    )
    assert readiness.status_code == 200, readiness.text
    assert (readiness.json()["state"], readiness.json()["score"]) == ("available", None)
    stopped = owner.post(
        "/api/v1/context-profile/readiness-inputs",
        json={"context_revision": 1, "user_stop_active": True},
    )
    assert stopped.json()["state"] == "blocked"
    constrained = owner.post(
        "/api/v1/context-profile/readiness-inputs",
        json={
            "context_revision": 1,
            "user_stop_active": False,
            "contraindication_refs": ["profile-constraint-1"],
        },
    )
    assert constrained.json()["reasons"] == ["contraindication_present"]

    assert stranger.get("/api/v1/context-profile/snapshot").status_code == 404
    assert stranger.get("/api/v1/context-profile/events").status_code == 404
    assert anonymous.get("/api/v1/context-profile/snapshot").status_code == 401
    with closing(sqlite3.connect(database)) as connection, connection:
        ciphertext = connection.execute("SELECT fields_ciphertext FROM context_events").fetchone()[
            0
        ]
    assert ciphertext.startswith("phi1:")
    assert "ready" not in ciphertext

    unknown = _request(key="unknown", revision=1)
    unknown["fields"][0]["field_id"] = "CTX-UNKNOWN"
    assert owner.post("/api/v1/context-profile/events", json=unknown).status_code == 422


def test_replay_offline_conflict_and_restart_are_exact(
    context_runtime: tuple[Any, Path],
) -> None:
    """Idempotency, optimistic revisions, late observations, and restart fail closed."""

    app, database = context_runtime
    owner = _client(app, "owner-a")
    _grant_device(owner)
    observed = datetime.now(UTC)
    request = _request(observed=observed)
    created = owner.post("/api/v1/context-profile/events", json=request)
    assert created.status_code == 201
    assert owner.post("/api/v1/context-profile/events", json=request).json() == created.json()

    reused = _request(observed=observed, self_report="unsure")
    assert owner.post("/api/v1/context-profile/events", json=reused).status_code == 409
    stale = _request(key="stale", revision=0, observed=observed + timedelta(seconds=1))
    assert owner.post("/api/v1/context-profile/events", json=stale).status_code == 409
    late = _request(key="late", revision=1, observed=observed - timedelta(seconds=1))
    assert owner.post("/api/v1/context-profile/events", json=late).status_code == 409

    second = _request(key="event-2", revision=1, observed=observed + timedelta(seconds=1))
    assert owner.post("/api/v1/context-profile/events", json=second).status_code == 201
    engine_mod.init_db(sqlite_url_for_path(database))
    restarted = _client(create_app(), "owner-a")
    snapshot = restarted.get("/api/v1/context-profile/snapshot")
    assert snapshot.status_code == 200
    assert snapshot.json()["revision"] == 2
    mismatch = restarted.post(
        "/api/v1/context-profile/readiness-inputs",
        json={"context_revision": 1, "user_stop_active": False},
    )
    assert mismatch.status_code == 409


def test_owner_can_clear_after_withdrawal(
    context_runtime: tuple[Any, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Withdrawal rejects before decryption but never blocks owner deletion."""

    app, _ = context_runtime
    owner = _client(app, "owner-a")
    _grant_device(owner)
    assert owner.post("/api/v1/context-profile/events", json=_request()).status_code == 201
    _grant_device(owner, granted=False)

    def reject_pre_authorization_decrypt(_: str) -> NoReturn:
        raise AssertionError("withdrawn-purpose ciphertext was decrypted")

    monkeypatch.setattr("fluctara.context.store.unseal_fields", reject_pre_authorization_decrypt)
    assert owner.get("/api/v1/context-profile/snapshot").status_code == 403
    cleared = owner.delete("/api/v1/context-profile")
    assert cleared.status_code == 200
    assert cleared.json() == {"deleted_events": 1}
    assert owner.get("/api/v1/context-profile/snapshot").status_code == 404
    assert owner.delete("/api/v1/context-profile").json() == {"deleted_events": 0}


def test_concurrent_context_writers_have_one_successor(
    context_runtime: tuple[Any, Path],
) -> None:
    """Two real sessions racing from revision zero produce one event and one conflict."""

    _, database = context_runtime
    observed = datetime.now(UTC)

    def append(key: str, self_report: str) -> str:
        session = engine_mod.get_session()
        try:
            request = ContextEventCreate.model_validate(
                _request(key=key, observed=observed, self_report=self_report)
            )
            ContextProfileStore(session).append("owner-race", request)
        except ContextConflictError:
            return "conflict"
        finally:
            session.close()
        return "created"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda item: append(*item),
                (("race-a", "ready"), ("race-b", "unsure")),
            )
        )
    assert sorted(results) == ["conflict", "created"]
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute(
            "SELECT current_revision FROM context_profiles WHERE owner_id='owner-race'"
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT COUNT(*) FROM context_events WHERE owner_id='owner-race'"
        ).fetchone() == (1,)


def _capture_route_log(name: str, monkeypatch: pytest.MonkeyPatch, caplog: Any) -> None:
    # create_app() reconfigures the root handlers, so capture on the route's own logger.
    route_logger = logging.getLogger(name)
    monkeypatch.setattr(route_logger, "handlers", [*route_logger.handlers, caplog.handler])
    caplog.set_level(logging.WARNING, logger=name)


def test_http_context_requires_encryption_key(
    context_runtime: tuple[Any, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The API cannot accidentally persist transient context as plaintext."""

    app, _ = context_runtime
    owner = _client(app, "owner-without-key")
    _grant_device(owner)
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    _capture_route_log("fluctara.api.v1.context_profiles", monkeypatch, caplog)
    response = owner.post("/api/v1/context-profile/events", json=_request())
    assert (response.status_code, response.json()) == (
        503,
        {"detail": "Context profiles are temporarily unavailable. Please try again later."},
    )
    assert "context encryption key is required" in caplog.text
