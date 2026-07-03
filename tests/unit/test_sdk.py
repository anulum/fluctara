# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sdk

from __future__ import annotations

from fluctara.sdk.engine import SDKEngine


def test_register_organization():
    eng = SDKEngine()
    org = eng.register_organization("Clinic A", "a@a.com", tier="basic")
    assert org.org_id
    assert org.license_id


def test_get_organization():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    result = eng.get_organization(org.org_id)
    assert result is not None
    assert result["name"] == "X"
    assert eng.get_organization("nonexistent") is None


def test_list_organizations():
    eng = SDKEngine()
    eng.register_organization("A", "a@a.com")
    eng.register_organization("B", "b@b.com")
    assert len(eng.list_organizations()) == 2


def test_update_branding():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    result = eng.update_branding(org.org_id, {"primary_color": "#ff0000"})
    assert result is not None
    assert result["primary_color"] == "#ff0000"
    assert eng.update_branding("nonexistent", {}) is None


def test_get_license():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="professional")
    lic = eng.get_license(org.org_id)
    assert lic is not None
    assert lic["tier"] == "professional"
    assert lic["features"]["custom_branding"] is True


def test_upgrade_license():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="trial")
    new_lic = eng.upgrade_license(org.org_id, "enterprise")
    assert new_lic is not None
    assert new_lic.tier == "enterprise"
    lic = eng.get_license(org.org_id)
    assert lic["tier"] == "enterprise"
    assert eng.upgrade_license("nonexistent", "basic") is None


def test_validate_api_key():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    lic = eng.get_license(org.org_id)
    result = eng.validate_api_key(lic["api_key"])
    assert result["valid"] is True
    assert result["org_id"] == org.org_id
    invalid = eng.validate_api_key("bad_key")
    assert invalid["valid"] is False


def test_add_clinician():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com", "neurology")
    assert c is not None
    assert c.specialty == "neurology"
    assert eng.add_clinician("nonexistent", "Dr. B", "b@x.com") is None


def test_clinician_limit():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="trial")
    eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    assert eng.add_clinician(org.org_id, "Dr. B", "b@x.com") is None


def test_list_clinicians():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    eng.add_clinician(org.org_id, "Dr. B", "b@x.com")
    assert len(eng.list_clinicians(org.org_id)) == 2


def test_deactivate_clinician():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    deactivated = eng.deactivate_clinician(c.clinician_id)
    assert deactivated is not None
    assert deactivated.active is False


def test_get_clinician_org():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    assert eng.get_clinician_org(c.clinician_id) == org.org_id
    assert eng.get_clinician_org("nonexistent") is None


def test_add_patient():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    p = eng.add_patient(org.org_id, c.clinician_id, "PT-001")
    assert p is not None
    assert p.identifier == "PT-001"
    assert eng.add_patient("bad", "bad", "PT") is None


def test_list_patients():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    eng.add_patient(org.org_id, c.clinician_id, "PT-001")
    eng.add_patient(org.org_id, c.clinician_id, "PT-002")
    all_p = eng.list_patients(org.org_id)
    assert len(all_p) == 2
    by_c = eng.list_patients(org.org_id, clinician_id=c.clinician_id)
    assert len(by_c) == 2


def test_assign_protocol():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    p = eng.add_patient(org.org_id, c.clinician_id, "PT-001")
    result = eng.assign_protocol(p.patient_id, "proto-focus")
    assert result is not None
    assert "proto-focus" in result.protocol_ids
    assert eng.assign_protocol("bad", "proto-x") is None


def test_get_patient_org():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    p = eng.add_patient(org.org_id, c.clinician_id, "PT-001")
    assert eng.get_patient_org(p.patient_id) == org.org_id
    assert eng.get_patient_org("nonexistent") is None


def test_record_usage_and_summary():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    eng.record_usage(org.org_id, "session_start")
    eng.record_usage(org.org_id, "session_start")
    eng.record_usage(org.org_id, "session_end")
    summary = eng.get_usage_summary(org.org_id)
    assert summary["total_events"] == 3
    assert summary["by_type"]["session_start"] == 2


def test_create_widget():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    w = eng.create_widget(org.org_id, "session_player", title="Player")
    assert w is not None
    assert w.widget_type == "session_player"
    assert eng.create_widget("nonexistent", "x") is None


def test_list_widgets():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    eng.create_widget(org.org_id, "session_player")
    eng.create_widget(org.org_id, "progress_tracker")
    assert len(eng.list_widgets(org.org_id)) == 2


def test_get_widget_org():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    w = eng.create_widget(org.org_id, "session_player")
    assert eng.get_widget_org(w.widget_id) == org.org_id
    assert eng.get_widget_org("nonexistent") is None


def test_generate_embed_code():
    eng = SDKEngine()
    org = eng.register_organization("X", "x@x.com")
    w = eng.create_widget(org.org_id, "session_player")
    embed = eng.generate_embed_code(w.widget_id)
    assert embed is not None
    assert "fluctara-widget" in embed["html"]
    assert "iframe" in embed["iframe"]
    assert eng.generate_embed_code("nonexistent") is None


def test_get_widget_types():
    eng = SDKEngine()
    types = eng.get_widget_types()
    assert len(types) == 8
    names = [t["type"] for t in types]
    assert "session_player" in names


def test_list_protocols():
    eng = SDKEngine()
    protocols = eng.list_protocols()
    assert len(protocols) == 6
    result = eng.get_protocol("proto-focus")
    assert result is not None
    assert eng.get_protocol("nonexistent") is None
