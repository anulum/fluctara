# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import pytest

from fluctara.enterprise.engine import EnterpriseEngine


def test_create_organization():
    eng = EnterpriseEngine()
    org = eng.create_organization("Clinic A", "clinic", "admin@a.com", True, 20)
    assert org.org_id
    assert org.hipaa_baa_signed is True
    assert "telehealth" in org.features
    assert "ehr_integration" in org.features


def test_create_org_no_baa():
    eng = EnterpriseEngine()
    org = eng.create_organization("Lab B", "lab", "b@b.com", False)
    assert "ehr_integration" not in org.features


def test_get_organization():
    eng = EnterpriseEngine()
    org = eng.create_organization("X", "clinic", "x@x.com", False)
    result = eng.get_organization(org.org_id)
    assert result is not None
    assert result.name == "X"
    assert eng.get_organization("nonexistent") is None


def test_create_provider():
    eng = EnterpriseEngine()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    p = eng.create_provider(org.org_id, "Dr. Smith", "dr@c.com", ["MD"])
    assert p.provider_id
    assert p.org_id == org.org_id


def test_create_provider_invalid_org():
    eng = EnterpriseEngine()
    with pytest.raises(ValueError):
        eng.create_provider("bad", "Dr. X", "x@x.com", ["MD"])


def test_create_telehealth_session():
    eng = EnterpriseEngine()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    prov = eng.create_provider(org.org_id, "Dr. A", "a@c.com", ["MD"])
    s = eng.create_telehealth_session(prov.provider_id, "patient1", "initial")
    assert s.session_id
    assert s.status == "scheduled"
    assert "telehealth.fluctara.io" in s.video_room_url


def test_start_telehealth():
    eng = EnterpriseEngine()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    prov = eng.create_provider(org.org_id, "Dr. A", "a@c.com", ["MD"])
    s = eng.create_telehealth_session(prov.provider_id, "p1", "followup")
    started = eng.start_telehealth(s.session_id)
    assert started.status == "active"
    assert started.started_at is not None


def test_connect_ehr():
    eng = EnterpriseEngine()
    org = eng.create_organization("C", "clinic", "c@c.com", True)
    conn = eng.connect_ehr(
        org.org_id,
        "epic",
        "client1",
        "secret1",
        "https://fhir.epic.com/api/v1",
    )
    assert conn.connection_id
    assert conn.status == "connected"
    assert "patient" in conn.capabilities


def test_connect_ehr_no_baa():
    eng = EnterpriseEngine()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    with pytest.raises(PermissionError):
        eng.connect_ehr(org.org_id, "epic", "c", "s", "https://f.com")


def test_connect_ehr_unsupported():
    eng = EnterpriseEngine()
    org = eng.create_organization("C", "clinic", "c@c.com", True)
    with pytest.raises(ValueError):
        eng.connect_ehr(org.org_id, "unknown_ehr", "c", "s", "https://f.com")


def test_list_ehr_systems():
    eng = EnterpriseEngine()
    systems = eng.list_ehr_systems()
    names = [s["system"] for s in systems]
    assert "epic" in names
    assert "cerner" in names


def test_export_patient_data():
    eng = EnterpriseEngine()
    result = eng.export_patient_data("p1", "2026-01-01", "2026-02-01")
    assert result["patient_id"] == "p1"
    assert result["format"] == "fhir"
    assert result["resource_count"] == 42


def test_export_invalid_format():
    eng = EnterpriseEngine()
    with pytest.raises(ValueError):
        eng.export_patient_data("p1", "2026-01-01", "2026-02-01", fmt="xml")


def test_hipaa_checklist():
    eng = EnterpriseEngine()
    checklist = eng.get_hipaa_checklist()
    assert "administrative" in checklist
    assert "technical" in checklist
    assert len(checklist["administrative"]) >= 5


def test_org_analytics():
    eng = EnterpriseEngine()
    org = eng.create_organization("C", "clinic", "c@c.com", True, seats=10)
    prov = eng.create_provider(org.org_id, "Dr. A", "a@c.com", ["MD"])
    eng.create_telehealth_session(prov.provider_id, "p1", "initial")
    stats = eng.get_org_analytics(org.org_id)
    assert stats["total_providers"] == 1
    assert stats["total_sessions"] == 1
    assert stats["hipaa_compliant"] is True
