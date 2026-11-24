# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sdk

from __future__ import annotations

from fluctara.sdk.suite import SDKSuite
from tests.unit._optional import must


def test_register_organization() -> None:
    eng = SDKSuite()
    org = eng.register_organization("Clinic A", "a@a.com", tier="basic")
    assert org.org_id
    assert org.license_id


def test_get_organization() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    result = eng.get_organization(org.org_id)
    assert result is not None
    assert result["name"] == "X"
    assert eng.get_organization("nonexistent") is None


def test_list_organizations() -> None:
    eng = SDKSuite()
    eng.register_organization("A", "a@a.com")
    eng.register_organization("B", "b@b.com")
    assert len(eng.list_organizations()) == 2


def test_update_branding() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    result = eng.update_branding(org.org_id, {"primary_color": "#ff0000"})
    assert result is not None
    assert result["primary_color"] == "#ff0000"
    assert eng.update_branding("nonexistent", {}) is None


def test_get_license() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="professional")
    lic = eng.get_license(org.org_id)
    assert lic is not None
    assert lic["tier"] == "professional"
    assert lic["features"]["custom_branding"] is True


def test_upgrade_license() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="trial")
    new_lic = eng.upgrade_license(org.org_id, "enterprise")
    assert new_lic is not None
    assert new_lic.tier == "enterprise"
    lic = eng.get_license(org.org_id)
    assert must(lic)["tier"] == "enterprise"
    assert eng.upgrade_license("nonexistent", "basic") is None


def test_validate_api_key() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    lic = eng.get_license(org.org_id)
    result = eng.validate_api_key(must(lic)["api_key"])
    assert must(result)["valid"] is True
    assert must(result)["org_id"] == org.org_id
    invalid = eng.validate_api_key("bad_key")
    assert must(invalid)["valid"] is False


def test_add_clinician() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com", "neurology")
    assert c is not None
    assert c.specialty == "neurology"
    assert eng.add_clinician("nonexistent", "Dr. B", "b@x.com") is None


def test_clinician_limit() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="trial")
    eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    assert eng.add_clinician(org.org_id, "Dr. B", "b@x.com") is None


def test_list_clinicians() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    eng.add_clinician(org.org_id, "Dr. B", "b@x.com")
    assert len(eng.list_clinicians(org.org_id)) == 2


def test_deactivate_clinician() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    deactivated = eng.deactivate_clinician(must(c).clinician_id)
    assert deactivated is not None
    assert deactivated.active is False


def test_get_clinician_org() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    assert eng.get_clinician_org(must(c).clinician_id) == org.org_id
    assert eng.get_clinician_org("nonexistent") is None


def test_add_patient() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    p = eng.add_patient(org.org_id, must(c).clinician_id, "PT-001")
    assert p is not None
    assert p.identifier == "PT-001"
    assert eng.add_patient("bad", "bad", "PT") is None


def test_list_patients() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    eng.add_patient(org.org_id, must(c).clinician_id, "PT-001")
    eng.add_patient(org.org_id, must(c).clinician_id, "PT-002")
    all_p = eng.list_patients(org.org_id)
    assert len(all_p) == 2
    by_c = eng.list_patients(org.org_id, clinician_id=must(c).clinician_id)
    assert len(by_c) == 2


def test_assign_protocol() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    p = eng.add_patient(org.org_id, must(c).clinician_id, "PT-001")
    result = eng.assign_protocol(must(p).patient_id, "proto-focus")
    assert result is not None
    assert "proto-focus" in result.protocol_ids
    assert eng.assign_protocol("bad", "proto-x") is None


def test_get_patient_org() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com", tier="basic")
    c = eng.add_clinician(org.org_id, "Dr. A", "a@x.com")
    p = eng.add_patient(org.org_id, must(c).clinician_id, "PT-001")
    assert eng.get_patient_org(must(p).patient_id) == org.org_id
    assert eng.get_patient_org("nonexistent") is None


def test_record_usage_and_summary() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    eng.record_usage(org.org_id, "session_start")
    eng.record_usage(org.org_id, "session_start")
    eng.record_usage(org.org_id, "session_end")
    summary = eng.get_usage_summary(org.org_id)
    assert summary["total_events"] == 3
    assert summary["by_type"]["session_start"] == 2


def test_create_widget() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    w = eng.create_widget(org.org_id, "session_player", title="Player")
    assert w is not None
    assert w.widget_type == "session_player"
    assert eng.create_widget("nonexistent", "x") is None


def test_list_widgets() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    eng.create_widget(org.org_id, "session_player")
    eng.create_widget(org.org_id, "progress_tracker")
    assert len(eng.list_widgets(org.org_id)) == 2


def test_get_widget_org() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    w = eng.create_widget(org.org_id, "session_player")
    assert eng.get_widget_org(must(w).widget_id) == org.org_id
    assert eng.get_widget_org("nonexistent") is None


def test_generate_embed_code() -> None:
    eng = SDKSuite()
    org = eng.register_organization("X", "x@x.com")
    w = eng.create_widget(org.org_id, "session_player")
    embed = eng.generate_embed_code(must(w).widget_id)
    assert embed is not None
    assert "fluctara-widget" in embed["html"]
    assert "iframe" in embed["iframe"]
    assert eng.generate_embed_code("nonexistent") is None


def test_get_widget_types() -> None:
    eng = SDKSuite()
    types = eng.get_widget_types()
    assert len(types) == 8
    names = [t["type"] for t in types]
    assert "session_player" in names


def test_list_protocols() -> None:
    eng = SDKSuite()
    protocols = eng.list_protocols()
    assert len(protocols) == 6
    protocols[0]["name"] = "TAMPERED"
    result = must(eng.get_protocol("proto-focus"))
    assert result["name"] == "Focus Enhancement"
    result["name"] = "TAMPERED_AGAIN"
    assert must(eng.get_protocol("proto-focus"))["name"] == "Focus Enhancement"
    assert eng.get_protocol("nonexistent") is None


def test_patient_limit_duplicate_protocol_and_missing_clinician_deactivate() -> None:
    """Patient cap, protocol dedup, clinician org/active checks, key rotation, and HTML escaping."""
    eng = SDKSuite()
    assert eng.deactivate_clinician("missing-clinician") is None

    org = eng.register_organization("Cap Clinic", "cap@example.test", tier="trial")
    other_org = eng.register_organization("Other Clinic", "other@example.test", tier="basic")
    clinician = must(eng.add_clinician(org.org_id, "Dr. Cap", "dr@example.test"))
    # Foreign-org clinician is refused.
    assert eng.add_patient(other_org.org_id, clinician.clinician_id, "PT-CROSS") is None

    lic = must(eng.get_license(org.org_id))
    max_patients = int(lic["features"]["max_patients"])

    first_patient = must(eng.add_patient(org.org_id, clinician.clinician_id, "P-0"))
    for idx in range(1, max_patients):
        assert eng.add_patient(org.org_id, clinician.clinician_id, f"P-{idx}") is not None
    assert eng.add_patient(org.org_id, clinician.clinician_id, "P-overflow") is None

    assigned_once = must(eng.assign_protocol(first_patient.patient_id, "proto-focus"))
    assigned_twice = must(eng.assign_protocol(first_patient.patient_id, "proto-focus"))
    assert assigned_once.protocol_ids == ["proto-focus"]
    assert assigned_twice.protocol_ids == ["proto-focus"]

    # Deactivating a clinician prevents adding new patients even under an upgraded limit.
    old_key = lic["api_key"]
    new_lic = must(eng.upgrade_license(org.org_id, "enterprise"))
    assert eng.validate_api_key(old_key) == {"valid": False}
    assert eng.validate_api_key("sdk_é") == {"valid": False}
    assert eng.validate_api_key(new_lic.api_key)["valid"] is True
    eng.deactivate_clinician(clinician.clinician_id)
    assert eng.add_patient(org.org_id, clinician.clinician_id, "PT-INACTIVE") is None

    # Embed HTML escapes untrusted widget_type markup.
    evil_widget = must(eng.create_widget(org.org_id, '"><script>alert(1)</script>'))
    embed = must(eng.generate_embed_code(evil_widget.widget_id))
    assert "<script>alert(1)</script>" not in embed["html"]
    assert 'data-type="&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;"' in embed["html"]
