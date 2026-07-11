# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Enterprise ORM
"""Unit tests for the persistent ORMEnterpriseEngine.

Relocated from the dissolved test_orm_batch4.py bucket (the only cover of this ORM
engine — there was no test_enterprise_orm.py) and extended to exercise the reader
methods the bucket left untested (list_organizations, get_license).
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.enterprise.orm_engine import ORMEnterpriseEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_enterprise_organization():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    o = eng.create_organization("Anulum", "u1", plan="pro")
    assert o["name"] == "Anulum"
    oid = o.get("org_id") or o.get("id")
    loaded = eng.get_organization(oid)
    assert loaded is not None
    db.close()


def test_enterprise_list_organizations():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    eng.create_organization("Org A", "u1")
    eng.create_organization("Org B", "u2")
    orgs = eng.list_organizations()
    assert len(orgs) == 2
    db.close()


def test_enterprise_license():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    o = eng.create_organization("Org A", "u1")
    oid = o.get("org_id") or o.get("id")
    lic = eng.issue_license(oid, "enterprise", seats=50)
    assert lic["seats"] == 50
    db.close()


def test_enterprise_get_license():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    o = eng.create_organization("Org A", "u1")
    oid = o.get("org_id") or o.get("id")
    lic = eng.issue_license(oid, "enterprise", seats=10)
    lid = lic.get("license_id") or lic.get("id")
    loaded = eng.get_license(lid)
    assert loaded is not None
    assert eng.get_license("no-such-license") is None
    db.close()


def test_enterprise_usage():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    u = eng.record_usage("org1", "api_calls", 1500.0)
    assert u["metric"] == "api_calls"
    assert len(eng.list_usage()) == 1
    db.close()
