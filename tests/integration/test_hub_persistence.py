# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Hub Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/hub`` surface.

The point of Tier 4.1 wiring: partners and webhooks written through the HTTP
routes must land in the ORM ``GenericStore`` (engine ``"hub"``) and be served
back by a *different* ``IntegrationHub`` instance on a *different* session
bound to the same database — the situation after a process restart. The
former module-global in-memory suite lost everything. Also pins the API-key
store: O(1) validation survives a restart, and the key entity is addressed by the
key's public id and holds a keyed digest, never the key or its secret part.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.hub.integrations import IntegrationHub
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Reset the actual relational store and grant only the fixture operator identities."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "operator-hub")
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_partner_written_via_http_is_served_by_a_fresh_suite_instance(self) -> None:
        client = _as("operator-hub")
        created = client.post(
            "/api/v1/hub/partners",
            json={"name": "Acme", "tier": "basic", "contact_email": "a@acme.example"},
        )
        assert created.status_code == 200
        body = created.json()

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            fresh = IntegrationHub(db=fresh_db)
            # The registration response alone carries the key; no read returns it.
            assert fresh.get_partner(body["partner_id"]) == {
                k: v for k, v in body.items() if k != "api_key"
            }
            assert [p["partner_id"] for p in fresh.list_partners()] == [body["partner_id"]]

    def test_tier_update_persists_across_instances(self) -> None:
        client = _as("operator-hub")
        pid = client.post("/api/v1/hub/partners", json={"name": "P"}).json()["partner_id"]
        assert client.patch(f"/api/v1/hub/partners/{pid}/tier?tier=strategic").status_code == 200

        with _TestSession() as fresh_db:
            revived = IntegrationHub(db=fresh_db).get_partner(pid)
        assert revived is not None
        assert revived["tier"] == "strategic"
        assert revived["rate_limit"] == 1000000

    def test_webhook_and_roster_round_trip_through_the_database(self) -> None:
        client = _as("operator-hub")
        pid = client.post("/api/v1/hub/partners", json={"name": "P"}).json()["partner_id"]
        wh = client.post(
            "/api/v1/hub/webhooks",
            json={"partner_id": pid, "url": "https://x.example/h", "events": ["session.end"]},
        ).json()

        with _TestSession() as fresh_db:
            fresh = IntegrationHub(db=fresh_db)
            assert fresh.list_webhooks(pid) == [wh]
            partner = fresh.get_partner(pid)
            assert partner is not None
            assert partner["webhooks"] == [wh["webhook_id"]]

        # And back out through HTTP on the same shared state.
        assert client.get(f"/api/v1/hub/webhooks/{pid}").json()["webhooks"] == [wh]

    def test_webhook_deletion_persists_across_instances(self) -> None:
        client = _as("operator-hub")
        pid = client.post("/api/v1/hub/partners", json={"name": "P"}).json()["partner_id"]
        wid = client.post(
            "/api/v1/hub/webhooks",
            json={"partner_id": pid, "url": "https://x.example/h", "events": []},
        ).json()["webhook_id"]
        assert client.delete(f"/api/v1/hub/webhooks/{wid}").json() == {"deleted": True}

        with _TestSession() as fresh_db:
            fresh = IntegrationHub(db=fresh_db)
            assert fresh.list_webhooks(pid) == []
            partner = fresh.get_partner(pid)
            assert partner is not None
            assert partner["webhooks"] == []

    def test_api_key_validation_survives_a_restart(self) -> None:
        client = _as("operator-hub")
        body = client.post("/api/v1/hub/partners", json={"name": "P"}).json()

        with _TestSession() as fresh_db:
            partner = IntegrationHub(db=fresh_db).validate_api_key(body["api_key"])
        assert partner is not None
        assert partner.partner_id == body["partner_id"]

    def test_api_key_entity_carries_the_id_and_a_keyed_digest_not_the_key(self) -> None:
        client = _as("operator-hub")
        body = client.post("/api/v1/hub/partners", json={"name": "P"}).json()
        api_key, key_id = body["api_key"], body["api_key_id"]

        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(GenericStore.engine == "hub", GenericStore.entity_type == "partner_key")
                .one()
            )
            assert row.entity_id == key_id
            assert api_key not in row.data_json and api_key[18:] not in row.data_json
            assert len(json.loads(row.data_json)["digest"]) == 64
            assert not db.query(GenericStore).filter(GenericStore.entity_type == "api_key").count()
