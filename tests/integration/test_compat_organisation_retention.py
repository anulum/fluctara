# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tenant and SDK process lifetimes via the public API
"""Exercise organisation limits, child retirement and atomic replacement."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.integration.retention_accounts import LARGE, Account, accounts

_TENANTS = "/api/v3/tenant/tenants"
_TENANT = {"name": "Studio", "contact_email": "studio@example.org", "tier": "professional"}
_SDK = "/api/v3/sdk"
_ORGS = f"{_SDK}/organizations"
_ORG = {"name": "Practice", "contact_email": "practice@example.org", "type": "clinic"}
_CLINICIAN = {"name": "Practitioner", "email": "practitioner@example.org"}


def _organisation(caller: Account) -> tuple[str, str, str, str]:
    """Register an organisation and one of each clinical resource."""
    org = caller.post(_ORGS, _ORG)["organization_id"]
    license_id = caller.post(f"{_SDK}/licenses", {"organization_id": org, "tier": "professional"})[
        "license_id"
    ]
    clinician = caller.post(f"{_ORGS}/{org}/clinicians", _CLINICIAN)["clinician_id"]
    patient = caller.post(f"{_ORGS}/{org}/patients", {"clinician_id": clinician})["patient_id"]
    return org, license_id, clinician, patient


def test_tenant_retirement_frees_domains_and_leaves_a_peer_untouched(client: TestClient) -> None:
    """The oldest tenant departs with its children. A failed creation retires nothing."""
    with accounts(client) as (alice, bob):
        peer = bob.post(_TENANTS, _TENANT)["tenant"]["id"]
        oldest = alice.post(_TENANTS, _TENANT)["tenant"]["id"]
        root = f"{_TENANTS}/{oldest}"
        peer_root = f"{_TENANTS}/{peer}"
        alice.post(f"{root}/members", {"email": "a@example.org", "display_name": "A"})
        domain = {"domain": "office.retention.example"}
        alice.post(f"{root}/domains", domain)
        alice.request("PUT", f"{root}/branding", {"organization_name": "Practice"})
        for _ in range(15):
            alice.post(_TENANTS, _TENANT)
        alice.post(_TENANTS, {**_TENANT, "contact_email": LARGE}, status=422)
        assert alice.get(f"{root}/members")["count"] == 1
        bob.post(f"{peer_root}/domains", domain, status=400)
        alice.post(_TENANTS, _TENANT)
        alice.get(root, status=404)
        bob.post(f"{peer_root}/domains", domain)
        assert bob.post(f"{peer_root}/export")["domains"] == [domain["domain"]]


def test_tenant_changes_validate_both_record_and_audit_before_commit(client: TestClient) -> None:
    """A failed update must not change the status, the previous settings or the audit."""
    with accounts(client) as (alice, _):
        tid = alice.post(_TENANTS, _TENANT)["tenant"]["id"]
        path = f"{_TENANTS}/{tid}"
        expected = {"settings": {"units": "seconds"}}
        alice.request("PUT", f"{path}/settings", expected)
        alice.request("PUT", f"{path}/settings", {"settings": {"unit": LARGE}}, status=422)
        # The mapping fits in 64 KiB, but the audit record with those keys would not.
        alice.request("PUT", f"{path}/settings", {"settings": {"a" * 65_500: 1}}, status=422)
        assert alice.get(f"{path}/settings") == expected
        alice.request("PUT", f"{path}/branding", {"organization_name": LARGE}, status=422)
        alice.request("PUT", path, {"slug": LARGE}, status=422)
        alice.post(f"{path}/suspend", {"reason": LARGE}, status=422)
        assert alice.get(path)["status"] == "active"
        assert alice.get(f"{path}/audit")["count"] == 2


def test_retained_members_audit_and_domains_follow_their_own_windows(client: TestClient) -> None:
    """The tier ceiling and the in-process retention window are separate constraints."""
    with accounts(client) as (alice, bob):
        tid = alice.post(_TENANTS, _TENANT)["tenant"]["id"]
        path = f"{_TENANTS}/{tid}"
        other = bob.post(_TENANTS, _TENANT)["tenant"]["id"]
        for number in range(17):
            alice.post(f"{path}/members", {"email": "m@example.org", "display_name": str(number)})
        alice.post(f"{path}/members", {"email": "x@y", "display_name": LARGE}, status=422)
        entries = alice.get(f"{path}/members")["members"]
        assert [m["display_name"] for m in entries] == [str(n) for n in range(1, 17)]
        domains = [f"host-{n}.retention.example" for n in range(17)]
        for domain in domains:
            alice.post(f"{path}/domains", {"domain": domain})
        exported = alice.post(f"{path}/export")
        assert exported["domains"] == domains[1:]
        assert [e["details"]["domain"] for e in exported["audit_log"]] == domains[1:]
        bob.post(f"{_TENANTS}/{other}/domains", {"domain": domains[0]})
        assert bob.get(f"{_TENANTS}/{other}/audit")["count"] == 2


def test_organisation_retirement_removes_its_clinical_records(client: TestClient) -> None:
    """Licence, clinician, patient and branding data expire with the parent."""
    with accounts(client) as (alice, bob):
        other, _, _, foreign_patient = _organisation(bob)
        org, licence, clinician, patient = _organisation(alice)
        path = f"{_ORGS}/{org}"
        alice.request("PUT", f"{path}/branding", {"organization_name": "Practice"})
        alice.request("PUT", f"{path}/branding", {"organization_name": LARGE}, status=422)
        for _ in range(15):
            alice.post(_ORGS, _ORG)
        alice.post(_ORGS, {**_ORG, "website": LARGE}, status=422)
        assert alice.get(path)["branding"]["organization_name"] == "Practice"
        alice.post(_ORGS, _ORG)
        alice.get(path, status=404)
        alice.get(f"{_SDK}/licenses/{licence}", status=404)
        alice.get(f"{_SDK}/clinicians/{clinician}", status=404)
        alice.get(f"{_SDK}/patients/{patient}", status=404)
        status = alice.get(f"{_SDK}/status")
        assert status["total_organizations"] == 16
        assert (
            status["total_licenses"] == status["total_clinicians"] == status["total_patients"] == 0
        )
        assert bob.get(f"{_SDK}/patients/{foreign_patient}")["organization_id"] == other


def test_licence_and_clinician_retirement_preserves_other_parents(client: TestClient) -> None:
    """A clinician's patients retire with them even while their organisation survives."""
    with accounts(client) as (alice, _):
        org, licence, clinician, patient = _organisation(alice)
        licenses = f"{_SDK}/licenses"
        body = {"organization_id": org, "tier": "professional"}
        alice.post(licenses, {**body, "domain_whitelist": [LARGE]}, status=422)
        extra = [alice.post(licenses, body)["license_id"] for _ in range(16)]
        alice.get(f"{licenses}/{licence}", status=404)
        assert alice.get(f"{licenses}/{extra[0]}")["organization_id"] == org
        staff = f"{_ORGS}/{org}/clinicians"
        alice.post(staff, {**_CLINICIAN, "specializations": [LARGE]}, status=422)
        colleagues = [alice.post(staff, _CLINICIAN)["clinician_id"] for _ in range(16)]
        alice.get(f"{_SDK}/clinicians/{clinician}", status=404)
        alice.get(f"{_SDK}/patients/{patient}", status=404)
        assert [row["id"] for row in alice.get(staff)["clinicians"]] == colleagues
        assert alice.get(f"{_SDK}/status")["total_patients"] == 0


def test_patient_outcomes_keep_the_total_and_reject_partial_updates(client: TestClient) -> None:
    """Trim the outcome window, check the merged size and retain the lifetime count."""
    with accounts(client) as (alice, _):
        org, _, clinician, old = _organisation(alice)
        path = f"{_ORGS}/{org}/patients"
        body = {"clinician_id": clinician}
        ids = [alice.post(path, body)["patient_id"] for _ in range(16)]
        alice.get(f"{_SDK}/patients/{old}", status=404)
        alice.post(path, {**body, "conditions": [LARGE]}, status=422)
        assert alice.get(f"{_SDK}/patients/{ids[0]}")["clinician_id"] == clinician
        patient = f"{_SDK}/patients/{ids[-1]}"
        complete = f"{patient}/sessions/complete"
        for number in range(17):
            alice.post(complete, {"outcome_data": {"score": number}})
        before = alice.get(patient)
        assert before["sessions_completed"] == 17
        assert [row["score"] for row in before["session_outcomes"]] == list(range(1, 17))
        alice.post(complete, {"outcome_data": {"text": "a" * 65_000}}, status=422)
        assert alice.get(patient) == before
