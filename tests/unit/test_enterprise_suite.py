# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Enterprise Suite

from __future__ import annotations

from typing import Any

from fluctara.enterprise.suite import EnterpriseSuite


def _eng() -> Any:
    return EnterpriseSuite()


def test_create_org() -> None:
    eng = _eng()
    org = eng.create_organization("Clinic A", "clinic", "admin@clinic.com", True)
    assert org.org_id is not None
    assert org.name == "Clinic A"
    assert org.hipaa_baa_signed is True


def test_list_orgs() -> None:
    eng = _eng()
    eng.create_organization("A", "clinic", "a@a.com", False)
    eng.create_organization("B", "research", "b@b.com", True)
    orgs = [eng.get_organization(oid) for oid in eng._orgs]
    assert len(orgs) == 2


def test_get_org() -> None:
    eng = _eng()
    org = eng.create_organization("X", "clinic", "x@x.com", False)
    found = eng.get_organization(org.org_id)
    assert found is not None
    assert found.name == "X"


def test_get_org_not_found() -> None:
    assert _eng().get_organization("nope") is None


def test_create_provider() -> None:
    eng = _eng()
    org = eng.create_organization("C", "clinic", "c@c.com", True)
    provider = eng.create_provider(
        org.org_id, "Dr. Smith", "dr@c.com", ["MD"], npi_number="NPI-123"
    )
    assert provider.npi_number == "NPI-123"


def test_baa_features() -> None:
    eng = _eng()
    org = eng.create_organization("H", "hospital", "h@h.com", True)
    assert "hipaa_audit_log" in org.features
