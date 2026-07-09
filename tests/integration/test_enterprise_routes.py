# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise & Telehealth Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/enterprise`` route module.

Drives the real enterprise HTTP surface through ``TestClient`` (no mocks): the
ORM-backed organisation create/read, the static EHR-system catalogue and HIPAA
checklist, the fake PHI export bundle, and every reachable 4xx branch, plus the
auth contract (the router carries a blanket ``Depends`` auth dependency, so no
token -> 401).

**Split-brain pin (queued capstone, NOT rebuilt here).** Organisations are
created through the ORM engine (``_engine``) but providers, telehealth sessions,
EHR connections and org analytics run on a *separate* in-memory engine
(``_get_inmem``) whose org store is never populated through the API. So through
the real surface a provider/session/EHR/analytics op for an API-created org is
unreachable and always 4xx — pinned here as the CURRENT contract. The success /
403 arcs of those in-memory routes and the mock-PHI export are the
``enterprise.py`` split-brain + mock-PHI-export capstone in the E2E ledger; this
dissolution unit only pins reachable behaviour and does not attempt the rebuild.
Its honest standalone ceiling is therefore below the usual gate — an
architecture artefact, not a lowered test bar (see the compliance ledger).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.enterprise as ent_module
from fluctara.db.deps import get_db
from fluctara.db.models import Base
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
def _fresh_state() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    ent_module._inmem = None
    yield


@pytest.fixture
def app() -> FastAPI:
    return _app


def _as(app: FastAPI, uid: str = "ent-admin") -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


class TestOrganisation:
    def test_create_and_read_organisation(self, app: FastAPI) -> None:
        admin = _as(app, "admin-1")
        r = admin.post(
            "/api/v1/enterprise/organization",
            json={"name": "Clinic One", "admin_email": "admin@clinic.example", "seats": 25},
        )
        assert r.status_code == 200
        org = r.json()
        assert len(org["org_id"]) == 16
        assert org["name"] == "Clinic One"
        # Current contract: admin_id is taken from the client-supplied admin_email
        # body field, NOT the bearer token — an identity-binding gap folded into
        # the enterprise capstone (logged in the compliance ledger).
        assert org["admin_id"] == "admin@clinic.example"
        got = admin.get(f"/api/v1/enterprise/organization/{org['org_id']}")
        assert got.status_code == 200
        assert got.json() == org

    def test_missing_organisation_is_404(self, app: FastAPI) -> None:
        assert _as(app).get("/api/v1/enterprise/organization/nope").status_code == 404


class TestEhrCatalogueAndExport:
    def test_ehr_systems_catalogue_is_exact(self, app: FastAPI) -> None:
        systems = {
            s["system"]: s for s in _as(app).get("/api/v1/enterprise/ehr/systems").json()["systems"]
        }
        assert set(systems) == {"epic", "cerner", "allscripts", "athenahealth"}
        assert systems["epic"]["fhir_version"] == "R4"
        assert "patient" in systems["epic"]["capabilities"]
        assert systems["allscripts"]["fhir_version"] == "STU3"

    def test_export_bundle_shape_and_format_guard(self, app: FastAPI) -> None:
        # NOTE: the export returns synthetic bundle metadata (resource_count 42,
        # a fabricated download_url) — the mock-PHI-export capstone; pinned as-is.
        admin = _as(app)
        r = admin.post(
            "/api/v1/enterprise/ehr/export",
            json={"patient_id": "p1", "date_start": "2026-01-01", "date_end": "2026-02-01"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["patient_id"] == "p1"
        assert body["format"] == "fhir"
        assert body["resource_count"] == 42
        assert body["date_range"] == {"start": "2026-01-01", "end": "2026-02-01"}
        assert len(body["bundle_id"]) == 16
        bad = admin.post(
            "/api/v1/enterprise/ehr/export",
            json={
                "patient_id": "p1",
                "date_start": "2026-01-01",
                "date_end": "2026-02-01",
                "format": "xlsx",
            },
        )
        assert bad.status_code == 400


class TestHipaaChecklist:
    def test_checklist_has_the_four_safeguard_sections(self, app: FastAPI) -> None:
        checklist = _as(app).get("/api/v1/enterprise/hipaa/compliance-checklist").json()
        assert set(checklist) == {"administrative", "physical", "technical", "organizational"}
        assert "Assign Security Officer" in checklist["administrative"]
        assert "Encryption & Decryption" in checklist["technical"]
        assert "Business Associate Agreements" in checklist["organizational"]


class TestSplitBrainCurrentContract:
    """Providers/telehealth/EHR/analytics run on the in-memory engine whose org
    store the API never fills — so every op for an API-created org is 4xx today."""

    def test_provider_and_session_reads_are_404(self, app: FastAPI) -> None:
        admin = _as(app)
        assert admin.get("/api/v1/enterprise/provider/nope").status_code == 404
        assert admin.get("/api/v1/enterprise/telehealth/session/nope").status_code == 404

    def test_create_provider_for_api_org_is_unreachable_404(self, app: FastAPI) -> None:
        admin = _as(app)
        org = admin.post(
            "/api/v1/enterprise/organization",
            json={"name": "C", "admin_email": "a@c.example"},
        ).json()
        # The in-memory engine has never seen this ORM-created org id.
        r = admin.post(
            "/api/v1/enterprise/provider",
            json={"org_id": org["org_id"], "name": "Dr X", "email": "x@c.example"},
        )
        assert r.status_code == 404

    def test_create_telehealth_and_start_for_unknown_provider_are_404(self, app: FastAPI) -> None:
        admin = _as(app)
        r = admin.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": "nope", "patient_id": "p1"},
        )
        assert r.status_code == 404
        assert admin.post("/api/v1/enterprise/telehealth/session/nope/start").status_code == 404

    def test_connect_ehr_for_unknown_org_is_400(self, app: FastAPI) -> None:
        admin = _as(app)
        r = admin.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": "nope",
                "ehr_system": "epic",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://fhir.example",
            },
        )
        assert r.status_code == 400

    def test_org_analytics_for_unknown_org_is_404(self, app: FastAPI) -> None:
        assert _as(app).get("/api/v1/enterprise/analytics/dashboard/nope").status_code == 404


class TestAuthContract:
    def test_no_token_is_rejected(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/enterprise/ehr/systems").status_code == 401
        assert anon.get("/api/v1/enterprise/hipaa/compliance-checklist").status_code == 401
        assert (
            anon.post(
                "/api/v1/enterprise/organization",
                json={"name": "X", "admin_email": "a@x.example"},
            ).status_code
            == 401
        )
