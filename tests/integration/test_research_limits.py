# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research listing boundaries
"""Exercise filtered research reads beyond their page sizes on real stored records."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_hex

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.research import router
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.research.orm_store import ORMResearchStore

_ROOT = "/api/v1/research"
_OWNER = "investigator"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    """Mount the production router over a dedicated file-backed database."""
    init_db(sqlite_url_for_path(tmp_path / "records.db"))
    app = FastAPI()
    app.add_middleware(AuthMiddleware, secret=get_auth_secret())
    app.include_router(router)
    with TestClient(app) as caller:
        caller.headers["Authorization"] = f"Bearer {create_token(_OWNER, get_auth_secret())}"
        yield caller


def test_dashboard_and_status(client: TestClient) -> None:
    """Count every owned study while keeping a stable page even on tied timestamps."""
    with get_session() as db:
        store = ORMResearchStore(db)
        old = store.create_study("Earlier", owner_id=_OWNER)
        store.advance_status(old["study_id"], "active", user_id=_OWNER)
        drafts = [store.create_study(str(i), owner_id=_OWNER) for i in range(51)]
        other = store.create_study("Other", owner_id="other")
        store.advance_status(other["study_id"], "active", user_id="other")
        db.query(GenericStore).filter(
            GenericStore.engine == "research", GenericStore.entity_type == "study"
        ).update({GenericStore.created_at: datetime(2026, 1, 1, tzinfo=UTC)})
        db.commit()
        expected = store.get_dashboard(user_id=_OWNER)
    dashboard = client.get(_ROOT + "/dashboard").json()
    assert dashboard == expected
    assert dashboard["total_studies"] == 52
    assert dashboard["studies"] == list(reversed(drafts[-50:]))
    assert client.get(_ROOT + "/studies").json()["studies"] == dashboard["studies"]
    active = client.get(_ROOT + "/studies", params={"status": "active"}).json()["studies"]
    assert [s["study_id"] for s in active] == [old["study_id"]]


def test_roster_and_publications(client: TestClient) -> None:
    """Newer records belonging to a different study cannot crowd out a match."""
    with get_session() as db:
        store = ORMResearchStore(db)
        sid = store.create_study("Target", owner_id=_OWNER)["study_id"]
        other = store.create_study("Later", owner_id=_OWNER)["study_id"]
        person = store.add_participant(sid, "p", owner_id=_OWNER)
        paper = store.create_publication(sid, "Earlier", user_id=_OWNER)
        for i in range(100):
            store.add_participant(other, str(i), owner_id=_OWNER)
        for i in range(200):
            store.create_publication(other, str(i), user_id=_OWNER)
        store.add_participant(sid, "foreign", owner_id="other")
        store.create_publication(sid, "Foreign", user_id="other")
    roster = client.get(f"{_ROOT}/studies/{sid}/participants").json()
    articles = client.get(_ROOT + "/publications", params={"study_id": sid}).json()
    assert roster["participants"] == [person]
    assert articles["publications"] == [paper]
    assert len(client.get(_ROOT + "/publications").json()["publications"]) == 200


def test_metric_across_sealed_batches(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Read a sealed match past 500 other points while respecting owner, study and metric."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", token_hex(32))
    with get_session() as db:
        store = ORMResearchStore(db)
        sid = store.create_study("Signals", owner_id=_OWNER)["study_id"]
        other = store.create_study("Other", owner_id=_OWNER)["study_id"]
        first = store.record_datapoint(sid, "p", "a", 3.0, user_id=_OWNER)
        for i in range(501):
            store.record_datapoint(sid, "p", "b", float(i), user_id=_OWNER)
        store.record_datapoint(other, "p", "a", 4.0, user_id=_OWNER)
        store.record_datapoint(sid, "p", "a", 5.0, user_id="other")
    path = f"{_ROOT}/studies/{sid}/data"
    assert client.get(path, params={"metric": "a"}).json()["data"] == [first]
    page = client.get(path).json()["data"]
    assert [row["value"] for row in page] == list(range(500, 0, -1))
    stats = client.get(f"{_ROOT}/studies/{sid}/statistics").json()
    assert stats["datapoint_count"] == 502


def test_directory_filter(client: TestClient) -> None:
    """Select the institution before capping the shared researcher directory."""
    with get_session() as db:
        store = ORMResearchStore(db)
        member = store.register_researcher("PI", "pi@example.org", "target")
        for i in range(200):
            store.register_researcher(str(i), f"{i}@example.org", "elsewhere")
    path = _ROOT + "/researchers"
    assert client.get(path, params={"institution_id": "target"}).json()["researchers"] == [member]
    assert len(client.get(path).json()["researchers"]) == 200


def test_in_memory_store() -> None:
    """Apply the same ownership, creation order and filtering to the memory backend."""
    store = ORMResearchStore()
    first = store.create_study("First", owner_id=_OWNER)
    store.advance_status(first["study_id"], "active", user_id=_OWNER)
    last = store.create_study("Last", owner_id=_OWNER)
    store.create_study("Private", owner_id="other")
    store.register_researcher("PI", "pi@example.org", "target")
    assert store.list_studies(_OWNER, 1) == [last]
    assert store.list_studies(_OWNER, 1, status="active") == [first]
    assert store.list_studies(_OWNER, 0) == []
    assert len(store.list_studies()) == 3
    assert len(store.list_researchers("target")) == 1
    assert store.list_researchers("absent") == []
    assert store.get_dashboard(_OWNER)["total_studies"] == 2
