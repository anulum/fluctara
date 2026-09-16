# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Global Expansion Compat Routes Tests
"""Integration tests for the 18 /api/v3/global/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.globalcompat as global_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _operator_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # ``test_user`` (the client's identity) holds the operator role required
    # for this tenant-global operator-config surface.
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "test_user")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    global_module._regions.clear()
    global_module._compliance.clear()
    global_module._residency.clear()
    global_module._partners.clear()
    global_module._documents.clear()
    global_module._deployments.clear()


def _register_region(client: TestClient, region: str = "eu-west") -> str:
    r = client.post(
        "/api/v3/global/regions",
        json={"region": region, "display_name": "Europe West"},
    )
    assert r.status_code == 200, r.text
    rid: str = r.json()["id"]
    return rid


class TestStatus:
    def test_status_shape(self, client: TestClient) -> None:
        from fluctara import __version__

        body = client.get("/api/v3/global/status").json()
        assert body["service"] == "global-expansion"
        assert body["status"] in {"ok", "degraded"}
        assert body["version"] == __version__
        assert body["api"] == "ok"
        assert "eu-west" in body["supported_regions"]
        assert "gdpr" in body["supported_frameworks"]
        assert body["total_regions"] == 0


class TestRegions:
    def test_register_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/regions",
            json={
                "region": "eu-west",
                "display_name": "Europe West",
                "default_language": "de",
                "default_currency": "EUR",
                "supported_languages": ["en", "de", "fr"],
                "feature_flags": {"beta_features": True},
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["region"] == "eu-west"
        assert body["default_currency"] == "EUR"
        assert body["active"] is True

    def test_register_invalid_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/regions",
            json={"region": "antarctica", "display_name": "x"},
        )
        assert r.status_code == 400

    def test_register_empty_display_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/regions",
            json={"region": "uk", "display_name": ""},
        )
        assert r.status_code == 422

    def test_list_regions_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/global/regions").json()
        assert body == {"regions": [], "count": 0}

    def test_list_regions(self, client: TestClient) -> None:
        _register_region(client)
        _register_region(client, "uk")
        body = client.get("/api/v3/global/regions").json()
        assert body["count"] == 2

    def test_list_regions_active_only(self, client: TestClient) -> None:
        rid = _register_region(client)
        _register_region(client, "uk")
        client.put(f"/api/v3/global/regions/{rid}", json={"active": False})
        body = client.get("/api/v3/global/regions", params={"active_only": True}).json()
        assert body["count"] == 1

    def test_get_region(self, client: TestClient) -> None:
        rid = _register_region(client)
        body = client.get(f"/api/v3/global/regions/{rid}").json()
        assert body["id"] == rid

    def test_get_region_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/global/regions/nope")
        assert r.status_code == 404

    def test_update_region(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.put(
            f"/api/v3/global/regions/{rid}",
            json={"display_name": "Europe (updated)", "active": False},
        )
        assert r.status_code == 200
        region = client.get(f"/api/v3/global/regions/{rid}").json()
        assert region["display_name"] == "Europe (updated)"
        assert region["active"] is False

    def test_update_region_not_found(self, client: TestClient) -> None:
        r = client.put("/api/v3/global/regions/nope", json={"active": False})
        assert r.status_code == 404


class TestCompliance:
    def test_add_compliance(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/compliance",
            json={
                "region_id": rid,
                "framework": "gdpr",
                "description": "GDPR Article 6 compliance",
                "mandatory": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["framework"] == "gdpr"
        assert body["satisfied"] is False

    def test_add_compliance_invalid_framework(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/compliance",
            json={
                "region_id": rid,
                "framework": "ccpa",
                "description": "x",
            },
        )
        assert r.status_code == 400

    def test_add_compliance_unknown_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/compliance",
            json={
                "region_id": "nope",
                "framework": "gdpr",
                "description": "x",
            },
        )
        assert r.status_code == 404

    def test_list_compliance(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid, "framework": "gdpr", "description": "x"},
        )
        client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid, "framework": "hipaa", "description": "y"},
        )
        body = client.get("/api/v3/global/compliance").json()
        assert body["count"] == 2

    def test_list_compliance_filter_region(self, client: TestClient) -> None:
        rid1 = _register_region(client)
        rid2 = _register_region(client, "uk")
        client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid1, "framework": "gdpr", "description": "x"},
        )
        client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid2, "framework": "hipaa", "description": "y"},
        )
        body = client.get("/api/v3/global/compliance", params={"region_id": rid1}).json()
        assert body["count"] == 1

    def test_list_compliance_filter_framework(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid, "framework": "gdpr", "description": "x"},
        )
        client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid, "framework": "hipaa", "description": "y"},
        )
        body = client.get("/api/v3/global/compliance", params={"framework": "gdpr"}).json()
        assert body["count"] == 1

    def test_list_compliance_invalid_framework(self, client: TestClient) -> None:
        r = client.get("/api/v3/global/compliance", params={"framework": "ccpa"})
        assert r.status_code == 400

    def test_satisfy_compliance(self, client: TestClient) -> None:
        rid = _register_region(client)
        cid = client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid, "framework": "gdpr", "description": "x"},
        ).json()["id"]
        r = client.post(
            f"/api/v3/global/compliance/{cid}/satisfy",
            json={"evidence": "Audit report 2026-04"},
        )
        assert r.status_code == 200
        assert global_module._compliance[cid]["satisfied"] is True

    def test_satisfy_compliance_not_found(self, client: TestClient) -> None:
        r = client.post("/api/v3/global/compliance/nope/satisfy", json={})
        assert r.status_code == 404

    def test_a_region_with_no_recorded_requirement_is_unknown_not_compliant(
        self, client: TestClient
    ) -> None:
        rid = _register_region(client)
        body = client.get(f"/api/v3/global/compliance/{rid}/check").json()
        assert body["total_requirements"] == 0
        assert body["satisfied_percent"] is None
        assert body["mandatory_requirements_met"] is None
        assert "audits" in body["basis"]
        assert "is_compliant" not in body
        assert "compliance_percent" not in body

    def test_check_compliance_partial(self, client: TestClient) -> None:
        rid = _register_region(client)
        c1 = client.post(
            "/api/v3/global/compliance",
            json={
                "region_id": rid,
                "framework": "gdpr",
                "description": "x",
                "mandatory": True,
            },
        ).json()["id"]
        client.post(
            "/api/v3/global/compliance",
            json={
                "region_id": rid,
                "framework": "hipaa",
                "description": "y",
                "mandatory": False,
            },
        )
        client.post(f"/api/v3/global/compliance/{c1}/satisfy", json={})
        body = client.get(f"/api/v3/global/compliance/{rid}/check").json()
        assert body["total_requirements"] == 2
        assert body["satisfied"] == 1
        assert body["satisfied_percent"] == 50.0
        assert body["mandatory_requirements_met"] is True  # only mandatory ones can be open

    def test_an_open_mandatory_requirement_is_reported(self, client: TestClient) -> None:
        rid = _register_region(client)
        cid = client.post(
            "/api/v3/global/compliance",
            json={"region_id": rid, "framework": "gdpr", "description": "x", "mandatory": True},
        ).json()["id"]
        body = client.get(f"/api/v3/global/compliance/{rid}/check").json()
        assert body["mandatory_unsatisfied"] == [cid]
        assert body["mandatory_requirements_met"] is False
        assert body["satisfied_percent"] == 0.0


class TestResidency:
    def test_set_residency(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/residency",
            json={
                "region_id": rid,
                "tier": "regional",
                "storage_location": "frankfurt-az1",
                "retention_days": 730,
                "encryption_required": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["tier"] == "regional"
        assert body["storage_location"] == "frankfurt-az1"

    def test_set_residency_invalid_tier(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/residency",
            json={
                "region_id": rid,
                "tier": "intergalactic",
                "storage_location": "x",
            },
        )
        assert r.status_code == 400

    def test_set_residency_unknown_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/residency",
            json={
                "region_id": "nope",
                "tier": "local",
                "storage_location": "x",
            },
        )
        assert r.status_code == 404

    def test_list_residency(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/residency",
            json={"region_id": rid, "tier": "local", "storage_location": "x"},
        )
        body = client.get("/api/v3/global/residency").json()
        assert body["count"] == 1

    def test_list_residency_filter(self, client: TestClient) -> None:
        rid1 = _register_region(client)
        rid2 = _register_region(client, "uk")
        client.post(
            "/api/v3/global/residency",
            json={"region_id": rid1, "tier": "local", "storage_location": "x"},
        )
        client.post(
            "/api/v3/global/residency",
            json={"region_id": rid2, "tier": "global", "storage_location": "y"},
        )
        body = client.get("/api/v3/global/residency", params={"region_id": rid1}).json()
        assert body["count"] == 1


class TestPartners:
    def test_register_partner(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/partners/regional",
            json={
                "region_id": rid,
                "name": "EU Distributors GmbH",
                "contact_email": "ops@eu-dist.example",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["certified"] is False

    def test_register_partner_unknown_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/partners/regional",
            json={
                "region_id": "nope",
                "name": "x",
                "contact_email": "x@y.z",
            },
        )
        assert r.status_code == 404

    def test_list_partners(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/partners/regional",
            json={"region_id": rid, "name": "x", "contact_email": "x@y.z"},
        )
        body = client.get("/api/v3/global/partners/regional").json()
        assert body["count"] == 1

    def test_list_partners_filter(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/partners/regional",
            json={"region_id": rid, "name": "x", "contact_email": "x@y.z"},
        )
        body = client.get("/api/v3/global/partners/regional", params={"region_id": "other"}).json()
        assert body["count"] == 0

    def test_certify_partner(self, client: TestClient) -> None:
        rid = _register_region(client)
        pid = client.post(
            "/api/v3/global/partners/regional",
            json={"region_id": rid, "name": "x", "contact_email": "x@y.z"},
        ).json()["id"]
        r = client.post(
            f"/api/v3/global/partners/{pid}/certify",
            json={"frameworks": ["gdpr", "hipaa"]},
        )
        assert r.status_code == 200
        assert global_module._partners[pid]["certified"] is True
        assert "gdpr" in global_module._partners[pid]["compliance_frameworks"]

    def test_certify_partner_invalid_framework(self, client: TestClient) -> None:
        rid = _register_region(client)
        pid = client.post(
            "/api/v3/global/partners/regional",
            json={"region_id": rid, "name": "x", "contact_email": "x@y.z"},
        ).json()["id"]
        r = client.post(
            f"/api/v3/global/partners/{pid}/certify",
            json={"frameworks": ["ccpa"]},
        )
        assert r.status_code == 400

    def test_certify_partner_not_found(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/partners/nope/certify",
            json={"frameworks": []},
        )
        assert r.status_code == 404


class TestDocuments:
    def test_create_document(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/documents",
            json={
                "region_id": rid,
                "doc_type": "dpa",
                "title": "Data Processing Agreement",
                "content": "Full DPA text…",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["doc_type"] == "dpa"

    def test_create_document_invalid_type(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/documents",
            json={
                "region_id": rid,
                "doc_type": "manifest",
                "title": "x",
                "content": "x",
            },
        )
        assert r.status_code == 400

    def test_create_document_unknown_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/documents",
            json={
                "region_id": "nope",
                "doc_type": "dpa",
                "title": "x",
                "content": "x",
            },
        )
        assert r.status_code == 404

    def test_list_documents(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/documents",
            json={
                "region_id": rid,
                "doc_type": "dpa",
                "title": "x",
                "content": "x",
            },
        )
        client.post(
            "/api/v3/global/documents",
            json={
                "region_id": rid,
                "doc_type": "terms",
                "title": "y",
                "content": "y",
            },
        )
        body = client.get("/api/v3/global/documents").json()
        assert body["count"] == 2

    def test_list_documents_filter_type(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/documents",
            json={
                "region_id": rid,
                "doc_type": "dpa",
                "title": "x",
                "content": "x",
            },
        )
        client.post(
            "/api/v3/global/documents",
            json={
                "region_id": rid,
                "doc_type": "terms",
                "title": "y",
                "content": "y",
            },
        )
        body = client.get("/api/v3/global/documents", params={"doc_type": "terms"}).json()
        assert body["count"] == 1

    def test_list_documents_invalid_type(self, client: TestClient) -> None:
        r = client.get("/api/v3/global/documents", params={"doc_type": "manifest"})
        assert r.status_code == 400

    def test_get_document(self, client: TestClient) -> None:
        rid = _register_region(client)
        did = client.post(
            "/api/v3/global/documents",
            json={
                "region_id": rid,
                "doc_type": "dpa",
                "title": "x",
                "content": "x",
            },
        ).json()["id"]
        body = client.get(f"/api/v3/global/documents/{did}").json()
        assert body["id"] == did

    def test_get_document_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/global/documents/nope")
        assert r.status_code == 404


class TestDeployments:
    def test_create_deployment(self, client: TestClient) -> None:
        rid = _register_region(client)
        r = client.post(
            "/api/v3/global/deployments",
            json={
                "region_id": rid,
                "environment": "production",
                "endpoint_url": "https://eu.api.example",
                "cdn_enabled": True,
                "waf_enabled": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "active"
        assert body["cdn_enabled"] is True

    def test_create_deployment_unknown_region(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/global/deployments",
            json={"region_id": "nope"},
        )
        assert r.status_code == 404

    def test_list_deployments(self, client: TestClient) -> None:
        rid = _register_region(client)
        client.post(
            "/api/v3/global/deployments",
            json={"region_id": rid},
        )
        body = client.get("/api/v3/global/deployments").json()
        assert body["count"] == 1

    def test_list_deployments_filter(self, client: TestClient) -> None:
        rid1 = _register_region(client)
        rid2 = _register_region(client, "uk")
        client.post("/api/v3/global/deployments", json={"region_id": rid1})
        client.post("/api/v3/global/deployments", json={"region_id": rid2})
        body = client.get("/api/v3/global/deployments", params={"region_id": rid1}).json()
        assert body["count"] == 1
