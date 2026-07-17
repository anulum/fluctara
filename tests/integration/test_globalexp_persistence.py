# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Global Expansion Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/globalexp`` surface.

The point of Tier 4.1 wiring: the operational global-expansion records — a data-
residency policy, a regional partner (and its certification), a regulatory
document, a regional deployment (and its activation) — written through the HTTP
routes must land in the ORM ``GenericStore`` (engine ``"globalexp"``) and be
served back by a *different* ``GlobalExpansionSuite`` instance on a *different*
session bound to the same database — the situation after a process restart. The
former module-global in-memory suite lost everything on restart.

These are platform-wide administrative records, not per-user data, so the store's
``user_id`` column stays ``NULL`` (any authenticated caller shares them); the
region and framework catalogues are static metadata and are not persisted.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.globalexp.suite import GlobalExpansionSuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/globalexp"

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
    # Both callers used here (``gx-admin`` writer, ``gx-other`` reader) hold the
    # operator role — the operational-record routes are operator-gated, and the
    # cross-caller sharing they assert still holds among operators.
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "gx-admin,gx-other")
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('gx-admin', _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_residency_policy_survives_a_restart(self) -> None:
        cm = _client()
        pid = cm.post(f"{_BASE}/residency", json={"region": "eu_west", "tier": "regional"}).json()[
            "policy_id"
        ]

        with _TestSession() as fresh_db:
            revived = GlobalExpansionSuite(db=fresh_db).get_residency_policy(pid)
        assert revived is not None
        assert revived["region"] == "eu_west"
        assert revived["tier"] == "regional"
        assert revived["storage_location"] == "eu_west-primary"

    def test_partner_and_certification_survive_a_restart(self) -> None:
        cm = _client()
        pid = cm.post(f"{_BASE}/partners", json={"region": "na_east", "name": "PartnerCo"}).json()[
            "partner_id"
        ]
        cm.post(f"{_BASE}/partners/{pid}/certify")

        with _TestSession() as fresh_db:
            revived = GlobalExpansionSuite(db=fresh_db).get_partner(pid)
        assert revived is not None
        assert revived["name"] == "PartnerCo"
        assert revived["certified"] is True
        assert revived["certification_date"] is not None

    def test_document_survives_a_restart(self) -> None:
        cm = _client()
        did = cm.post(
            f"{_BASE}/documents",
            json={"region": "uk", "doc_type": "dpa", "title": "UK DPA", "version": "2.0"},
        ).json()["doc_id"]

        with _TestSession() as fresh_db:
            revived = GlobalExpansionSuite(db=fresh_db).get_document(did)
        assert revived is not None
        assert revived["doc_type"] == "dpa"
        assert revived["version"] == "2.0"
        assert revived["effective_date"]  # defaulted to today, persisted

    def test_deployment_and_activation_survive_a_restart(self) -> None:
        cm = _client()
        did = cm.post(
            f"{_BASE}/deployments", json={"region": "eu_west", "version": "1.0.0"}
        ).json()["deployment_id"]
        cm.post(f"{_BASE}/deployments/{did}/activate")

        with _TestSession() as fresh_db:
            revived = GlobalExpansionSuite(db=fresh_db).get_deployment(did)
        assert revived is not None
        assert revived["status"] == "active"
        assert revived["deployed_at"] is not None
        assert revived["endpoint"] == "https://eu_west.fluctara.io"

    def test_listing_survives_a_restart_with_region_filter(self) -> None:
        cm = _client()
        cm.post(f"{_BASE}/residency", json={"region": "eu_west"})
        cm.post(f"{_BASE}/residency", json={"region": "uk"})
        cm.post(f"{_BASE}/residency", json={"region": "eu_west"})

        with _TestSession() as fresh_db:
            suite = GlobalExpansionSuite(db=fresh_db)
            assert len(suite.list_residency_policies()) == 3
            assert len(suite.list_residency_policies(region="eu_west")) == 2

    def test_records_are_not_owner_scoped(self) -> None:
        """Global-expansion records are platform-wide: the store column is NULL."""
        cm = _client()
        pid = cm.post(f"{_BASE}/partners", json={"region": "uk", "name": "Shared"}).json()[
            "partner_id"
        ]
        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "globalexp",
                    GenericStore.entity_type == "partner",
                    GenericStore.entity_id == pid,
                )
                .one()
            )
            assert row.user_id is None
        # A different authenticated caller sees the same shared record.
        other = TestClient(_app)
        other.headers["Authorization"] = f"Bearer {create_token('gx-other', _AUTH_SECRET)}"
        assert other.get(f"{_BASE}/partners/{pid}").json()["name"] == "Shared"
