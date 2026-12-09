# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test SDK Persistence
"""``/api/v1/sdk`` keeps its records in the application database.

Two application instances, each with its own engine on one SQLite file, stand for two
workers or a restart. An organisation registered through one is read, used and
validated through the other, its rows are in the file, and the rights coordinator's
generic component exports them (without the licence key) and erases them with the
account while another account's rows stay.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.registry import COMPONENT_BY_ID, MANIFEST_VERSION
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app

OWNER = "sdk-owner"
OTHER = "sdk-other"


def _headers(user_id: str) -> dict[str, str]:
    """Bearer headers for ``user_id``."""
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


def _engine(path: Path) -> Engine:
    """An engine on the SQLite file at ``path``."""
    return create_engine(sqlite_url_for_path(path), connect_args={"check_same_thread": False})


def _app(engine: Engine) -> FastAPI:
    """An application whose request sessions come from ``engine``."""
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _db() -> Iterator[Session]:
        """Yield one session per request."""
        with sessions() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = _db
    return app


@pytest.fixture
def db_file(tmp_path: Path) -> Iterator[Path]:
    """An application database file with the schema created."""
    path = tmp_path / "app.db"
    engine = _engine(path)
    Base.metadata.create_all(engine)
    engine.dispose()
    yield path


def _register(client: TestClient, user_id: str, name: str) -> dict[str, Any]:
    """Register an organisation with a clinician and a patient through the routes."""
    h = _headers(user_id)
    org = client.post(
        "/api/v1/sdk/organizations",
        json={"name": name, "contact_email": "ops@clinic.test", "tier": "basic"},
        headers=h,
    )
    assert org.status_code == 200, org.text
    oid = org.json()["org_id"]
    cid = client.post(
        f"/api/v1/sdk/organizations/{oid}/clinicians",
        json={"name": "Dr. P", "email": "p@clinic.test"},
        headers=h,
    ).json()["clinician_id"]
    client.post(
        f"/api/v1/sdk/organizations/{oid}/patients",
        json={"clinician_id": cid, "identifier": f"MRN-{user_id}"},
        headers=h,
    )
    key = client.get(f"/api/v1/sdk/organizations/{oid}/license", headers=h).json()["api_key"]
    return {"org_id": oid, "clinician_id": cid, "api_key": key}


def test_an_app_registered_through_the_route_survives_a_store_reopen(db_file: Path) -> None:
    """An organisation registered through the routes is in the file and served after a reopen."""
    first = _engine(db_file)
    t = _register(TestClient(_app(first)), OWNER, "Clinic One")
    first.dispose()

    with Session(_engine(db_file)) as raw:
        kinds = raw.scalars(
            select(GenericStore.entity_type).where(
                GenericStore.engine == "sdk_suite", GenericStore.user_id == OWNER
            )
        ).all()
    assert {"organization", "license", "license_key", "clinician", "patient"} <= set(kinds)

    reopened = _engine(db_file)
    try:
        client = TestClient(_app(reopened))
        h = _headers(OWNER)
        org = client.get(f"/api/v1/sdk/organizations/{t['org_id']}", headers=h)
        assert org.status_code == 200 and org.json()["name"] == "Clinic One"
        patients = client.get(f"/api/v1/sdk/organizations/{t['org_id']}/patients", headers=h)
        assert [p["identifier"] for p in patients.json()["patients"]] == [f"MRN-{OWNER}"]
        valid = client.post("/api/v1/sdk/validate-key", json={"api_key": t["api_key"]}, headers=h)
        assert valid.json() == {
            "valid": True,
            "org_id": t["org_id"],
            "tier": "basic",
            "org_name": "Clinic One",
        }
    finally:
        reopened.dispose()


def test_two_app_instances_see_the_same_rows(db_file: Path) -> None:
    """Two application instances on one file share reads, writes and key validity."""
    one, two = _engine(db_file), _engine(db_file)
    try:
        a, b = TestClient(_app(one)), TestClient(_app(two))
        h = _headers(OWNER)
        t = _register(a, OWNER, "Shared Clinic")
        listed = b.get("/api/v1/sdk/organizations", headers=h).json()["organizations"]
        assert [o["org_id"] for o in listed] == [t["org_id"]]

        # A write through one worker is seen by the other, including the seat cap.
        off = b.post(f"/api/v1/sdk/clinicians/{t['clinician_id']}/deactivate", headers=h)
        assert off.status_code == 200 and off.json()["active"] is False
        clinicians = a.get(f"/api/v1/sdk/organizations/{t['org_id']}/clinicians", headers=h)
        assert [c["active"] for c in clinicians.json()["clinicians"]] == [False]
        upgraded = a.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/license/upgrade?tier=professional", headers=h
        ).json()
        old = b.post("/api/v1/sdk/validate-key", json={"api_key": t["api_key"]}, headers=h)
        assert old.json() == {"valid": False}
        new = b.post("/api/v1/sdk/validate-key", json={"api_key": upgraded["api_key"]}, headers=h)
        assert new.json()["tier"] == "professional"
    finally:
        one.dispose()
        two.dispose()


def test_rights_export_and_erasure_cover_the_account_sdk_rows(db_file: Path) -> None:
    """Export carries the account's SDK rows without the key; erasure removes only them."""
    engine = _engine(db_file)
    try:
        client = TestClient(_app(engine))
        mine = _register(client, OWNER, "Mine")
        theirs = _register(client, OTHER, "Theirs")
        with Session(engine) as db:
            adapter = GenericStoreRightsAdapter(db)
            exported = adapter.process(RightsOperation.ACCESS, OWNER, "job-access")
            artifact = exported.artifact or []
            sdk_rows = [row for row in artifact if row["engine"] == "sdk_suite"]
            kinds = {row["entity_type"] for row in sdk_rows}
            assert {"organization", "license", "clinician", "patient"} <= kinds
            licence = next(row for row in sdk_rows if row["entity_type"] == "license")
            assert "api_key" not in licence["data"]
            assert mine["api_key"] not in str(artifact)
            assert all(row["data"].get("org_id") != theirs["org_id"] for row in sdk_rows)

            erased = adapter.process(RightsOperation.ERASURE, OWNER, "job-erase")
            assert erased.record_count >= len(sdk_rows)
            left = db.scalars(
                select(GenericStore.user_id).where(GenericStore.engine == "sdk_suite")
            ).all()
        assert set(left) == {OTHER}

        h = _headers(OWNER)
        assert client.get("/api/v1/sdk/organizations", headers=h).json() == {"organizations": []}
        gone = client.post("/api/v1/sdk/validate-key", json={"api_key": mine["api_key"]}, headers=h)
        assert gone.json() == {"valid": False}
        kept = client.post(
            "/api/v1/sdk/validate-key", json={"api_key": theirs["api_key"]}, headers=h
        )
        assert kept.json()["org_id"] == theirs["org_id"]
    finally:
        engine.dispose()


def _manifest_order(version: str) -> tuple[str, int]:
    """Return a manifest version ``YYYY-MM-DD.N`` as a sortable (date, revision) pair."""
    day, _, revision = version.partition(".")
    return day, int(revision)


def test_the_rights_manifest_names_the_sdk_records() -> None:
    """The generic rights component names the SDK records since manifest 2026-11-26.1."""
    assert "sdk_white_label_suite_records" in COMPONENT_BY_ID["CMP-GENERIC"].families
    assert _manifest_order(MANIFEST_VERSION) >= _manifest_order("2026-11-26.1")
