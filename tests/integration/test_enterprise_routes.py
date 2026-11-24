# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise & Telehealth Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/enterprise`` route module.

Drives the real enterprise HTTP surface through ``TestClient`` (no mocks). The
split brain is dissolved: organisations, providers, telehealth sessions, EHR
connections and org analytics all run on one persistent, owner-scoped engine
(``ORMEnterpriseSuiteStore``), so an API-created org's provider/session/EHR/
analytics operations are reachable, the HIPAA-BAA ``403`` gate fires, and each
object is confined to the account that created its organisation. These tests
exercise the full success arcs, the reachable ``403``/``400`` branches, cross-
tenant isolation, the static EHR/HIPAA catalogues, the synthetic PHI export
bundle, and the auth contract (blanket router ``Depends`` -> no token 401).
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
from fluctara.db.models import AuditEntry, Base, GenericStore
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
            json={
                "name": "Clinic One",
                "admin_email": "admin@clinic.example",
                "hipaa_baa_signed": True,
                "seats": 25,
            },
        )
        assert r.status_code == 200
        org = r.json()
        assert len(org["org_id"]) == 16
        assert org["name"] == "Clinic One"
        # admin_email is attribution metadata carried in the payload; the owner
        # is the bearer token (the identity-binding fix — enforced by scoping).
        assert org["admin_email"] == "admin@clinic.example"
        assert org["hipaa_baa_signed"] is True
        assert org["seats"] == 25
        # A BAA-signed org gets the BAA feature set.
        assert "ehr_integration" in org["features"]
        got = admin.get(f"/api/v1/enterprise/organization/{org['org_id']}")
        assert got.status_code == 200
        assert got.json() == org

    def test_org_without_baa_has_only_base_features(self, app: FastAPI) -> None:
        org = (
            _as(app)
            .post(
                "/api/v1/enterprise/organization",
                json={"name": "Lab", "admin_email": "a@lab.example"},
            )
            .json()
        )
        assert org["hipaa_baa_signed"] is False
        assert "ehr_integration" not in org["features"]
        assert "telehealth" in org["features"]

    def test_missing_organisation_is_404(self, app: FastAPI) -> None:
        assert _as(app).get("/api/v1/enterprise/organization/nope").status_code == 404

    def test_org_is_owner_scoped(self, app: FastAPI) -> None:
        owner = _as(app, "owner-1")
        org_id = owner.post(
            "/api/v1/enterprise/organization",
            json={"name": "Private", "admin_email": "a@p.example"},
        ).json()["org_id"]
        # A different caller cannot read it — foreign is indistinguishable from missing.
        attacker = _as(app, "attacker-1")
        assert attacker.get(f"/api/v1/enterprise/organization/{org_id}").status_code == 404
        assert owner.get(f"/api/v1/enterprise/organization/{org_id}").status_code == 200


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
        # NOTE: the export returns an honestly-labelled synthetic bundle
        # (data_source="synthetic", no download endpoint) — no real PHI store.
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
        assert body["data_source"] == "synthetic"
        assert body["download_url"] is None
        assert "Synthetic" in body["note"]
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
        assert (bad.status_code, bad.json()) == (
            400,
            {"detail": "Format must be one of: ccda, fhir, hl7"},
        )


class TestHipaaChecklist:
    def test_checklist_has_the_four_safeguard_sections(self, app: FastAPI) -> None:
        checklist = _as(app).get("/api/v1/enterprise/hipaa/compliance-checklist").json()
        assert set(checklist) == {"administrative", "physical", "technical", "organizational"}
        assert "Assign Security Officer" in checklist["administrative"]
        assert "Encryption & Decryption" in checklist["technical"]
        assert "Business Associate Agreements" in checklist["organizational"]


def _make_org(client: TestClient, *, baa: bool = False) -> str:
    value: str = client.post(
        "/api/v1/enterprise/organization",
        json={"name": "C", "admin_email": "a@c.example", "hipaa_baa_signed": baa},
    ).json()["org_id"]
    return value


def _make_provider(client: TestClient, org_id: str) -> str:
    value: str = client.post(
        "/api/v1/enterprise/provider",
        json={"org_id": org_id, "name": "Dr X", "email": "x@c.example"},
    ).json()["provider_id"]
    return value


class TestUnifiedSuiteHappyPath:
    """The whole stateful suite now runs on one persistent, owner-scoped engine,
    so an API-created org's provider/session/EHR/analytics arcs are reachable."""

    def test_provider_lifecycle_for_api_org(self, app: FastAPI) -> None:
        admin = _as(app)
        org_id = _make_org(admin)
        r = admin.post(
            "/api/v1/enterprise/provider",
            json={"org_id": org_id, "name": "Dr X", "email": "x@c.example", "npi_number": "NPI1"},
        )
        assert r.status_code == 200
        pid = r.json()["provider_id"]
        assert r.json()["org_id"] == org_id
        got = admin.get(f"/api/v1/enterprise/provider/{pid}")
        assert got.status_code == 200
        assert got.json()["npi_number"] == "NPI1"

    def test_telehealth_session_lifecycle(self, app: FastAPI) -> None:
        admin = _as(app)
        pid = _make_provider(admin, _make_org(admin))
        sched = "2026-12-01T15:00:00+00:00"
        created = admin.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": pid, "patient_id": "p1", "scheduled_time": sched},
        )
        dup = admin.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": pid, "patient_id": "p1", "scheduled_time": sched},
        )
        assert created.status_code == 200
        assert dup.status_code == 200
        sid = created.json()["session_id"]
        assert created.json()["status"] == "scheduled"
        assert created.json()["video_room_url"].startswith("https://telehealth.fluctara.io/room/")
        assert created.json()["video_room_url"] != dup.json()["video_room_url"]
        started = admin.post(f"/api/v1/enterprise/telehealth/session/{sid}/start")
        assert started.status_code == 200
        assert started.json()["status"] == "active"
        assert started.json()["started_at"] is not None
        assert (
            admin.get(f"/api/v1/enterprise/telehealth/session/{sid}").json()["status"] == "active"
        )

    def test_connect_ehr_succeeds_on_baa_org(self, app: FastAPI) -> None:
        admin = _as(app)
        org_id = _make_org(admin, baa=True)
        r = admin.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": org_id,
                "ehr_system": "epic",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://fhir.example",
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == "connected"
        assert "patient" in r.json()["capabilities"]

    def test_analytics_reflects_providers_and_sessions(self, app: FastAPI) -> None:
        admin = _as(app)
        org_id = _make_org(admin, baa=True)
        pid = _make_provider(admin, org_id)
        sid = admin.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": pid, "patient_id": "p1"},
        ).json()["session_id"]
        admin.post(f"/api/v1/enterprise/telehealth/session/{sid}/start")
        dash = admin.get(f"/api/v1/enterprise/analytics/dashboard/{org_id}").json()
        assert dash["total_providers"] == 1
        assert dash["total_sessions"] == 1
        assert dash["active_sessions"] == 1
        assert dash["seats_used"] == 1
        assert dash["hipaa_compliant"] is True


class TestUnifiedSuiteGuardsAndScoping:
    def test_missing_provider_and_session_reads_are_404(self, app: FastAPI) -> None:
        admin = _as(app)
        assert admin.get("/api/v1/enterprise/provider/nope").status_code == 404
        assert admin.get("/api/v1/enterprise/telehealth/session/nope").status_code == 404

    def test_create_provider_for_unknown_org_is_404(self, app: FastAPI) -> None:
        r = _as(app).post(
            "/api/v1/enterprise/provider",
            json={"org_id": "nope", "name": "Dr X", "email": "x@c.example"},
        )
        assert (r.status_code, r.json()) == (404, {"detail": "Organization nope not found"})

    def test_create_provider_for_foreign_org_is_404(self, app: FastAPI) -> None:
        org_id = _make_org(_as(app, "owner-2"))
        # The attacker owns no such org — a foreign org id is unreachable.
        r = _as(app, "attacker-2").post(
            "/api/v1/enterprise/provider",
            json={"org_id": org_id, "name": "Dr X", "email": "x@c.example"},
        )
        assert (r.status_code, r.json()) == (404, {"detail": f"Organization {org_id} not found"})

    def test_telehealth_for_unknown_provider_and_start_are_404(self, app: FastAPI) -> None:
        admin = _as(app)
        unknown_provider = admin.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": "nope", "patient_id": "p1"},
        )
        assert (unknown_provider.status_code, unknown_provider.json()) == (
            404,
            {"detail": "Provider nope not found"},
        )
        unknown_session = admin.post("/api/v1/enterprise/telehealth/session/nope/start")
        assert (unknown_session.status_code, unknown_session.json()) == (
            404,
            {"detail": "Session nope not found"},
        )

    def test_connect_ehr_unknown_org_is_400(self, app: FastAPI) -> None:
        r = _as(app).post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": "nope",
                "ehr_system": "epic",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://fhir.example",
            },
        )
        assert (r.status_code, r.json()) == (400, {"detail": "Organization nope not found"})

    def test_connect_ehr_without_baa_is_403(self, app: FastAPI) -> None:
        # The reachable HIPAA-BAA gate: a non-BAA org is refused with 403.
        admin = _as(app)
        org_id = _make_org(admin, baa=False)
        r = admin.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": org_id,
                "ehr_system": "epic",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://fhir.example",
            },
        )
        assert (r.status_code, r.json()) == (
            403,
            {"detail": "HIPAA BAA required for EHR integration"},
        )

    def test_connect_ehr_unsupported_system_on_baa_org_is_400(self, app: FastAPI) -> None:
        admin = _as(app)
        org_id = _make_org(admin, baa=True)
        r = admin.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": org_id,
                "ehr_system": "bogus_ehr",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://fhir.example",
            },
        )
        assert (r.status_code, r.json()) == (
            400,
            {"detail": "Unsupported EHR system; supported: epic, cerner, allscripts, athenahealth"},
        )

    def test_org_analytics_for_unknown_org_is_404(self, app: FastAPI) -> None:
        r = _as(app).get("/api/v1/enterprise/analytics/dashboard/nope")
        assert (r.status_code, r.json()) == (404, {"detail": "Organization nope not found"})

    def test_provider_is_owner_scoped(self, app: FastAPI) -> None:
        owner = _as(app, "owner-3")
        pid = _make_provider(owner, _make_org(owner))
        assert _as(app, "attacker-3").get(f"/api/v1/enterprise/provider/{pid}").status_code == 404
        assert owner.get(f"/api/v1/enterprise/provider/{pid}").status_code == 200


def _raw_data_json(entity_type: str, entity_id: str) -> str:
    db = _TestSession()
    try:
        row = (
            db.query(GenericStore)
            .filter(
                GenericStore.engine == "enterprise_suite",
                GenericStore.entity_type == entity_type,
                GenericStore.entity_id == entity_id,
            )
            .first()
        )
        assert row is not None
        return row.data_json
    finally:
        db.close()


def _audit_actions() -> set[str]:
    db = _TestSession()
    try:
        return {r.action for r in db.query(AuditEntry).all()}
    finally:
        db.close()


class TestPersistenceSealingAudit:
    def test_telehealth_phi_sealed_at_rest_when_key_configured(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        admin = _as(app)
        pid = _make_provider(admin, _make_org(admin))
        sid = admin.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": pid, "patient_id": "SENSITIVE-PATIENT-9"},
        ).json()["session_id"]
        raw = _raw_data_json("telehealth_session", sid)
        assert raw.startswith("phi1:")
        assert "SENSITIVE-PATIENT-9" not in raw
        # Wire read still resolves the patient id.
        body = admin.get(f"/api/v1/enterprise/telehealth/session/{sid}").json()
        assert body["patient_id"] == "SENSITIVE-PATIENT-9"

    def test_plaintext_at_rest_without_key(self, app: FastAPI) -> None:
        admin = _as(app)
        org_id = _make_org(admin)
        raw = _raw_data_json("organization", org_id)
        assert not raw.startswith("phi1:")

    def test_audit_written_on_enterprise_writes(self, app: FastAPI) -> None:
        admin = _as(app)
        org_id = _make_org(admin, baa=True)
        pid = _make_provider(admin, org_id)
        sid = admin.post(
            "/api/v1/enterprise/telehealth/session",
            json={"provider_id": pid, "patient_id": "p1"},
        ).json()["session_id"]
        admin.post(f"/api/v1/enterprise/telehealth/session/{sid}/start")
        admin.post(
            "/api/v1/enterprise/ehr/connect",
            json={
                "org_id": org_id,
                "ehr_system": "epic",
                "client_id": "c",
                "client_secret": "s",
                "fhir_endpoint": "https://fhir.example",
            },
        )
        assert {
            "enterprise.org.create",
            "enterprise.provider.create",
            "enterprise.telehealth.create",
            "enterprise.telehealth.start",
            "enterprise.ehr.connect",
        } <= _audit_actions()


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
