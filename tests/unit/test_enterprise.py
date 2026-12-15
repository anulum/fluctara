# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Enterprise
"""Tests for the enterprise and telehealth engine.

Covers organisation creation with and without a signed BAA, provider creation
and lookup including the missing-organisation and missing-provider guards,
telehealth session scheduling and start with their not-found guards, EHR
connection with the BAA, unsupported-system and missing-organisation guards,
the EHR catalogue, patient data export with format validation, the HIPAA
checklist, and organisation analytics with its not-found guard.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest

from fluctara.enterprise.suite import EnterpriseSuite


def test_create_organization() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("Clinic A", "clinic", "admin@a.com", True, 20)
    assert org.org_id
    assert org.hipaa_baa_signed is True
    assert "telehealth" in org.features
    assert "ehr_integration" in org.features


def test_create_org_no_baa() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("Lab B", "lab", "b@b.com", False)
    assert "ehr_integration" not in org.features


def test_get_organization() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("X", "clinic", "x@x.com", False)
    result = eng.get_organization(org.org_id)
    assert result is not None
    assert result.name == "X"
    assert eng.get_organization("nonexistent") is None


def test_create_provider() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    p = eng.create_provider(org.org_id, "Dr. Smith", "dr@c.com", ["MD"])
    assert p.provider_id
    assert p.org_id == org.org_id


def test_create_provider_invalid_org() -> None:
    eng = EnterpriseSuite()
    with pytest.raises(ValueError):
        eng.create_provider("bad", "Dr. X", "x@x.com", ["MD"])


def test_create_telehealth_session() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    prov = eng.create_provider(org.org_id, "Dr. A", "a@c.com", ["MD"])
    sched = "2026-12-01T15:00:00+00:00"
    s = eng.create_telehealth_session(prov.provider_id, "patient1", "initial", scheduled_time=sched)
    s2 = eng.create_telehealth_session(
        prov.provider_id, "patient1", "initial", scheduled_time=sched
    )
    assert s.session_id
    assert s.status == "scheduled"
    assert urlsplit(s.video_room_url).hostname == "telehealth.fluctara.io"
    assert s.video_room_url != s2.video_room_url
    assert len(s.video_room_url.removeprefix("https://telehealth.fluctara.io/room/")) == 32
    assert eng.get_session(s.session_id) is s
    assert eng.get_session("nonexistent") is None


def test_start_telehealth() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    prov = eng.create_provider(org.org_id, "Dr. A", "a@c.com", ["MD"])
    s = eng.create_telehealth_session(prov.provider_id, "p1", "followup")
    started = eng.start_telehealth(s.session_id)
    assert started.status == "active"
    assert started.started_at is not None


def test_connect_ehr() -> None:
    eng = EnterpriseSuite()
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


def test_connect_ehr_no_baa() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    with pytest.raises(PermissionError):
        eng.connect_ehr(org.org_id, "epic", "c", "s", "https://f.com")


def test_connect_ehr_unsupported() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("C", "clinic", "c@c.com", True)
    with pytest.raises(ValueError):
        eng.connect_ehr(org.org_id, "unknown_ehr", "c", "s", "https://f.com")


def test_list_ehr_systems() -> None:
    eng = EnterpriseSuite()
    systems = eng.list_ehr_systems()
    names = [s["system"] for s in systems]
    assert "epic" in names
    assert "cerner" in names


def test_export_patient_data() -> None:
    eng = EnterpriseSuite()
    result = eng.export_patient_data("p1", "2026-01-01", "2026-02-01")
    assert result["patient_id"] == "p1"
    assert result["format"] == "fhir"
    assert result["resource_count"] == 42
    assert result["data_source"] == "synthetic"
    assert result["download_url"] is None


def test_export_invalid_format() -> None:
    eng = EnterpriseSuite()
    with pytest.raises(ValueError):
        eng.export_patient_data("p1", "2026-01-01", "2026-02-01", fmt="xml")


def test_hipaa_checklist() -> None:
    eng = EnterpriseSuite()
    checklist = eng.get_hipaa_checklist()
    assert "administrative" in checklist
    assert "technical" in checklist
    assert len(checklist["administrative"]) >= 5


def test_org_analytics() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("C", "clinic", "c@c.com", True, seats=10)
    prov = eng.create_provider(org.org_id, "Dr. A", "a@c.com", ["MD"])
    eng.create_telehealth_session(prov.provider_id, "p1", "initial")
    stats = eng.get_org_analytics(org.org_id)
    assert stats["total_providers"] == 1
    assert stats["total_sessions"] == 1
    assert stats["hipaa_compliant"] is True


def test_get_provider() -> None:
    eng = EnterpriseSuite()
    org = eng.create_organization("C", "clinic", "c@c.com", False)
    prov = eng.create_provider(org.org_id, "Dr. A", "a@c.com", ["MD"])
    assert eng.get_provider(prov.provider_id) is prov
    assert eng.get_provider("nonexistent") is None


def test_create_telehealth_session_invalid_provider() -> None:
    eng = EnterpriseSuite()
    with pytest.raises(ValueError):
        eng.create_telehealth_session("bad_provider", "p1", "initial")


def test_start_telehealth_not_found() -> None:
    eng = EnterpriseSuite()
    with pytest.raises(ValueError):
        eng.start_telehealth("bad_session")


def test_connect_ehr_org_not_found() -> None:
    eng = EnterpriseSuite()
    with pytest.raises(ValueError):
        eng.connect_ehr("bad_org", "epic", "c", "s", "https://f.com")


def test_org_analytics_not_found() -> None:
    eng = EnterpriseSuite()
    with pytest.raises(ValueError):
        eng.get_org_analytics("bad_org")
