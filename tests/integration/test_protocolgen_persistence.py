# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol-Generation Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/protocolgen`` surface.

The point of Tier 4.1 wiring: a generated session blueprint (with its staged
schedule and status), a generation template, and a recorded outcome written
through the HTTP routes must land in the ORM ``GenericStore`` (engine
``"protocolgen"``) and be served back by a *different* ``BlueprintGenerator``
instance on a *different* session bound to the same database — the situation
after a process restart. The former module-global in-memory generator lost
everything. Blueprints and outcomes are owner-scoped on the store's ``user_id``
column (a foreign caller is indistinguishable from a missing one); templates are
shared, so their owner column stays NULL.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.protocolgen.blueprints import BlueprintGenerator
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/protocolgen"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_blueprint_and_status_survive_a_restart(self) -> None:
        alice = _as("alice-p")
        bid = alice.post(f"{_BASE}/blueprints", json={"goal": "focus"}).json()["blueprint_id"]
        alice.patch(f"{_BASE}/blueprints/{bid}/status?status=active")

        with _TestSession() as fresh_db:
            revived = BlueprintGenerator(db=fresh_db).get_blueprint(bid, owner="alice-p")
        assert revived is not None
        assert revived["goal"] == "focus"
        assert revived["status"] == "active"
        assert len(revived["stages"]) == 5

    def test_template_survives_and_drives_generation_after_restart(self) -> None:
        alice = _as("alice-p")
        tid = alice.post(
            f"{_BASE}/templates",
            json={
                "name": "T",
                "goal": "sleep",
                "stages": [
                    {"stage": "warmup", "duration_seconds": 60, "target_hz": 10, "intensity": 0.3},
                    {
                        "stage": "deepening",
                        "duration_seconds": 120,
                        "target_hz": 3,
                        "intensity": 0.7,
                    },
                ],
            },
        ).json()["template_id"]

        # A fresh generator on a fresh session reads the persisted template and
        # generates a two-stage blueprint from it.
        with _TestSession() as fresh_db:
            gen = BlueprintGenerator(db=fresh_db)
            assert gen.get_template(tid) is not None
            bp = gen.generate_blueprint(
                "sleep", template_id=tid, duration_seconds=900, user_id="alice-p"
            )
        assert bp.template_id == tid
        assert len(bp.stages) == 2

    def test_outcome_survives_a_restart(self) -> None:
        alice = _as("alice-p")
        bid = alice.post(f"{_BASE}/blueprints", json={"goal": "focus"}).json()["blueprint_id"]
        alice.post(
            f"{_BASE}/outcomes",
            json={"blueprint_id": bid, "completed": True, "self_report_score": 8.0},
        )

        with _TestSession() as fresh_db:
            outcomes = BlueprintGenerator(db=fresh_db).list_outcomes(user_id="alice-p")
        assert len(outcomes) == 1
        assert outcomes[0]["goal"] == "focus"
        assert outcomes[0]["self_report_score"] == 8.0

    def test_owner_columns_blueprint_owned_template_shared(self) -> None:
        alice = _as("alice-p")
        bid = alice.post(f"{_BASE}/blueprints", json={"goal": "sleep"}).json()["blueprint_id"]
        tid = alice.post(
            f"{_BASE}/templates",
            json={"name": "T", "goal": "sleep", "stages": [{"duration_seconds": 1}]},
        ).json()["template_id"]
        with _TestSession() as db:
            bp_row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "protocolgen",
                    GenericStore.entity_type == "blueprint",
                    GenericStore.entity_id == bid,
                )
                .one()
            )
            tpl_row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "protocolgen",
                    GenericStore.entity_type == "template",
                    GenericStore.entity_id == tid,
                )
                .one()
            )
        assert bp_row.user_id == "alice-p"  # blueprints are per-user
        assert tpl_row.user_id is None  # templates are shared

    def test_listing_owner_scoped_newest_first(self) -> None:
        alice = _as("alice-p")
        first = alice.post(f"{_BASE}/blueprints", json={"goal": "focus"}).json()["blueprint_id"]
        second = alice.post(f"{_BASE}/blueprints", json={"goal": "sleep"}).json()["blueprint_id"]
        _as("mallory-p").post(f"{_BASE}/blueprints", json={"goal": "focus"})

        listed = alice.get(f"{_BASE}/blueprints").json()["blueprints"]
        ids = [b["blueprint_id"] for b in listed]
        assert ids == [second, first]  # only alice's, newest first

    def test_foreign_access_is_indistinguishable_from_missing(self) -> None:
        alice = _as("alice-p")
        bid = alice.post(f"{_BASE}/blueprints", json={"goal": "focus"}).json()["blueprint_id"]
        mallory = _as("mallory-p")
        assert mallory.get(f"{_BASE}/blueprints/{bid}").status_code == 404
        assert mallory.get(f"{_BASE}/blueprints/{bid}/status").status_code == 404
        assert mallory.patch(f"{_BASE}/blueprints/{bid}/status?status=archived").status_code == 404
        assert mallory.get(f"{_BASE}/blueprints").json()["blueprints"] == []
        # An outcome recorded by a foreigner against alice's blueprint leaks no goal.
        leaked = mallory.post(
            f"{_BASE}/outcomes",
            json={"blueprint_id": bid, "completed": True, "self_report_score": 5.0},
        ).json()
        assert leaked["goal"] == "unknown"
        # The owner's blueprint is untouched and still theirs.
        assert alice.get(f"{_BASE}/blueprints/{bid}").json()["status"] == "ready"
