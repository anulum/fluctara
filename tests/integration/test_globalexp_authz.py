# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Globalexp Operator Authorisation Tests
"""Operator-role gate on the /api/v1/globalexp/* operational records.

The residency policies, regional partners, regulatory documents and deployment
records are tenant-global OPERATOR configuration shared across all callers
(``GenericStore.user_id`` is ``None``), so an authenticated non-operator caller
must be refused (broken-function-level-authorisation control). The static
region and compliance-framework catalogues are reference metadata and stay open
to any authenticated caller. These tests pin both halves and the 401-anonymous
gate on the operational routes.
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
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _Session()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Only ``gx-op`` is an operator; ``gx-civ`` is an authenticated non-operator.
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "gx-op")
    Base.metadata.drop_all(bind=_engine)
    Base.metadata.create_all(bind=_engine)
    yield


def _client(uid: str | None) -> TestClient:
    c = TestClient(_app)
    if uid is not None:
        c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


# Every operational-record route (residency / partners / documents / deployments).
# POST/PUT bodies are sent empty: the operator gate refuses before body validation.
OPERATOR_ROUTES = [
    ("post", "/api/v1/globalexp/residency"),
    ("get", "/api/v1/globalexp/residency"),
    ("get", "/api/v1/globalexp/residency/pol_x"),
    ("post", "/api/v1/globalexp/partners"),
    ("get", "/api/v1/globalexp/partners"),
    ("get", "/api/v1/globalexp/partners/prt_x"),
    ("post", "/api/v1/globalexp/partners/prt_x/certify"),
    ("post", "/api/v1/globalexp/documents"),
    ("get", "/api/v1/globalexp/documents"),
    ("get", "/api/v1/globalexp/documents/doc_x"),
    ("post", "/api/v1/globalexp/deployments"),
    ("get", "/api/v1/globalexp/deployments"),
    ("get", "/api/v1/globalexp/deployments/dep_x"),
    ("post", "/api/v1/globalexp/deployments/dep_x/activate"),
]

CATALOGUE_ROUTES = [
    "/api/v1/globalexp/regions",
    "/api/v1/globalexp/frameworks",
]


class TestOperationalRecordsRequireOperator:
    @pytest.mark.parametrize(("method", "path"), OPERATOR_ROUTES)
    def test_authenticated_non_operator_is_403(self, method: str, path: str) -> None:
        client = _client("gx-civ")
        resp = client.post(path, json={}) if method == "post" else client.get(path)
        assert resp.status_code == 403
        assert resp.json()["detail"] == "Operator role required"

    @pytest.mark.parametrize(("method", "path"), OPERATOR_ROUTES)
    def test_anonymous_is_401(self, method: str, path: str) -> None:
        client = _client(None)
        resp = client.post(path, json={}) if method == "post" else client.get(path)
        assert resp.status_code == 401

    def test_operator_passes_the_gate(self) -> None:
        # An operator reaches the handler (empty store → empty list, not 403).
        resp = _client("gx-op").get("/api/v1/globalexp/residency")
        assert resp.status_code == 200
        assert resp.json() == {"policies": []}


class TestCatalogueStaysOpen:
    @pytest.mark.parametrize("path", CATALOGUE_ROUTES)
    def test_non_operator_reads_catalogue(self, path: str) -> None:
        # Reference metadata is readable by any authenticated caller.
        assert _client("gx-civ").get(path).status_code == 200

    @pytest.mark.parametrize("path", CATALOGUE_ROUTES)
    def test_anonymous_catalogue_is_401(self, path: str) -> None:
        assert _client(None).get(path).status_code == 401
