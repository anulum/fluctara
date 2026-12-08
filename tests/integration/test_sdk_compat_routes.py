# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — White-label SDK Compat Routes Tests
"""Integration tests for the 26 /api/v3/sdk/* compat routes."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.sdkcompat as sdk_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    sdk_module._organizations.clear()
    sdk_module._branding.clear()
    sdk_module._licenses.clear()
    sdk_module._clinicians.clear()
    sdk_module._patients.clear()
    sdk_module._org_owner.clear()


def _register_org(client: TestClient, name: str = "Acme Clinic") -> str:
    r = client.post(
        "/api/v3/sdk/organizations",
        json={
            "name": name,
            "type": "clinic",
            "contact_email": "ops@acme.test",
        },
    )
    assert r.status_code == 200, r.text
    oid: str = r.json()["organization_id"]
    return oid


def _issue_license(client: TestClient, org_id: str, tier: str = "professional") -> dict[str, Any]:
    r = client.post(
        "/api/v3/sdk/licenses",
        json={"organization_id": org_id, "tier": tier},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _register_clinician(client: TestClient, org_id: str, name: str = "Dr Alice") -> str:
    r = client.post(
        f"/api/v3/sdk/organizations/{org_id}/clinicians",
        json={"name": name, "email": "alice@x.test", "role": "clinician"},
    )
    assert r.status_code == 200, r.text
    cid: str = r.json()["clinician_id"]
    return cid


def _create_patient(client: TestClient, org_id: str, clinician_id: str) -> str:
    r = client.post(
        f"/api/v3/sdk/organizations/{org_id}/patients",
        json={
            "clinician_id": clinician_id,
            "external_id": "EHR_001",
            "demographics": {"age": 42},
            "conditions": ["anxiety"],
        },
    )
    assert r.status_code == 200, r.text
    pid: str = r.json()["patient_id"]
    return pid


class TestStatus:
    def test_status_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk/status").json()
        assert body["status"] == "operational"
        assert body["total_organizations"] == 0
        assert "professional" in body["supported_tiers"]


class TestOrganizations:
    def test_register(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/organizations",
            json={
                "name": "Acme",
                "type": "clinic",
                "contact_email": "x@y.test",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "registered"
        assert body["name"] == "Acme"

    def test_register_short_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/organizations",
            json={"name": "x", "type": "clinic", "contact_email": "x@y.test"},
        )
        assert r.status_code == 422

    def test_get_org(self, client: TestClient) -> None:
        oid = _register_org(client)
        body = client.get(f"/api/v3/sdk/organizations/{oid}").json()
        assert body["id"] == oid
        assert body["branding"] is None

    def test_get_org_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/organizations/nope")
        assert r.status_code == 404

    def test_update_branding(self, client: TestClient) -> None:
        oid = _register_org(client)
        r = client.put(
            f"/api/v3/sdk/organizations/{oid}/branding",
            json={"organization_name": "Acme", "theme_mode": "dark"},
        )
        assert r.status_code == 200
        body = client.get(f"/api/v3/sdk/organizations/{oid}").json()
        assert body["branding"]["organization_name"] == "Acme"

    def test_update_branding_invalid_theme(self, client: TestClient) -> None:
        oid = _register_org(client)
        r = client.put(
            f"/api/v3/sdk/organizations/{oid}/branding",
            json={"organization_name": "Acme", "theme_mode": "rainbow"},
        )
        assert r.status_code == 400

    def test_update_branding_unknown_org(self, client: TestClient) -> None:
        r = client.put(
            "/api/v3/sdk/organizations/nope/branding",
            json={"organization_name": "Acme"},
        )
        assert r.status_code == 404


class TestLicenses:
    def test_issue(self, client: TestClient) -> None:
        oid = _register_org(client)
        body = _issue_license(client, oid)
        assert body["status"] == "issued"
        assert body["api_key"].startswith("sk_")
        assert "api_secret" in body
        assert body["tier"] == "professional"

    def test_issue_invalid_tier(self, client: TestClient) -> None:
        oid = _register_org(client)
        r = client.post(
            "/api/v3/sdk/licenses",
            json={"organization_id": oid, "tier": "ghost"},
        )
        assert r.status_code == 400

    def test_issue_unknown_org(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/licenses",
            json={"organization_id": "nope", "tier": "basic"},
        )
        assert r.status_code == 404

    def test_issue_invalid_duration(self, client: TestClient) -> None:
        oid = _register_org(client)
        r = client.post(
            "/api/v3/sdk/licenses",
            json={"organization_id": oid, "tier": "basic", "duration_days": 0},
        )
        assert r.status_code == 422

    def test_get_license(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        body = client.get(f"/api/v3/sdk/licenses/{lic['license_id']}").json()
        assert body["id"] == lic["license_id"]
        # Secret hidden in GET
        assert "api_secret" not in body

    def test_get_license_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/licenses/nope")
        assert r.status_code == 404

    def test_the_secret_is_shown_once_and_stored_as_a_digest(self, client: TestClient) -> None:
        """Nothing keeps the secret: the record holds a digest, and no route returns it."""
        org_id = _register_org(client)
        issued = _issue_license(client, org_id)
        secret = issued["api_secret"]
        record = sdk_module._licenses[issued["license_id"]]
        assert "api_secret" not in record
        assert record["api_secret_digest"] == hashlib.sha256(secret.encode()).hexdigest()
        fetched = client.get(f"/api/v3/sdk/licenses/{issued['license_id']}").json()
        assert "api_secret" not in fetched
        assert "api_secret_digest" not in fetched
        accepted = client.post(
            "/api/v3/sdk/licenses/validate",
            json={"api_key": issued["api_key"], "api_secret": secret},
        ).json()
        assert accepted["valid"] is True
        refused = client.post(
            "/api/v3/sdk/licenses/validate",
            json={"api_key": issued["api_key"], "api_secret": "wrong"},
        ).json()
        assert refused["valid"] is False

    def test_validate_license_valid(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        r = client.post(
            "/api/v3/sdk/licenses/validate",
            json={"api_key": lic["api_key"], "api_secret": lic["api_secret"]},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["valid"] is True
        assert body["organization_id"] == oid

    def test_validate_license_invalid(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        for bad_key in ("sk_nope", "é"):
            r = client.post(
                "/api/v3/sdk/licenses/validate",
                json={"api_key": bad_key, "api_secret": "secret_nope"},
            )
            assert r.status_code == 200
            assert r.json()["valid"] is False

    def test_validate_license_skips_unrelated(self, client: TestClient) -> None:
        # Two licenses exist; the loop must iterate past the first
        # (different credentials) and find the matching second.
        oid = _register_org(client)
        _issue_license(client, oid, tier="basic")  # first, won't match
        target = _issue_license(client, oid, tier="enterprise")
        r = client.post(
            "/api/v3/sdk/licenses/validate",
            json={
                "api_key": target["api_key"],
                "api_secret": target["api_secret"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["valid"] is True
        assert body["tier"] == "enterprise"

    def test_validate_license_suspended(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        client.post(f"/api/v3/sdk/licenses/{lic['license_id']}/suspend")
        r = client.post(
            "/api/v3/sdk/licenses/validate",
            json={"api_key": lic["api_key"], "api_secret": lic["api_secret"]},
        )
        body = r.json()
        assert body["valid"] is False
        assert "not active" in body["reason"]

    def test_validate_license_expired(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        # Force expiry
        sdk_module._licenses[lic["license_id"]]["expires_at"] = (
            datetime.now(UTC) - timedelta(days=1)
        ).isoformat()
        r = client.post(
            "/api/v3/sdk/licenses/validate",
            json={"api_key": lic["api_key"], "api_secret": lic["api_secret"]},
        )
        body = r.json()
        assert body["valid"] is False
        assert "expired" in body["reason"]

    def test_upgrade_license(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid, tier="basic")
        r = client.post(
            f"/api/v3/sdk/licenses/{lic['license_id']}/upgrade",
            params={"new_tier": "enterprise"},
        )
        assert r.status_code == 200
        assert r.json()["new_tier"] == "enterprise"

    def test_upgrade_license_invalid_tier(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        r = client.post(
            f"/api/v3/sdk/licenses/{lic['license_id']}/upgrade",
            params={"new_tier": "ghost"},
        )
        assert r.status_code == 400

    def test_upgrade_license_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/licenses/nope/upgrade",
            params={"new_tier": "professional"},
        )
        assert r.status_code == 404

    def test_suspend_license(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        r = client.post(
            f"/api/v3/sdk/licenses/{lic['license_id']}/suspend",
            params={"reason": "non-payment"},
        )
        assert r.status_code == 200
        assert sdk_module._licenses[lic["license_id"]]["status"] == "suspended"

    def test_suspend_license_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/sdk/licenses/nope/suspend")
        assert r.status_code == 404


class TestClinicians:
    def test_register_clinician(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        assert cid.startswith("cln_")

    def test_register_clinician_unknown_org(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/organizations/nope/clinicians",
            json={"name": "Dr X", "email": "x@y.test"},
        )
        assert r.status_code == 404

    def test_register_clinician_limit_reached(self, client: TestClient) -> None:
        # trial tier max 2 clinicians; a suspended enterprise licence must not raise the cap.
        oid = _register_org(client)
        ent = _issue_license(client, oid, tier="enterprise")
        client.post(f"/api/v3/sdk/licenses/{ent['license_id']}/suspend")
        _register_clinician(client, oid, "Dr A")
        _register_clinician(client, oid, "Dr B")
        r = client.post(
            f"/api/v3/sdk/organizations/{oid}/clinicians",
            json={"name": "Dr C", "email": "c@x.test"},
        )
        assert r.status_code == 400
        # An expired licence must likewise not count as active in status.
        exp = _issue_license(client, oid, tier="enterprise")
        sdk_module._licenses[exp["license_id"]]["expires_at"] = (
            datetime.now(UTC) - timedelta(days=1)
        ).isoformat()
        assert client.get("/api/v3/sdk/status").json()["active_licenses"] == 0

    def test_register_clinician_no_license_uses_trial(self, client: TestClient) -> None:
        # Without a license the org gets trial defaults (2 clinicians)
        oid = _register_org(client)
        _register_clinician(client, oid, "Dr A")
        _register_clinician(client, oid, "Dr B")
        r = client.post(
            f"/api/v3/sdk/organizations/{oid}/clinicians",
            json={"name": "Dr C", "email": "c@x.test"},
        )
        assert r.status_code == 400

    def test_get_org_clinicians(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        _register_clinician(client, oid)
        body = client.get(f"/api/v3/sdk/organizations/{oid}/clinicians").json()
        assert body["count"] == 1

    def test_get_org_clinicians_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/organizations/nope/clinicians")
        assert r.status_code == 404

    def test_get_clinician(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        body = client.get(f"/api/v3/sdk/clinicians/{cid}").json()
        assert body["id"] == cid

    def test_get_clinician_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/clinicians/nope")
        assert r.status_code == 404

    def test_record_login(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        r = client.post(f"/api/v3/sdk/clinicians/{cid}/login")
        assert r.status_code == 200
        assert sdk_module._clinicians[cid]["last_login_at"] is not None

    def test_record_login_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/sdk/clinicians/nope/login")
        assert r.status_code == 404


class TestPatients:
    def test_create_patient(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        pid = _create_patient(client, oid, cid)
        assert pid.startswith("pat_")

    def test_create_patient_unknown_org(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/organizations/nope/patients",
            json={"clinician_id": "x"},
        )
        assert r.status_code == 404

    def test_create_patient_unknown_clinician(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        r = client.post(
            f"/api/v3/sdk/organizations/{oid}/patients",
            json={"clinician_id": "ghost"},
        )
        assert r.status_code == 400

    def test_create_patient_limit_reached(self, client: TestClient) -> None:
        # trial tier max 10 patients; an expired enterprise licence must not bypass the cap.
        oid = _register_org(client)
        ent = _issue_license(client, oid, tier="enterprise")
        sdk_module._licenses[ent["license_id"]]["expires_at"] = (
            datetime.now(UTC) - timedelta(days=1)
        ).isoformat()
        cid = _register_clinician(client, oid)
        for i in range(10):
            client.post(
                f"/api/v3/sdk/organizations/{oid}/patients",
                json={"clinician_id": cid, "external_id": f"EXT_{i}"},
            )
        r = client.post(
            f"/api/v3/sdk/organizations/{oid}/patients",
            json={"clinician_id": cid, "external_id": "EXT_11"},
        )
        assert r.status_code == 400

    def test_get_patient(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        pid = _create_patient(client, oid, cid)
        body = client.get(f"/api/v3/sdk/patients/{pid}").json()
        assert body["id"] == pid

    def test_get_patient_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/patients/nope")
        assert r.status_code == 404

    def test_get_clinician_patients(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        _create_patient(client, oid, cid)
        body = client.get(f"/api/v3/sdk/clinicians/{cid}/patients").json()
        assert body["count"] == 1

    def test_assign_protocol(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        pid = _create_patient(client, oid, cid)
        r = client.post(
            f"/api/v3/sdk/patients/{pid}/protocols",
            json={"protocol_id": "stress_relief_basic"},
        )
        assert r.status_code == 200

    def test_assign_protocol_unknown_template(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        pid = _create_patient(client, oid, cid)
        r = client.post(
            f"/api/v3/sdk/patients/{pid}/protocols",
            json={"protocol_id": "ghost_protocol"},
        )
        assert r.status_code == 400

    def test_assign_protocol_unknown_patient(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/patients/nope/protocols",
            json={"protocol_id": "stress_relief_basic"},
        )
        assert r.status_code == 400

    def test_assign_protocol_idempotent(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        pid = _create_patient(client, oid, cid)
        client.post(
            f"/api/v3/sdk/patients/{pid}/protocols",
            json={"protocol_id": "stress_relief_basic"},
        )
        client.post(
            f"/api/v3/sdk/patients/{pid}/protocols",
            json={"protocol_id": "stress_relief_basic"},
        )
        assert sdk_module._patients[pid]["assigned_protocols"].count("stress_relief_basic") == 1

    def test_record_session(self, client: TestClient) -> None:
        oid = _register_org(client)
        _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        pid = _create_patient(client, oid, cid)
        r = client.post(
            f"/api/v3/sdk/patients/{pid}/sessions/complete",
            json={"outcome_data": {"score": 8.5, "recorded_at": "1999-01-01T00:00:00"}},
        )
        assert r.status_code == 200
        assert sdk_module._patients[pid]["sessions_completed"] == 1
        outcome = sdk_module._patients[pid]["session_outcomes"][0]
        assert outcome["score"] == 8.5
        assert outcome["recorded_at"] != "1999-01-01T00:00:00"

    def test_record_session_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/patients/nope/sessions/complete",
            json={},
        )
        assert r.status_code == 404


class TestAnalyticsAndWidgets:
    def test_analytics(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        cid = _register_clinician(client, oid)
        pid = _create_patient(client, oid, cid)
        client.post(
            f"/api/v3/sdk/patients/{pid}/sessions/complete",
            json={},
        )
        body = client.get(f"/api/v3/sdk/licenses/{lic['license_id']}/analytics").json()
        assert body["total_clinicians"] == 1
        assert body["total_patients"] == 1
        assert body["total_sessions"] == 1

    def test_analytics_with_period(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        body = client.get(
            f"/api/v3/sdk/licenses/{lic['license_id']}/analytics",
            params={"start_date": "2026-01-01", "end_date": "2026-12-31"},
        ).json()
        assert body["period_start"] == "2026-01-01"

    def test_analytics_unknown_license(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/licenses/nope/analytics")
        assert r.status_code == 404

    def test_widget_config(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid, tier="professional")
        body = client.get(f"/api/v3/sdk/licenses/{lic['license_id']}/widgets/audio_player").json()
        assert body["widget_type"] == "audio_player"
        assert body["tier"] == "professional"

    def test_widget_config_invalid_type(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        r = client.get(f"/api/v3/sdk/licenses/{lic['license_id']}/widgets/telepathy")
        assert r.status_code == 400

    def test_widget_config_unknown_license(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/licenses/nope/widgets/audio_player")
        assert r.status_code == 404

    def test_widget_patient_portal_basic_blocked(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid, tier="basic")
        r = client.get(f"/api/v3/sdk/licenses/{lic['license_id']}/widgets/patient_portal")
        assert r.status_code == 403
        # A suspended professional licence must also lose patient_portal access.
        pro = _issue_license(client, oid, tier="professional")
        client.post(f"/api/v3/sdk/licenses/{pro['license_id']}/suspend")
        r2 = client.get(f"/api/v3/sdk/licenses/{pro['license_id']}/widgets/patient_portal")
        assert r2.status_code == 403

    def test_embed_code(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        r = client.post(
            f"/api/v3/sdk/licenses/{lic['license_id']}/embed",
            json={"widget_type": "session_timer", "container_id": "my-timer"},
        )
        assert r.status_code == 200
        body = r.json()
        assert "session_timer" in body["embed_code"]
        assert "my-timer" in body["embed_code"]
        # Attribute break-out payloads without <script> slip past generic WAF filters
        # and must be refused at the SDK route contract (422).
        attr_inject = client.post(
            f"/api/v3/sdk/licenses/{lic['license_id']}/embed",
            json={
                "widget_type": "session_timer",
                "container_id": 'x" data-evil="1',
            },
        )
        assert attr_inject.status_code == 422

    def test_embed_code_invalid_widget(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        r = client.post(
            f"/api/v3/sdk/licenses/{lic['license_id']}/embed",
            json={"widget_type": "ghost"},
        )
        assert r.status_code == 400

    def test_embed_code_unknown_license(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/sdk/licenses/nope/embed",
            json={"widget_type": "audio_player"},
        )
        assert r.status_code == 404


class TestProtocolsAndCatalogues:
    def test_list_protocols(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk/protocols").json()
        assert body["count"] >= 1

    def test_list_protocols_filter_category(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk/protocols", params={"category": "sleep"}).json()
        assert all(p["category"] == "sleep" for p in body["protocols"])

    def test_list_protocols_basic_license_excludes_premium(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid, tier="basic")
        body = client.get(
            "/api/v3/sdk/protocols",
            params={"license_id": lic["license_id"]},
        ).json()
        assert all(not p["is_premium"] for p in body["protocols"])

    def test_list_protocols_pro_license_includes_premium(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid, tier="professional")
        body = client.get(
            "/api/v3/sdk/protocols",
            params={"license_id": lic["license_id"]},
        ).json()
        assert any(p["is_premium"] for p in body["protocols"])
        # Suspending the professional licence must revoke premium protocol visibility.
        client.post(f"/api/v3/sdk/licenses/{lic['license_id']}/suspend")
        suspended_body = client.get(
            "/api/v3/sdk/protocols",
            params={"license_id": lic["license_id"]},
        ).json()
        assert all(not p["is_premium"] for p in suspended_body["protocols"])

    def test_list_protocols_unknown_license(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/protocols", params={"license_id": "nope"})
        assert r.status_code == 404

    def test_get_protocol(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk/protocols/stress_relief_basic").json()
        assert body["id"] == "stress_relief_basic"

    def test_get_protocol_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/protocols/nope")
        assert r.status_code == 404

    def test_get_docs(self, client: TestClient) -> None:
        oid = _register_org(client)
        lic = _issue_license(client, oid)
        body = client.get(f"/api/v3/sdk/licenses/{lic['license_id']}/docs").json()
        assert body["license_id"] == lic["license_id"]
        assert body["base_url"]

    def test_get_docs_unknown_license(self, client: TestClient) -> None:
        r = client.get("/api/v3/sdk/licenses/nope/docs")
        assert r.status_code == 404

    def test_widget_types(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk/widget-types").json()
        ids = {w["id"] for w in body["widget_types"]}
        assert "audio_player" in ids
        assert "patient_portal" in ids

    def test_license_tiers(self, client: TestClient) -> None:
        body = client.get("/api/v3/sdk/license-tiers").json()
        tiers = {t["tier"] for t in body["tiers"]}
        assert {"trial", "basic", "professional", "enterprise", "unlimited"} <= tiers

        alice_headers = {"Authorization": f"Bearer {create_token('erase_alice', _AUTH_SECRET)}"}
        bob_headers = {"Authorization": f"Bearer {create_token('erase_bob', _AUTH_SECRET)}"}

        alice_org = client.post(
            "/api/v3/sdk/organizations",
            json={"name": "Alice SDK", "type": "clinic", "contact_email": "a@sdk.test"},
            headers=alice_headers,
        ).json()["organization_id"]
        assert (
            client.put(
                f"/api/v3/sdk/organizations/{alice_org}/branding",
                json={"organization_name": "Alice SDK", "theme_mode": "dark"},
                headers=alice_headers,
            ).status_code
            == 200
        )
        alice_lic = client.post(
            "/api/v3/sdk/licenses",
            json={"organization_id": alice_org, "tier": "professional"},
            headers=alice_headers,
        ).json()["license_id"]
        alice_cln = client.post(
            f"/api/v3/sdk/organizations/{alice_org}/clinicians",
            json={"name": "Dr Alice", "email": "dr@alice.test", "role": "clinician"},
            headers=alice_headers,
        ).json()["clinician_id"]
        alice_pat = client.post(
            f"/api/v3/sdk/organizations/{alice_org}/patients",
            json={"clinician_id": alice_cln},
            headers=alice_headers,
        ).json()["patient_id"]
        sdk_module._org_owner["org_dangling"] = "erase_alice"

        bob_org = client.post(
            "/api/v3/sdk/organizations",
            json={"name": "Bob SDK", "type": "clinic", "contact_email": "b@sdk.test"},
            headers=bob_headers,
        ).json()["organization_id"]
        assert (
            client.put(
                f"/api/v3/sdk/organizations/{bob_org}/branding",
                json={"organization_name": "Bob SDK", "theme_mode": "light"},
                headers=bob_headers,
            ).status_code
            == 200
        )
        bob_lic = client.post(
            "/api/v3/sdk/licenses",
            json={"organization_id": bob_org, "tier": "professional"},
            headers=bob_headers,
        ).json()["license_id"]
        bob_cln = client.post(
            f"/api/v3/sdk/organizations/{bob_org}/clinicians",
            json={"name": "Dr Bob", "email": "dr@bob.test", "role": "clinician"},
            headers=bob_headers,
        ).json()["clinician_id"]
        bob_pat = client.post(
            f"/api/v3/sdk/organizations/{bob_org}/patients",
            json={"clinician_id": bob_cln},
            headers=bob_headers,
        ).json()["patient_id"]

        assert sdk_module.erase_user_data("erase_alice") == 5
        assert "org_dangling" not in sdk_module._org_owner
        assert alice_org not in sdk_module._organizations
        assert alice_org not in sdk_module._branding
        assert alice_lic not in sdk_module._licenses
        assert alice_cln not in sdk_module._clinicians
        assert alice_pat not in sdk_module._patients
        assert bob_org in sdk_module._organizations
        assert bob_org in sdk_module._branding
        assert bob_lic in sdk_module._licenses
        assert bob_cln in sdk_module._clinicians
        assert bob_pat in sdk_module._patients
        assert sdk_module.erase_user_data("erase_alice") == 0
