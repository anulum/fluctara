# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Generation Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/protocolgen`` functional surface.

The per-user owner confinement of blueprints (a foreign caller reads/mutates a
blueprint id as a 404, an outcome against a foreign blueprint leaks no goal) is
pinned in ``tests/integration/test_byid_owner_authz.py``; this file pins the
functional/catalogue contract. Drives the real in-memory ``BlueprintGenerator``
through ``TestClient`` (no mocks; the module is in-memory only — see the finding
below): the goal catalogue, blueprint generation + listing + the status-poll
alias, the template lifecycle (create/list/filter/get + 404), template-driven
blueprint generation, outcome recording + listing, efficacy prediction (empty and
populated), goal recommendations, and the auth contract (non-exempt prefix -> 401
anonymous). The engine singleton is reset per test.

Finding pinned by omission (logged, not fixed): every route uses the in-memory
``BlueprintGenerator`` singleton — the ORM ``_engine`` factory was dead (no route
depended on it) and is removed here; the surface therefore persists nothing across
a restart, mirroring the hub/globalexp ORM-unwired findings.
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
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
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
def _reset_engine() -> Iterator[None]:
    """Each test starts from an empty protocolgen store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str = "pg-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestGoalCatalogue:
    def test_goals_include_custom_with_no_stages(self) -> None:
        goals = _as().get(f"{_BASE}/goals").json()["goals"]
        by_goal = {g["goal"]: g["stages"] for g in goals}
        assert {"relaxation", "focus", "sleep"} <= set(by_goal)
        # custom carries no stage profile.
        assert by_goal["custom"] == 0
        assert by_goal["focus"] == 5


class TestBlueprints:
    def test_generate_lists_and_status_alias(self) -> None:
        cm = _as("alice")
        bp = cm.post(f"{_BASE}/blueprints", json={"goal": "focus"}).json()
        assert bp["status"] == "ready"
        assert bp["goal"] == "focus"
        assert len(bp["stages"]) == 5
        assert bp["user_id"] == "alice"
        bid = bp["blueprint_id"]
        listed = cm.get(f"{_BASE}/blueprints").json()["blueprints"]
        assert [b["blueprint_id"] for b in listed] == [bid]
        status = cm.get(f"{_BASE}/blueprints/{bid}/status").json()
        assert status == {"blueprint_id": bid, "status": "ready"}

    def test_template_driven_blueprint_takes_template_goal(self) -> None:
        cm = _as()
        tpl = cm.post(
            f"{_BASE}/templates",
            json={
                "name": "Sleep Ritual",
                "goal": "sleep",
                "stages": [{"stage": "warmup", "duration_seconds": 10}],
            },
        ).json()
        bp = cm.post(
            f"{_BASE}/blueprints",
            json={"goal": "ignored-when-templated", "template_id": tpl["template_id"]},
        ).json()
        # The blueprint inherits the template's goal, not the request goal.
        assert bp["goal"] == "sleep"
        assert bp["template_id"] == tpl["template_id"]


class TestTemplates:
    def test_create_list_filter_and_get(self) -> None:
        cm = _as()
        tpl = cm.post(
            f"{_BASE}/templates",
            json={"name": "Calm", "goal": "relaxation", "stages": [{"name": "intro"}]},
        ).json()
        tid = tpl["template_id"]
        assert tpl["name"] == "Calm"
        assert [t["template_id"] for t in cm.get(f"{_BASE}/templates").json()["templates"]] == [tid]
        # goal filter: a non-matching goal yields nothing.
        assert cm.get(f"{_BASE}/templates", params={"goal": "focus"}).json()["templates"] == []
        assert cm.get(f"{_BASE}/templates/{tid}").json()["template_id"] == tid

    def test_missing_template_is_404(self) -> None:
        assert _as().get(f"{_BASE}/templates/nope").status_code == 404


class TestOutcomesAndEfficacy:
    def test_record_and_list_outcome(self) -> None:
        cm = _as("alice")
        bid = cm.post(f"{_BASE}/blueprints", json={"goal": "sleep"}).json()["blueprint_id"]
        rec = cm.post(
            f"{_BASE}/outcomes",
            json={"blueprint_id": bid, "completed": True, "self_report_score": 8.0},
        ).json()
        assert rec["goal"] == "sleep"
        assert rec["completed"] is True
        assert rec["self_report_score"] == 8.0
        listed = cm.get(f"{_BASE}/outcomes").json()["outcomes"]
        assert [o["outcome_id"] for o in listed] == [rec["outcome_id"]]

    def test_efficacy_empty_then_populated(self) -> None:
        cm = _as("alice")
        empty = cm.get(f"{_BASE}/efficacy/focus").json()
        assert empty == {
            "goal": "focus",
            "predicted_score": 5.0,
            "confidence": 0.0,
            "sample_size": 0,
        }
        bid = cm.post(f"{_BASE}/blueprints", json={"goal": "focus"}).json()["blueprint_id"]
        cm.post(
            f"{_BASE}/outcomes",
            json={"blueprint_id": bid, "completed": True, "self_report_score": 9.0},
        )
        populated = cm.get(f"{_BASE}/efficacy/focus").json()
        assert populated["sample_size"] == 1
        assert populated["predicted_score"] == 9.0

    def test_recommendations_rank_non_custom_goals(self) -> None:
        recs = _as().get(f"{_BASE}/recommendations").json()["recommendations"]
        goals = [r["goal"] for r in recs]
        # custom is excluded; the seven profiled goals are ranked.
        assert "custom" not in goals
        assert len(recs) == 7
        scores = [r["predicted_score"] for r in recs]
        assert scores == sorted(scores, reverse=True)


class TestAuthContract:
    def test_surface_requires_authentication(self) -> None:
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/goals").status_code == 401
        assert anon.get(f"{_BASE}/recommendations").status_code == 401
        assert anon.post(f"{_BASE}/blueprints", json={"goal": "focus"}).status_code == 401
