# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — White-label SDK Authorisation Tests
"""Two-token authorisation tests for the /api/v1/sdk/* white-label surface.

These reproduce the cross-tenant BOLA/IDOR defect and prove its closure: the
SDK suite once held organisations, licences, clinicians, patients, usage
and widgets with no owner concept, so any authenticated caller could — by id —
read and mutate another tenant's organisation, escalate its licence tier,
enumerate and disclose its patients (PHI identifiers), tamper with its
clinicians and protocols, and read an embed code carrying its API key. The
organisation is now the tenant root (its owner is the registering account);
every child resource is owned transitively through its ``org_id`` and returns
an indistinguishable 404 to a foreign caller. ``/validate-key`` stays a pure
capability check (the raw ``sdk_`` secret is the credential).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def sessions(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sessionmaker[Session]]:
    """A database file of this module's own for the persistent SDK store."""
    engine = create_engine(
        sqlite_url_for_path(tmp_path_factory.mktemp("sdk") / "app.db"),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    try:
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def client(sessions: sessionmaker[Session]) -> TestClient:
    # Header-less: every request carries its own bearer so we can wield two
    # distinct tenant identities against the surface.
    app = create_app()

    def _db() -> Iterator[Session]:
        """Yield one session per request on this module's database file."""
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = _db
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_state(sessions: sessionmaker[Session]) -> None:
    with sessions() as db:
        db.execute(delete(GenericStore).where(GenericStore.engine == "sdk_suite"))
        db.commit()


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


ALICE = _auth("alice-real-id")
MALLORY = _auth("mallory-real-id")


def _build(client: TestClient, headers: dict[str, str], *, tier: str = "basic") -> dict[str, Any]:
    """Register a full tenant (org + clinician + patient + widget) under ``headers``."""
    oid = client.post(
        "/api/v1/sdk/organizations",
        json={"name": "Acme Health", "contact_email": "ops@acme.test", "tier": tier},
        headers=headers,
    ).json()["org_id"]
    cid = client.post(
        f"/api/v1/sdk/organizations/{oid}/clinicians",
        json={"name": "Dr. Real", "email": "dr@acme.test", "specialty": "neuro"},
        headers=headers,
    ).json()["clinician_id"]
    pid = client.post(
        f"/api/v1/sdk/organizations/{oid}/patients",
        json={"clinician_id": cid, "identifier": "MRN-SECRET-0007"},
        headers=headers,
    ).json()["patient_id"]
    wid = client.post(
        f"/api/v1/sdk/organizations/{oid}/widgets",
        json={"widget_type": "session_player"},
        headers=headers,
    ).json()["widget_id"]
    api_key = client.get(f"/api/v1/sdk/organizations/{oid}/license", headers=headers).json()[
        "api_key"
    ]
    return {
        "org_id": oid,
        "clinician_id": cid,
        "patient_id": pid,
        "widget_id": wid,
        "api_key": api_key,
    }


class TestOrganizationIsolation:
    def test_foreign_cannot_read_org(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.get(f"/api/v1/sdk/organizations/{t['org_id']}", headers=MALLORY).status_code
            == 404
        )

    def test_foreign_cannot_read_license(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.get(
                f"/api/v1/sdk/organizations/{t['org_id']}/license", headers=MALLORY
            ).status_code
            == 404
        )

    def test_foreign_cannot_rebrand(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.patch(
            f"/api/v1/sdk/organizations/{t['org_id']}/branding",
            json={"branding": {"app_name": "PWNED"}},
            headers=MALLORY,
        )
        assert r.status_code == 404
        org = client.get(f"/api/v1/sdk/organizations/{t['org_id']}", headers=ALICE).json()
        assert org["branding"].get("app_name") != "PWNED"

    def test_foreign_cannot_upgrade_license(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/license/upgrade?tier=unlimited",
            headers=MALLORY,
        )
        assert r.status_code == 404
        lic = client.get(f"/api/v1/sdk/organizations/{t['org_id']}/license", headers=ALICE).json()
        assert lic["tier"] == "basic"

    def test_owner_reads_and_mutates_own_org(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.get(f"/api/v1/sdk/organizations/{t['org_id']}", headers=ALICE).status_code == 200
        )
        assert (
            client.get(
                f"/api/v1/sdk/organizations/{t['org_id']}/license", headers=ALICE
            ).status_code
            == 200
        )
        assert (
            client.patch(
                f"/api/v1/sdk/organizations/{t['org_id']}/branding",
                json={"branding": {"app_name": "Alice Clinic"}},
                headers=ALICE,
            ).status_code
            == 200
        )
        up = client.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/license/upgrade?tier=enterprise",
            headers=ALICE,
        )
        assert up.status_code == 200
        assert up.json()["tier"] == "enterprise"

    def test_missing_org_is_404(self, client: TestClient) -> None:
        # The o-is-None / licence-is-None arcs: a never-registered id.
        assert client.get("/api/v1/sdk/organizations/nope", headers=ALICE).status_code == 404
        assert (
            client.get("/api/v1/sdk/organizations/nope/license", headers=ALICE).status_code == 404
        )


class TestListScopedToOwner:
    def test_list_orgs_returns_only_own(self, client: TestClient) -> None:
        _build(client, ALICE)
        client.post(
            "/api/v1/sdk/organizations",
            json={"name": "Alice Two", "contact_email": "a2@acme.test"},
            headers=ALICE,
        )
        mallory = _build(client, MALLORY)

        alice_orgs = client.get("/api/v1/sdk/organizations", headers=ALICE).json()["organizations"]
        assert len(alice_orgs) == 2
        assert all(o["org_id"] != mallory["org_id"] for o in alice_orgs)

        mallory_orgs = client.get("/api/v1/sdk/organizations", headers=MALLORY).json()[
            "organizations"
        ]
        assert len(mallory_orgs) == 1
        assert mallory_orgs[0]["org_id"] == mallory["org_id"]


class TestClinicianIsolation:
    def test_foreign_cannot_add_clinician(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/clinicians",
            json={"name": "Injected", "email": "x@evil.test"},
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert (
            len(
                client.get(
                    f"/api/v1/sdk/organizations/{t['org_id']}/clinicians", headers=ALICE
                ).json()["clinicians"]
            )
            == 1
        )

    def test_foreign_cannot_list_clinicians(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.get(
                f"/api/v1/sdk/organizations/{t['org_id']}/clinicians", headers=MALLORY
            ).status_code
            == 404
        )

    def test_foreign_cannot_deactivate_clinician(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(f"/api/v1/sdk/clinicians/{t['clinician_id']}/deactivate", headers=MALLORY)
        assert r.status_code == 404
        clinicians = client.get(
            f"/api/v1/sdk/organizations/{t['org_id']}/clinicians", headers=ALICE
        ).json()["clinicians"]
        assert [c["active"] for c in clinicians if c["clinician_id"] == t["clinician_id"]] == [True]

    def test_owner_can_deactivate_own_clinician(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(f"/api/v1/sdk/clinicians/{t['clinician_id']}/deactivate", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["active"] is False

    def test_unknown_clinician_is_404(self, client: TestClient) -> None:
        assert (
            client.post("/api/v1/sdk/clinicians/nope/deactivate", headers=ALICE).status_code == 404
        )

    def test_clinician_limit_returns_400(self, client: TestClient) -> None:
        # A trial licence allows one clinician; the second trips the limit path.
        oid = client.post(
            "/api/v1/sdk/organizations",
            json={"name": "Trial", "contact_email": "t@acme.test", "tier": "trial"},
            headers=ALICE,
        ).json()["org_id"]
        assert (
            client.post(
                f"/api/v1/sdk/organizations/{oid}/clinicians",
                json={"name": "One", "email": "1@acme.test"},
                headers=ALICE,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/sdk/organizations/{oid}/clinicians",
                json={"name": "Two", "email": "2@acme.test"},
                headers=ALICE,
            ).status_code
            == 400
        )


class TestPatientIsolation:
    def test_foreign_cannot_add_patient(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/patients",
            json={"clinician_id": t["clinician_id"], "identifier": "MRN-INJECT"},
            headers=MALLORY,
        )
        assert r.status_code == 404

    def test_foreign_cannot_list_patients_phi(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.get(
                f"/api/v1/sdk/organizations/{t['org_id']}/patients", headers=MALLORY
            ).status_code
            == 404
        )

    def test_foreign_cannot_assign_protocol(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(
            f"/api/v1/sdk/patients/{t['patient_id']}/assign-protocol",
            json={"protocol_id": "proto-pain"},
            headers=MALLORY,
        )
        assert r.status_code == 404

    def test_owner_lists_own_phi_and_assigns(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        pts = client.get(f"/api/v1/sdk/organizations/{t['org_id']}/patients", headers=ALICE).json()[
            "patients"
        ]
        assert [p["identifier"] for p in pts] == ["MRN-SECRET-0007"]
        r = client.post(
            f"/api/v1/sdk/patients/{t['patient_id']}/assign-protocol",
            json={"protocol_id": "proto-focus"},
            headers=ALICE,
        )
        assert r.status_code == 200
        assert "proto-focus" in r.json()["protocol_ids"]

    def test_unknown_patient_is_404(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/sdk/patients/nope/assign-protocol",
            json={"protocol_id": "proto-focus"},
            headers=ALICE,
        )
        assert r.status_code == 404

    def test_add_patient_bad_clinician_returns_400(self, client: TestClient) -> None:
        alice = _build(client, ALICE)
        mallory = _build(client, MALLORY)
        # Missing clinician id -> 400
        r = client.post(
            f"/api/v1/sdk/organizations/{alice['org_id']}/patients",
            json={"clinician_id": "bogus", "identifier": "MRN-X"},
            headers=ALICE,
        )
        assert r.status_code == 400
        # Foreign clinician id cannot be bound inside Mallory's org (closes cross-tenant oracle).
        cross = client.post(
            f"/api/v1/sdk/organizations/{mallory['org_id']}/patients",
            json={"clinician_id": alice["clinician_id"], "identifier": "MRN-CROSS"},
            headers=MALLORY,
        )
        assert cross.status_code == 400
        mallory_pts = client.get(
            f"/api/v1/sdk/organizations/{mallory['org_id']}/patients", headers=MALLORY
        ).json()["patients"]
        assert all(p["identifier"] != "MRN-CROSS" for p in mallory_pts)
        # Deactivated clinician in the same org cannot accept further patients.
        deact = client.post(
            f"/api/v1/sdk/clinicians/{alice['clinician_id']}/deactivate", headers=ALICE
        )
        assert deact.status_code == 200
        after_deact = client.post(
            f"/api/v1/sdk/organizations/{alice['org_id']}/patients",
            json={"clinician_id": alice["clinician_id"], "identifier": "MRN-AFTER-DEACT"},
            headers=ALICE,
        )
        assert after_deact.status_code == 400


class TestUsageIsolation:
    def test_foreign_cannot_record_usage(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/usage",
            json={"event_type": "session_start"},
            headers=MALLORY,
        )
        assert r.status_code == 404
        usage = client.get(f"/api/v1/sdk/organizations/{t['org_id']}/usage", headers=ALICE).json()
        assert usage["total_events"] == 0

    def test_foreign_cannot_read_usage_summary(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.get(
                f"/api/v1/sdk/organizations/{t['org_id']}/usage", headers=MALLORY
            ).status_code
            == 404
        )

    def test_owner_records_and_reads_usage(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.post(
                f"/api/v1/sdk/organizations/{t['org_id']}/usage",
                json={"event_type": "session_start"},
                headers=ALICE,
            ).status_code
            == 200
        )
        summary = client.get(f"/api/v1/sdk/organizations/{t['org_id']}/usage", headers=ALICE).json()
        assert summary["total_events"] == 1


class TestWidgetIsolation:
    def test_foreign_cannot_create_widget(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/widgets",
            json={"widget_type": "quick_start"},
            headers=MALLORY,
        )
        assert r.status_code == 404

    def test_foreign_cannot_list_widgets(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.get(
                f"/api/v1/sdk/organizations/{t['org_id']}/widgets", headers=MALLORY
            ).status_code
            == 404
        )

    def test_foreign_cannot_embed_and_leak_api_key(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        r = client.get(f"/api/v1/sdk/widgets/{t['widget_id']}/embed", headers=MALLORY)
        assert r.status_code == 404
        assert t["api_key"] not in r.text

    def test_owner_can_create_list_and_embed(self, client: TestClient) -> None:
        t = _build(client, ALICE)
        assert (
            client.post(
                f"/api/v1/sdk/organizations/{t['org_id']}/widgets",
                json={"widget_type": "quick_start"},
                headers=ALICE,
            ).status_code
            == 200
        )
        assert (
            len(
                client.get(
                    f"/api/v1/sdk/organizations/{t['org_id']}/widgets", headers=ALICE
                ).json()["widgets"]
            )
            == 2
        )
        embed = client.get(f"/api/v1/sdk/widgets/{t['widget_id']}/embed", headers=ALICE)
        assert embed.status_code == 200
        assert t["api_key"] in embed.json()["html"]
        # Caller-controlled widget_type quotes cannot break out into extra HTML attributes.
        injected = client.post(
            f"/api/v1/sdk/organizations/{t['org_id']}/widgets",
            json={"widget_type": 'session_player" data-evil="1'},
            headers=ALICE,
        )
        assert injected.status_code == 200
        wid = injected.json()["widget_id"]
        escaped = client.get(f"/api/v1/sdk/widgets/{wid}/embed", headers=ALICE)
        assert escaped.status_code == 200
        html_out = escaped.json()["html"]
        assert 'data-evil="1"' not in html_out
        assert 'data-type="session_player&quot; data-evil=&quot;1"' in html_out

    def test_unknown_widget_is_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/sdk/widgets/nope/embed", headers=ALICE).status_code == 404


class TestValidateIsCapabilityNotOwnership:
    def test_validate_is_capability_for_any_holder(self, client: TestClient) -> None:
        # The raw sdk_ secret is the capability, so a different caller who
        # legitimately holds it can validate and learn the bound org_id.
        t = _build(client, ALICE)
        r = client.post("/api/v1/sdk/validate-key", json={"api_key": t["api_key"]}, headers=MALLORY)
        assert r.status_code == 200
        body = r.json()
        assert body["valid"] is True
        assert body["org_id"] == t["org_id"]

    def test_validate_rejects_bad_key(self, client: TestClient) -> None:
        _build(client, ALICE)
        for bad_key in ("sdk_bogus", "sdk_é"):
            r = client.post("/api/v1/sdk/validate-key", json={"api_key": bad_key}, headers=MALLORY)
            assert r.status_code == 200
            assert r.json()["valid"] is False


class TestStaticReferenceData:
    def test_widget_types(self, client: TestClient) -> None:
        r = client.get("/api/v1/sdk/widget-types", headers=ALICE)
        assert r.status_code == 200
        assert len(r.json()["types"]) == 8

    def test_list_protocols(self, client: TestClient) -> None:
        r = client.get("/api/v1/sdk/protocols", headers=ALICE)
        assert r.status_code == 200
        assert len(r.json()["protocols"]) == 6

    def test_get_protocol_found(self, client: TestClient) -> None:
        r = client.get("/api/v1/sdk/protocols/proto-focus", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["id"] == "proto-focus"

    def test_get_protocol_missing(self, client: TestClient) -> None:
        assert client.get("/api/v1/sdk/protocols/nope", headers=ALICE).status_code == 404
