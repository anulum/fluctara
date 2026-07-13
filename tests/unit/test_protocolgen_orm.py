# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ProtocolGen ORM Engine
"""Tests for the ORM-backed generated-protocol store.

Covers protocol generation, lookup and per-user listing, field updates, the
delete path, and the not-found returns on get and update. Each test runs
against a fresh in-memory SQLite database via the PersistentEngineMixin.
"""

from __future__ import annotations

import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.protocolgen.orm_protocols import ORMGeneratedProtocolStore


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _engine() -> ORMGeneratedProtocolStore:
    return ORMGeneratedProtocolStore(db=_db())


class TestORMProtocolGen:
    def test_generate_and_lookup(self):
        eng = _engine()
        p = eng.generate_protocol("u1", "focus", 45.0, parameters={"hz": 10})
        pid = p["protocol_id"]
        assert p["status"] == "generated"
        assert p["duration_min"] == 45.0
        assert eng.get_protocol(pid)["target"] == "focus"
        assert len(eng.list_protocols(user_id="u1")) == 1

    def test_update_and_delete(self):
        eng = _engine()
        pid = eng.generate_protocol("u1", "focus")["protocol_id"]
        updated = eng.update_protocol(pid, target="relaxation")
        assert updated["target"] == "relaxation"
        assert "updated_at" in updated
        assert eng.delete_protocol(pid) is True
        assert eng.get_protocol(pid) is None

    def test_not_found_paths(self):
        eng = _engine()
        assert eng.get_protocol("bad") is None
        assert eng.update_protocol("bad", target="x") is None
        assert eng.delete_protocol("bad") is False


class TestORMProtocolGenPerformance:
    """Protocol generation persists on the protocol-builder path."""

    def test_generate_budget(self):
        eng = _engine()
        start = time.perf_counter()
        for _i in range(300):
            eng.generate_protocol("u1", "focus", 30.0)
        eng.list_protocols(user_id="u1", limit=50)
        elapsed = time.perf_counter() - start
        assert elapsed < 6.0, f"protocolgen orm too slow: {elapsed:.3f}s"
