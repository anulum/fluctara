# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable owner preference reads
"""Exercise actual ARSIS HTTP preference reads and retained scheduling custody."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.intelligence import arsis
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app


@pytest.fixture(scope="module")
def workspace_server() -> Iterator[TestClient]:
    """Exercise registered routes under the real application lifecycle."""
    with TestClient(create_app()) as client:
        yield client


@pytest.fixture()
def workspace_client(
    workspace_server: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Give each owner-read case an actual isolated durable profile database."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "runtime.db"))
    arsis._service = None
    workspace_server.headers["Authorization"] = (
        f"Bearer {create_token('preference-owner', get_auth_secret())}"
    )
    yield workspace_server
    if arsis._service is not None:
        arsis._service.close()
    arsis._service = None


@pytest.mark.parametrize("prefix", ["/api/v1/arsis", "/api/v2/arsis"])
def test_read_defaults_does_not_save_a_profile(
    workspace_client: TestClient, tmp_path: Path, prefix: str
) -> None:
    """An initial preference read returns absence without recording an update."""
    response = workspace_client.get(f"{prefix}/preferences?user_id=another-owner")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "user_id": "preference-owner",
        "preferred_goals": [],
        "circadian_preferences": {},
        "sensitivity_profile": {},
    }
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM arsis_profiles").fetchone()[0] == 0


@pytest.mark.parametrize("prefix", ["/api/v1/arsis", "/api/v2/arsis"])
def test_preferences_restore_exact_owner_data_after_restart(
    workspace_client: TestClient, prefix: str
) -> None:
    """The real read retains explicit zero and opaque nested scheduling fields."""
    submitted = {
        "preferred_goals": ["focus", "relaxation"],
        "circadian_preferences": {
            "morning_goal": "focus",
            "future_schedule": {"values": [0, None, False, "retained"], "unrecognised": 7},
        },
        "sensitivity_profile": {"retained_scalar": 0.0, "other_scalar": -2.0},
    }
    assert workspace_client.post(f"{prefix}/preferences", json=submitted).status_code == 200
    arsis.get_arsis_service().close()
    arsis._service = None
    restored = workspace_client.get(f"{prefix}/preferences").json()
    assert {key: restored[key] for key in submitted} == submitted
    workspace_client.headers["Authorization"] = (
        f"Bearer {create_token('separate-owner', get_auth_secret())}"
    )
    separate = workspace_client.get(f"{prefix}/preferences").json()
    assert separate["preferred_goals"] == []
    assert separate["circadian_preferences"] == {}
    assert separate["sensitivity_profile"] == {}
    assert separate["user_id"] == "separate-owner"


def test_public_preference_snapshot_does_not_mutate_loaded_owner(
    workspace_client: TestClient,
) -> None:
    """Editing a public service snapshot cannot mutate a later HTTP read."""
    submitted = {
        "preferred_goals": ["focus"],
        "circadian_preferences": {"future": {"items": [0]}},
        "sensitivity_profile": {"stored": 0},
    }
    assert workspace_client.post("/api/v1/arsis/preferences", json=submitted).status_code == 200
    snapshot = arsis.get_arsis_service().get_preferences("preference-owner")
    snapshot["preferred_goals"].append("sleep")
    snapshot["circadian_preferences"]["future"]["items"].append(5)
    snapshot["sensitivity_profile"]["stored"] = 1
    response = workspace_client.get("/api/v1/arsis/preferences").json()
    assert {key: response[key] for key in submitted} == submitted


def test_preference_read_requires_actual_authentication(workspace_client: TestClient) -> None:
    """An anonymous request cannot use a claimed owner to retrieve preferences."""
    workspace_client.headers.pop("Authorization")
    assert (
        workspace_client.get("/api/v1/arsis/preferences?user_id=preference-owner").status_code
        == 401
    )


def test_corrupt_preference_database_never_returns_empty_defaults(
    workspace_client: TestClient, tmp_path: Path
) -> None:
    """A real failed database open propagates before an empty owner snapshot is admitted."""
    database = tmp_path / "arsis_profiles.db"
    database.write_bytes(b"This is not a SQLite database")
    with pytest.raises(sqlite3.DatabaseError):
        workspace_client.get("/api/v1/arsis/preferences")
    assert database.read_bytes() == b"This is not a SQLite database"


@pytest.mark.parametrize("nonfinite", ["NaN", "Infinity", "-Infinity"])
def test_http_scalar_preferences_refuse_nonfinite_values(
    workspace_client: TestClient, nonfinite: str
) -> None:
    """Unserialisable numeric settings cannot poison a subsequent preference read."""
    response = workspace_client.post(
        "/api/v1/arsis/preferences",
        content='{"sensitivity_profile":{"stored":' + nonfinite + "}}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert workspace_client.get("/api/v1/arsis/preferences").json()["sensitivity_profile"] == {}


@pytest.mark.parametrize("prefix", ["/api/v1/arsis", "/api/v2/arsis", "/api/v2/predictor"])
def test_status_isolates_loaded_profiles(workspace_client: TestClient, prefix: str) -> None:
    """Each alias counts the caller only and leaves cold profiles on disk."""
    client = workspace_client
    path = f"{prefix}/status?user_id=preference-owner"
    other = {"Authorization": f"Bearer {create_token('other-owner', get_auth_secret())}"}
    record = "/api/v1/arsis/session/record"
    session = {"goal": "focus", "protocol": "focus", "duration_minutes": 5, "frequency_hz": 10}
    assert client.post(record, json=session).status_code == 200
    cold = client.get(path, headers=other)
    assert cold.status_code == 200
    assert cold.json()["users"] == cold.json()["tracked_sessions"] == 0
    service = arsis.get_arsis_service()
    assert service.status()["users"] == 1
    for _ in range(2):
        assert client.post(record, headers=other, json=session).status_code == 200
    overall = service.status()
    assert overall["users"] == 2
    assert overall["tracked_sessions"] == 3
    assert client.get(path).json() == {**overall, "users": 1, "tracked_sessions": 1}
    assert client.get(path, headers=other).json() == {
        **overall,
        "users": 1,
        "tracked_sessions": 2,
    }
    service.close()
    arsis._service = None
    assert client.get(path).json() == cold.json()
    assert arsis.get_arsis_service().status()["users"] == 0
