# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Globalexp

from __future__ import annotations

from fluctara.globalexp.suite import GlobalExpansionSuite
from tests.unit._optional import must


def test_list_regions() -> None:
    eng = GlobalExpansionSuite()
    regions = eng.list_regions()
    assert len(regions) == 12
    names = [r["region"] for r in regions]
    assert "na_east" in names
    assert "eu_west" in names


def test_get_region() -> None:
    eng = GlobalExpansionSuite()
    r = eng.get_region("eu_west")
    assert r is not None
    assert r["display_name"] == "Europe West"
    assert "gdpr" in r["frameworks"]
    assert eng.get_region("nonexistent") is None


def test_list_frameworks() -> None:
    eng = GlobalExpansionSuite()
    fws = eng.list_frameworks()
    assert len(fws) == 6
    names = [f["framework"] for f in fws]
    assert "gdpr" in names
    assert "hipaa" in names


def test_get_framework() -> None:
    eng = GlobalExpansionSuite()
    fw = eng.get_framework("hipaa")
    assert fw is not None
    assert "baa_required" in fw["requirements"]
    assert eng.get_framework("nonexistent") is None


def test_get_region_frameworks() -> None:
    eng = GlobalExpansionSuite()
    fws = must(eng.get_region_frameworks("na_east"))
    assert len(fws) == 1
    assert must(fws[0])["framework"] == "hipaa"
    assert eng.get_region_frameworks("nonexistent") == []


def test_create_residency_policy() -> None:
    eng = GlobalExpansionSuite()
    p = eng.create_residency_policy("eu_west", tier="local")
    assert p.policy_id
    assert p.region == "eu_west"
    assert p.storage_location == "eu_west-primary"


def test_list_residency_policies() -> None:
    eng = GlobalExpansionSuite()
    eng.create_residency_policy("eu_west")
    eng.create_residency_policy("na_east")
    eng.create_residency_policy("eu_west")
    assert len(eng.list_residency_policies()) == 3
    assert len(eng.list_residency_policies(region="eu_west")) == 2


def test_get_residency_policy() -> None:
    eng = GlobalExpansionSuite()
    p = eng.create_residency_policy("eu_west")
    result = eng.get_residency_policy(p.policy_id)
    assert result is not None
    assert eng.get_residency_policy("nonexistent") is None


def test_add_partner() -> None:
    eng = GlobalExpansionSuite()
    p = eng.add_partner(
        "eu_west",
        "EuroCloud",
        contact_email="info@eurocloud.eu",
        services=["hosting", "compliance"],
    )
    assert p.partner_id
    assert p.certified is False


def test_certify_partner() -> None:
    eng = GlobalExpansionSuite()
    p = eng.add_partner("eu_west", "EC")
    certified = eng.certify_partner(p.partner_id)
    assert certified is not None
    assert certified.certified is True
    assert certified.certification_date is not None
    assert eng.certify_partner("nonexistent") is None


def test_list_partners() -> None:
    eng = GlobalExpansionSuite()
    eng.add_partner("eu_west", "A")
    eng.add_partner("na_east", "B")
    assert len(eng.list_partners()) == 2
    assert len(eng.list_partners(region="eu_west")) == 1


def test_create_document() -> None:
    eng = GlobalExpansionSuite()
    doc = eng.create_document(
        "eu_west",
        "dpa",
        "EU DPA v2",
        version="2.0",
        content_hash="abc123",
    )
    assert doc.doc_id
    assert doc.doc_type == "dpa"
    assert doc.version == "2.0"


def test_list_documents() -> None:
    eng = GlobalExpansionSuite()
    eng.create_document("eu_west", "dpa", "DPA")
    eng.create_document("eu_west", "consent", "Consent")
    eng.create_document("na_east", "baa", "BAA")
    assert len(eng.list_documents()) == 3
    assert len(eng.list_documents(region="eu_west")) == 2
    assert len(eng.list_documents(doc_type="baa")) == 1


def test_create_deployment() -> None:
    eng = GlobalExpansionSuite()
    dep = eng.create_deployment("eu_west", "1.0.0")
    assert dep.deployment_id
    assert dep.status == "pending"
    assert "eu_west" in dep.endpoint


def test_activate_deployment() -> None:
    eng = GlobalExpansionSuite()
    dep = eng.create_deployment("eu_west", "1.0.0")
    activated = eng.activate_deployment(dep.deployment_id)
    assert activated is not None
    assert activated.status == "active"
    assert activated.deployed_at is not None
    assert eng.activate_deployment("nonexistent") is None


def test_list_deployments() -> None:
    eng = GlobalExpansionSuite()
    eng.create_deployment("eu_west", "1.0.0")
    eng.create_deployment("na_east", "1.0.0")
    assert len(eng.list_deployments()) == 2
    assert len(eng.list_deployments(region="eu_west")) == 1
