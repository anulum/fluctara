# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual single-neuron workspace HTTP lifecycle
"""Exercise registered routes, actual admission, exact seeds and owner persistence."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from typing import TypedDict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.lif_store import LIFWorkspaceStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app


class PreferencesBody(TypedDict):
    """Real JSON preference fields; seed stays an integer on the server boundary."""

    schema_version: str
    simulation: dict[str, int | float]
    min_freq: float
    max_freq: float
    steps: int


def preferences() -> PreferencesBody:
    """Use noisy maximum-seed input and a short actual numerical replay."""
    return {
        "schema_version": "fluctara.lif.workspace.v1",
        "simulation": {
            "entrainment_freq_hz": 10.0,
            "duration_s": 0.1,
            "amplitude": 0.5,
            "tau_mem": 20.0,
            "noise_std": 0.3,
            "dt_ms": 0.1,
            "seed": 2**64 - 1,
        },
        "min_freq": 2.0,
        "max_freq": 20.0,
        "steps": 5,
    }


@pytest.fixture
def runtime(studio_database_url: str) -> Iterator[tuple[TestClient, Session]]:
    """Register the real application and use a fresh actual SQL session per request."""
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    app = create_app()

    def database() -> Iterator[Session]:
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = database
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    with Session(engine) as db:
        yield client, db
    client.close()
    engine.dispose()


def test_all_workspace_operations_preserve_owner_seed_and_replay(
    runtime: tuple[TestClient, Session],
) -> None:
    """All real workspace routes commit/reload/delete and preserve full browser seed digits."""
    client, _ = runtime
    route = "/api/v1/lif/workspace"
    assert client.get(route).json()["preferences"] is None
    first = client.post("/api/v1/lif/simulate-entrainment", json=preferences()["simulation"])
    assert first.status_code == 200
    simulation = first.json()["simulation"]
    assert simulation["seed_decimal"] == str(2**64 - 1)
    assert first.json()["model_config"]["seed_decimal"] == simulation["seed_decimal"]
    saved = client.put(route, json=preferences())
    assert saved.status_code == 200
    assert saved.json()["seed_decimal"] == simulation["seed_decimal"]
    script = (
        "const p=JSON.parse(process.argv[1]);"
        'console.log(JSON.stringify({seed:p.seed_decimal,body:"{\\"seed\\":"+p.seed_decimal+"}"}));'
    )
    browser = json.loads(subprocess.check_output(["node", "-e", script, saved.text], text=True))
    assert browser["seed"] == str(2**64 - 1)
    assert json.loads(browser["body"])["seed"] == 2**64 - 1
    reload = client.get(route)
    assert reload.json() == saved.json()
    replay = client.post(
        "/api/v1/lif/simulate-entrainment", json=reload.json()["preferences"]["simulation"]
    )
    assert replay.json()["simulation"] == simulation
    bob = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}
    assert client.get(route, headers=bob).json()["preferences"] is None
    assert client.delete(route, headers=bob).json() == {"deleted": False}
    assert client.get(route).json() == saved.json()
    assert client.delete(route).json() == {"deleted": True}
    assert client.delete(route).json() == {"deleted": False}
    assert client.get(route).json()["preferences"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"min_freq": 50.0, "max_freq": 1.0},
        {"steps": True},
        {"steps": 4},
        {"user_id": "bob"},
        {"schema_version": "obsolete"},
        {"simulation": {"entrainment_freq_hz": 10.0, "tau_mem": 5.0, "dt_ms": 6.0}},
        {"simulation": {"entrainment_freq_hz": 10.0, "duration_s": 10.0, "dt_ms": 0.01}},
        {"simulation": {"entrainment_freq_hz": 10.0, "seed": "1"}},
        {"simulation": {"entrainment_freq_hz": 10.0, "seed": 2**64}},
    ],
)
def test_invalid_preferences_do_not_replace_committed_controls(
    runtime: tuple[TestClient, Session], changes: dict[str, object]
) -> None:
    """Framework refusals precede persistence; the prior complete document survives."""
    client, _ = runtime
    route = "/api/v1/lif/workspace"
    original = client.put(route, json=preferences()).json()
    assert client.put(route, json={**preferences(), **changes}).status_code == 422
    assert client.get(route).json() == original


def test_corrupt_preferences_fixed_refusal_and_owner_recovery(
    runtime: tuple[TestClient, Session],
) -> None:
    """Stored faults return a fixed503 while explicit delete/save remain usable."""
    client, db = runtime
    db.add(
        GenericStore(
            engine="lif_workspace",
            entity_type="preferences",
            entity_id="alice",
            user_id="alice",
            data_json="{",
        )
    )
    db.commit()
    response = client.get("/api/v1/lif/workspace")
    assert response.status_code == 503
    assert response.json() == {"detail": "Saved model settings are unavailable"}
    assert client.delete("/api/v1/lif/workspace").json() == {"deleted": True}
    assert client.put("/api/v1/lif/workspace", json=preferences()).status_code == 200
    db.expire_all()
    assert db.execute(select(GenericStore)).scalar_one().user_id == "alice"


def test_workspace_requires_actual_auth(runtime: tuple[TestClient, Session]) -> None:
    """No workspace operation can be reached with an anonymous request."""
    client, _ = runtime
    client.headers.pop("Authorization")
    for method in ["GET", "PUT", "DELETE"]:
        response = client.request(
            method, "/api/v1/lif/workspace", json=preferences() if method == "PUT" else None
        )
        assert response.status_code in {401, 403}


def test_connection_restart_sealed_controls_and_existing_privacy(
    studio_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both real database dialects preserve committed sealed controls and privacy custody."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "lif-workspace-disposable-test-key")
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    from fluctara.api.v1.lif_contracts import LIFWorkspacePreferences

    controls = LIFWorkspacePreferences.model_validate(preferences())
    with Session(engine) as db:
        store = LIFWorkspaceStore(db)
        store.save("alice", controls)
        store.save("bob", controls)
        assert (
            db.execute(select(GenericStore).where(GenericStore.user_id == "alice"))
            .scalar_one()
            .data_json.startswith("phi1:")
        )
    engine.dispose()
    restarted = create_engine(studio_database_url)
    with Session(restarted) as db:
        store = LIFWorkspaceStore(db)
        assert store.get("alice") == controls
        assert store.get("bob") == controls
        rights = GenericStoreRightsAdapter(db)
        exported = rights.process(RightsOperation.PORTABILITY, "alice", "export-lif")
        assert exported.record_count == 1 and exported.artifact is not None
        erased = rights.process(RightsOperation.ERASURE, "alice", "erase-lif")
        assert erased.record_count == 1
        assert store.get("alice") is None and store.get("bob") == controls
        assert store.delete("bob")
    restarted.dispose()
