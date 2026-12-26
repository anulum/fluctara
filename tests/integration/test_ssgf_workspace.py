# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF saved-control HTTP lifecycle
"""Exercise authenticated saved controls against real SQL and native geometry."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

ROUTE = "/api/v1/ssgf/workspace"


def _query_value(value: object) -> str | int | float | bool | None:
    """Return a saved control as a query value, refusing anything a query cannot carry."""
    assert value is None or isinstance(value, str | int | float | bool), value
    return value


def preferences() -> dict[str, object]:
    """Provide the complete controls with the largest exact native seed."""
    return {
        "schema_version": "fluctara.ssgf.workspace.v1",
        "n": 16,
        "lr_z": 0.01,
        "n_micro": 2,
        "noise_amp": 0.02,
        "pgbo_enabled": True,
        "seed_decimal": "18446744073709551615",
        "n_outer": 2,
    }


@pytest.fixture(scope="module")
def application() -> FastAPI:
    """Register one actual application for the isolated request lifecycles."""
    return create_app()


@pytest.fixture
def runtime(studio_database_url: str, application: FastAPI) -> Iterator[tuple[TestClient, Session]]:
    """Use the registered server and isolated actual SQL sessions per request."""
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    app = application

    def database() -> Iterator[Session]:
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = database
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    try:
        with Session(engine) as db:
            yield client, db
    finally:
        client.close()
        app.dependency_overrides.pop(get_db)
        engine.dispose()


def test_saved_controls_are_complete_lossless_and_account_owned(
    runtime: tuple[TestClient, Session],
) -> None:
    """All three actual operations preserve digits and foreign-account settings."""
    client, db = runtime
    empty = client.get(ROUTE)
    assert empty.status_code == 200
    assert empty.json() == {
        "basis": "synthetic_geometry_model",
        "implementation": "compiled-rust",
        "physiological_measurement": False,
        "emitted_audio": False,
        "geometry_persisted": False,
        "preferences": None,
    }
    assert db.execute(select(GenericStore)).first() is None
    saved = client.put(ROUTE, json=preferences())
    assert saved.status_code == 200
    assert saved.json()["preferences"] == preferences()
    assert client.get(ROUTE).json() == saved.json()
    bob = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}
    assert client.get(ROUTE, headers=bob).json()["preferences"] is None
    assert client.delete(ROUTE, headers=bob).json() == {"deleted": False}
    assert client.get(ROUTE).json() == saved.json()
    assert client.delete(ROUTE).json() == {"deleted": True}
    assert client.delete(ROUTE).json() == {"deleted": False}
    assert client.get(ROUTE).json()["preferences"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": "obsolete"},
        {"user_id": "bob"},
        {"n": 15},
        {"n": True},
        {"lr_z": "0.1"},
        {"lr_z": -0.1},
        {"noise_amp": 1.1},
        {"n_micro": 0},
        {"n_micro": 101},
        {"n_outer": 0},
        {"n_outer": 101},
        {"pgbo_enabled": 1},
        {"seed_decimal": "18446744073709551616"},
        {"seed_decimal": "184467440737095516150"},
        {"seed_decimal": "01"},
        {"seed_decimal": "-1"},
        {"seed_decimal": "1e2"},
        {"seed_decimal": 42},
    ],
)
def test_invalid_controls_preserve_the_committed_document(
    runtime: tuple[TestClient, Session], changes: dict[str, object]
) -> None:
    """Admission rejects malformed controls before replacing an existing row."""
    client, _ = runtime
    saved = client.put(ROUTE, json=preferences())
    assert saved.status_code == 200
    assert client.put(ROUTE, json={**preferences(), **changes}).status_code == 422
    assert client.get(ROUTE).json() == saved.json()


@pytest.mark.parametrize("missing", list(preferences()))
def test_saved_documents_require_every_control(
    runtime: tuple[TestClient, Session], missing: str
) -> None:
    """Incomplete requests cannot silently acquire defaults or erase saved controls."""
    client, _ = runtime
    controls = preferences()
    del controls[missing]
    assert client.put(ROUTE, json=controls).status_code == 422
    assert client.get(ROUTE).json()["preferences"] is None


@pytest.mark.parametrize("payload", ["{", "null", "[]", '{"schema_version":"obsolete"}'])
def test_corruption_is_unavailable_and_explicit_recovery_works(
    runtime: tuple[TestClient, Session], payload: str
) -> None:
    """Corrupt saved records are fixed refusals; they never become fake defaults."""
    client, db = runtime
    db.add(
        GenericStore(
            engine="ssgf_workspace",
            entity_type="preferences",
            entity_id="alice",
            user_id="alice",
            data_json=payload,
        )
    )
    db.commit()
    refused = client.get(ROUTE)
    assert refused.status_code == 503
    assert refused.json() == {"detail": "Saved SSGF settings are unavailable."}
    assert client.delete(ROUTE).json() == {"deleted": True}
    assert client.put(ROUTE, json=preferences()).status_code == 200


def test_workspace_requires_actual_account_authentication(
    runtime: tuple[TestClient, Session],
) -> None:
    """No preference operation is reachable anonymously or with an expired token."""
    client, _ = runtime
    client.headers.pop("Authorization")
    expired = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET, ttl_s=-1)}"}
    for headers in ({}, expired):
        for method in ("GET", "PUT", "DELETE"):
            response = client.request(
                method, ROUTE, headers=headers, json=preferences() if method == "PUT" else None
            )
            assert response.status_code in {401, 403}


def test_saved_controls_replay_the_actual_native_geometry(
    runtime: tuple[TestClient, Session],
) -> None:
    """Lossless saved controls reproduce native logs and intent without storing geometry."""
    pytest.importorskip("fluctara_engine", reason="requires the actual compiled Rust installation")
    client, db = runtime
    controls = preferences()
    params: dict[str, str | int | float | bool | None] = {
        k: _query_value(v)
        for k, v in controls.items()
        if k not in {"schema_version", "seed_decimal", "n_outer"}
    }
    params["seed"] = int(str(controls["seed_decimal"]))
    assert client.post("/api/v1/ssgf/init", params=params).is_success
    first = client.post(
        "/api/v1/ssgf/step", params={"n_outer": _query_value(controls["n_outer"])}
    ).json()
    assert len(first["logs"]) == 2
    assert client.put(ROUTE, json=controls).is_success
    saved = client.get(ROUTE).json()["preferences"]
    params["seed"] = int(saved["seed_decimal"])
    assert client.post("/api/v1/ssgf/init", params=params).is_success
    assert client.post("/api/v1/ssgf/step", params={"n_outer": saved["n_outer"]}).json() == first
    row = db.execute(select(GenericStore)).scalar_one()
    assert json.loads(row.data_json) == controls


def test_storage_faults_never_report_a_successful_operation(
    runtime: tuple[TestClient, Session],
) -> None:
    """A real missing table yields fixed refusals for all three operations."""
    client, db = runtime
    Base.metadata.tables[GenericStore.__tablename__].drop(db.get_bind())
    for method, detail in (
        ("GET", "Saved SSGF settings are unavailable."),
        ("PUT", "SSGF settings could not be saved."),
        ("DELETE", "SSGF settings could not be removed."),
    ):
        response = client.request(method, ROUTE, json=preferences() if method == "PUT" else None)
        assert response.status_code == 503
        assert response.json() == {"detail": detail}


def test_production_sealing_refusal_preserves_unsaved_state(
    runtime: tuple[TestClient, Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Existing production key admission refuses a write without storing plaintext."""
    client, db = runtime
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
    refused = client.put(ROUTE, json=preferences())
    assert refused.status_code == 503
    assert refused.json() == {"detail": "SSGF settings could not be saved."}
    assert db.execute(select(GenericStore)).first() is None
    assert client.get(ROUTE).json()["preferences"] is None


def test_sealed_controls_restart_export_erasure_and_corruption(
    studio_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Actual database reconnection and existing rights preserve owner custody."""
    from fluctara.scpn.ssgf_workspace import SSGFWorkspacePreferences, SSGFWorkspaceStore

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "ssgf-disposable-test-key")
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    controls = SSGFWorkspacePreferences.model_validate(preferences())
    with Session(engine) as db:
        store = SSGFWorkspaceStore(db)
        assert store.save("alice", controls) == controls
        assert store.save("bob", controls) == controls
        row = db.execute(select(GenericStore).where(GenericStore.user_id == "alice")).scalar_one()
        assert row.data_json.startswith("phi1:")
        assert controls.seed_decimal not in row.data_json
    engine.dispose()
    restarted = create_engine(studio_database_url)
    with Session(restarted) as db:
        store = SSGFWorkspaceStore(db)
        assert store.get("alice") == controls
        assert store.get("bob") == controls
        rights = GenericStoreRightsAdapter(db)
        exported = rights.process(RightsOperation.PORTABILITY, "alice", "export-ssgf")
        assert exported.record_count == 1 and exported.artifact is not None
        assert exported.artifact[0]["data"] == preferences()
        erased = rights.process(RightsOperation.ERASURE, "alice", "erase-ssgf")
        assert erased.record_count == 1
        assert store.get("alice") is None and store.get("bob") == controls
    restarted.dispose()


def test_unreadable_sealed_controls_allow_explicit_deletion(
    runtime: tuple[TestClient, Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Loss of an existing encryption key does not turn ciphertext into defaults."""
    client, _ = runtime
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "ssgf-disposable-test-key")
    assert client.put(ROUTE, json=preferences()).is_success
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    response = client.get(ROUTE)
    assert response.status_code == 503
    assert response.json() == {"detail": "Saved SSGF settings are unavailable."}
    assert client.delete(ROUTE).json() == {"deleted": True}
