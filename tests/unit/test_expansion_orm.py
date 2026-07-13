# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Expansion ORM
"""Unit tests for the persistent ORMExpansionPackStore.

Relocated from the dissolved test_orm_batch5.py bucket (the only cover of this ORM
engine — there was no test_expansion_orm.py) and extended to cover get_pack and
uninstall_pack.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.expansion.orm_packs import ORMExpansionPackStore


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_expansion_pack():
    eng = ORMExpansionPackStore(db=_db())
    p = eng.create_pack("Deep Sleep Pack", "1.0")
    assert p["name"] == "Deep Sleep Pack"
    assert len(eng.list_packs()) == 1


def test_expansion_install():
    eng = ORMExpansionPackStore(db=_db())
    p = eng.create_pack("Focus", "1.0")
    pid = p.get("pack_id") or p.get("id")
    inst = eng.install_pack(pid, "u1")
    assert inst is not None
    assert len(eng.list_installations("u1")) == 1


def test_expansion_get_pack_and_uninstall():
    eng = ORMExpansionPackStore(db=_db())
    p = eng.create_pack("Sleep", "1.0")
    pid = p.get("pack_id") or p.get("id")
    assert eng.get_pack(pid) is not None
    assert eng.get_pack("no-such-pack") is None
    inst = eng.install_pack(pid, "u1")
    iid = inst.get("installation_id") or inst.get("id")
    assert eng.uninstall_pack(iid) is True
    assert eng.uninstall_pack(iid) is False
