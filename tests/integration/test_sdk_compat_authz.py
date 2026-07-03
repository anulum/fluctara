# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — White-label SDK Compat Authorisation Tests
"""Two-token authorisation tests for the /api/v3/sdk/* white-label SDK.

These reproduce the cross-tenant BOLA/IDOR defect and prove its closure:
the module-global org / license / clinician / patient stores had no owner
concept, so any authenticated caller could read another tenant's PHI and
licence secrets, enumerate its clinicians, and upgrade / suspend / tamper
with its resources by id. The organisation is now the tenant root (its
owner is the registering account, tracked in ``_org_owner``); every child
resource is owned transitively through its ``organization_id``, and every
route returns an indistinguishable 404 for a resource the caller does not
own. ``/licenses/validate`` stays a pure capability check (the api_key +
api_secret pair is the credential).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.sdkcompat as sdk_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Header-less: every request carries its own bearer so we can wield two
    # distinct tenant identities against the surface.
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    sdk_module._organizations.clear()
    sdk_module._branding.clear()
    sdk_module._licenses.clear()
    sdk_module._clinicians.clear()
    sdk_module._patients.clear()
    sdk_module._org_owner.clear()


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


ALICE = _auth("alice-real-id")
MALLORY = _auth("mallory-real-id")


def _build_tenant(
    client: TestClient, headers: dict[str, str], *, tier: str = "professional"
) -> dict[str, Any]:
    """Register a full tenant (org, license, clinician, patient) under ``headers``."""
    org = client.post(
        "/api/v3/sdk/organizations",
        json={"name": "Acme Health", "type": "clinic", "contact_email": "ops@acme.test"},
        headers=headers,
    ).json()
    oid = org["organization_id"]
    lic = client.post(
        "/api/v3/sdk/licenses",
        json={"organization_id": oid, "tier": tier},
        headers=headers,
    ).json()
    cln = client.post(
        f"/api/v3/sdk/organizations/{oid}/clinicians",
        json={
            "name": "Dr Alice",
            "email": "dr@acme.test",
            "npi": "1234567890",
            "license_number": "MD-999",
        },
        headers=headers,
    ).json()
    pat = client.post(
        f"/api/v3/sdk/organizations/{oid}/patients",
        json={
            "clinician_id": cln["clinician_id"],
            "external_id": "MRN-001",
            "demographics": {"dob": "1980-01-01"},
            "conditions": ["insomnia"],
        },
        headers=headers,
    ).json()
    return {
        "org_id": oid,
        "license_id": lic["license_id"],
        "api_key": lic["api_key"],
        "api_secret": lic["api_secret"],
        "clinician_id": cln["clinician_id"],
        "patient_id": pat["patient_id"],
    }


class TestOrganisationIsolation:
    def test_foreign_cannot_read_org(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(f"/api/v3/sdk/organizations/{t['org_id']}", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_update_branding(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.put(
            f"/api/v3/sdk/organizations/{t['org_id']}/branding",
            json={"organization_name": "Hijacked", "theme_mode": "dark"},
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert t["org_id"] not in sdk_module._branding

    def test_org_get_never_leaks_owner(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        body = client.get(f"/api/v3/sdk/organizations/{t['org_id']}", headers=ALICE).json()
        assert "owner" not in body


class TestLicenceIsolation:
    def test_foreign_cannot_read_license(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(f"/api/v3/sdk/licenses/{t['license_id']}", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_upgrade_license(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE, tier="basic")
        r = client.post(
            f"/api/v3/sdk/licenses/{t['license_id']}/upgrade?new_tier=unlimited",
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert sdk_module._licenses[t["license_id"]]["tier"] == "basic"

    def test_foreign_cannot_suspend_license(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.post(
            f"/api/v3/sdk/licenses/{t['license_id']}/suspend?reason=pwned",
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert sdk_module._licenses[t["license_id"]]["status"] == "active"

    def test_foreign_cannot_read_analytics(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(f"/api/v3/sdk/licenses/{t['license_id']}/analytics", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_read_widget_config(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(
            f"/api/v3/sdk/licenses/{t['license_id']}/widgets/audio_player", headers=MALLORY
        )
        assert r.status_code == 404

    def test_foreign_cannot_generate_embed(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.post(
            f"/api/v3/sdk/licenses/{t['license_id']}/embed",
            json={"widget_type": "audio_player"},
            headers=MALLORY,
        )
        assert r.status_code == 404

    def test_foreign_cannot_read_docs(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(f"/api/v3/sdk/licenses/{t['license_id']}/docs", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_list_protocols_for_license(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(
            "/api/v3/sdk/protocols", params={"license_id": t["license_id"]}, headers=MALLORY
        )
        assert r.status_code == 404

    def test_license_get_never_leaks_owner(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        body = client.get(f"/api/v3/sdk/licenses/{t['license_id']}", headers=ALICE).json()
        assert "owner" not in body


class TestClinicianIsolation:
    def test_foreign_cannot_enumerate_org_clinicians(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(f"/api/v3/sdk/organizations/{t['org_id']}/clinicians", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_read_clinician(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(f"/api/v3/sdk/clinicians/{t['clinician_id']}", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_record_clinician_login(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.post(f"/api/v3/sdk/clinicians/{t['clinician_id']}/login", headers=MALLORY)
        assert r.status_code == 404
        assert sdk_module._clinicians[t["clinician_id"]]["last_login_at"] is None

    def test_foreign_clinician_patient_list_is_empty(self, client: TestClient) -> None:
        # Both tenants exist; Mallory querying Alice's clinician must see no
        # patients (owner mismatch), and Alice querying her own clinician sees
        # only hers (Mallory's patient has a different clinician_id).
        alice = _build_tenant(client, ALICE)
        _build_tenant(client, MALLORY)
        foreign = client.get(
            f"/api/v3/sdk/clinicians/{alice['clinician_id']}/patients", headers=MALLORY
        ).json()
        assert foreign == {"count": 0, "patients": []}
        own = client.get(
            f"/api/v3/sdk/clinicians/{alice['clinician_id']}/patients", headers=ALICE
        ).json()
        assert own["count"] == 1

    def test_clinician_get_never_leaks_owner(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        body = client.get(f"/api/v3/sdk/clinicians/{t['clinician_id']}", headers=ALICE).json()
        assert "owner" not in body


class TestPatientIsolation:
    def test_foreign_cannot_read_patient(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.get(f"/api/v3/sdk/patients/{t['patient_id']}", headers=MALLORY)
        assert r.status_code == 404

    def test_foreign_cannot_assign_protocol(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.post(
            f"/api/v3/sdk/patients/{t['patient_id']}/protocols",
            json={"protocol_id": "stress_relief_basic"},
            headers=MALLORY,
        )
        assert r.status_code == 400
        assert sdk_module._patients[t["patient_id"]]["assigned_protocols"] == []

    def test_foreign_cannot_record_session(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        r = client.post(
            f"/api/v3/sdk/patients/{t['patient_id']}/sessions/complete",
            json={"outcome_data": {}},
            headers=MALLORY,
        )
        assert r.status_code == 404
        assert sdk_module._patients[t["patient_id"]]["sessions_completed"] == 0

    def test_patient_get_never_leaks_owner(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        body = client.get(f"/api/v3/sdk/patients/{t['patient_id']}", headers=ALICE).json()
        assert "owner" not in body


class TestStatusScopedToOwner:
    def test_status_counts_only_own_tenant(self, client: TestClient) -> None:
        _build_tenant(client, ALICE)
        _build_tenant(client, MALLORY)
        body = client.get("/api/v3/sdk/status", headers=ALICE).json()
        assert body["total_organizations"] == 1
        assert body["total_licenses"] == 1
        assert body["active_licenses"] == 1
        assert body["total_clinicians"] == 1
        assert body["total_patients"] == 1

    def test_status_active_licenses_excludes_suspended(self, client: TestClient) -> None:
        t = _build_tenant(client, ALICE)
        client.post(f"/api/v3/sdk/licenses/{t['license_id']}/suspend", headers=ALICE)
        body = client.get("/api/v3/sdk/status", headers=ALICE).json()
        assert body["total_licenses"] == 1
        assert body["active_licenses"] == 0


class TestValidateIsCapabilityNotOwnership:
    def test_validate_is_capability_for_any_holder(self, client: TestClient) -> None:
        # By design the api_key + api_secret pair is the capability, so a
        # different caller who legitimately holds them can validate.
        t = _build_tenant(client, ALICE)
        r = client.post(
            "/api/v3/sdk/licenses/validate",
            json={"api_key": t["api_key"], "api_secret": t["api_secret"]},
            headers=MALLORY,
        )
        assert r.status_code == 200
        assert r.json()["valid"] is True
