# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Generation Route Contract Tests
"""Exercise the protocol generator over HTTP with independent SQLite sessions."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.protocolgen.blueprints import BlueprintGenerator

_BASE = "/api/v1/protocolgen"


@pytest.fixture(autouse=True)
def _database(app: FastAPI) -> Iterator[Engine]:
    """Give each test an isolated store and open a fresh session for each request."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    previous = app.dependency_overrides.copy()

    def sessions() -> Iterator[Session]:
        """Close the request session after the response."""
        with Session(engine) as db:
            yield db

    try:
        Base.metadata.tables["generic_store"].create(engine)
        app.dependency_overrides[get_db] = sessions
        yield engine
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        engine.dispose()


def _as(app: FastAPI, user_id: str = "pg-user") -> TestClient:
    """Use the application's authentication path with a distinct caller."""
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, get_auth_secret())}"
    return client


class TestGoalCatalogue:
    """Check the built-in goal catalogue."""

    def test_goals_include_custom_with_no_stages(self, app: FastAPI) -> None:
        """Distinguish the custom entry from goals with predefined stages."""
        goals = _as(app).get(f"{_BASE}/goals").json()["goals"]
        by_goal = {g["goal"]: g["stages"] for g in goals}
        assert {"relaxation", "focus", "sleep"} <= set(by_goal)
        # custom carries no stage profile.
        assert by_goal["custom"] == 0
        assert by_goal["focus"] == 5


class TestBlueprints:
    """Verify generated plans and their stored state."""

    def test_generate_lists_and_status_alias(self, app: FastAPI) -> None:
        """Poll the status of a ready plan owned by the requesting account."""
        cm = _as(app, "alice")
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

    def test_template_driven_blueprint_takes_template_goal(self, app: FastAPI) -> None:
        """Take the goal from the selected shared template."""
        cm = _as(app)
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

    def test_read_and_change_status(self, app: FastAPI) -> None:
        """Expose updated state through both full and status-only reads."""
        client = _as(app)
        bp = client.post(f"{_BASE}/blueprints", json={"goal": "focus"}).json()
        url = f"{_BASE}/blueprints/{bp['blueprint_id']}"
        assert client.get(url).json() == bp
        changed = client.patch(url + "/status", params={"status": "active"})
        assert changed.status_code == 200 and changed.json()["status"] == "active"
        assert client.get(url).json()["status"] == "active"
        assert client.get(url + "/status").json()["status"] == "active"

    def test_missing_plan_has_no_status(self, app: FastAPI) -> None:
        """Return 404 for an absent plan without creating a status record."""
        client = _as(app)
        url = f"{_BASE}/blueprints/missing"
        assert client.get(url).status_code == 404
        assert client.get(url + "/status").status_code == 404
        assert client.patch(url + "/status", params={"status": "active"}).status_code == 404
        assert client.get(f"{_BASE}/blueprints").json()["blueprints"] == []

    @pytest.mark.parametrize("seconds", [0, -1, True, 10**400])
    def test_unusable_session_duration(self, app: FastAPI, seconds: int) -> None:
        """Do not store a plan when the duration cannot produce a schedule."""
        client = _as(app)
        url = f"{_BASE}/blueprints"
        assert (
            client.post(url, json={"goal": "focus", "duration_seconds": seconds}).status_code == 422
        )
        assert client.get(url).json()["blueprints"] == []


class TestTemplates:
    """Check template discovery and lookup."""

    def test_create_list_filter_and_get(self, app: FastAPI) -> None:
        """Filter shared templates and retrieve a matching record by ID."""
        cm = _as(app)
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

    def test_missing_template_is_404(self, app: FastAPI) -> None:
        """Return 404 when the requested template is missing."""
        assert _as(app).get(f"{_BASE}/templates/nope").status_code == 404

    @pytest.mark.parametrize(
        "weights", [[None], ["10"], [False], [1, -1], [0, 0], [10**400], [1e308, 1e308], []]
    )
    def test_invalid_weights_leave_no_record(self, app: FastAPI, weights: list[object]) -> None:
        """Validate every stage and the total before making a template available."""
        client = _as(app)
        url = f"{_BASE}/templates"
        stages = [{"duration_seconds": value} for value in weights]
        response = client.post(url, json={"name": "Invalid", "goal": "sleep", "stages": stages})
        assert response.status_code == 422
        assert client.get(url).json()["templates"] == []

    def test_legacy_invalid_template(self, app: FastAPI, _database: Engine) -> None:
        """Refuse a previously stored invalid weight without creating a partial plan."""
        template = {"template_id": "old", "goal": "focus", "stages": [{"duration_seconds": "bad"}]}
        with Session(_database) as db:
            db.add(
                GenericStore(
                    engine="protocolgen",
                    entity_type="template",
                    entity_id="old",
                    data_json=json.dumps(template),
                )
            )
            db.commit()
        client = _as(app)
        response = client.post(f"{_BASE}/blueprints", json={"goal": "focus", "template_id": "old"})
        assert response.status_code == 422
        assert client.get(f"{_BASE}/blueprints").json()["blueprints"] == []
        assert client.post("/quick-generate", json={"template_id": "old"}).status_code == 422
        assert client.get(f"{_BASE}/blueprints").json()["blueprints"] == []
        assert client.get(f"{_BASE}/templates/old").json() == template

    def test_fractional_and_default_weights(self, app: FastAPI) -> None:
        """Mix omitted and fractional weights while preserving explicit zero stages."""
        client = _as(app)
        stages = [{}, {"duration_seconds": 0.5}, {"duration_seconds": 0}]
        template = client.post(
            f"{_BASE}/templates", json={"name": "Mixed", "goal": "sleep", "stages": stages}
        ).json()
        plan = client.post(
            f"{_BASE}/blueprints",
            json={"goal": "custom", "duration_seconds": 90, "template_id": template["template_id"]},
        ).json()
        assert [s["duration_seconds"] for s in plan["stages"]] == [60, 30, 0]

    def test_decimal_weights_preserve_equal_stage_lengths(self, app: FastAPI) -> None:
        """Split a 1600-second plan into sixteen equal stages without losing a second per stage."""
        client = _as(app)
        template = client.post(
            f"{_BASE}/templates",
            json={
                "name": "Equal",
                "goal": "focus",
                "stages": [{"duration_seconds": 0.1} for _ in range(16)],
            },
        ).json()
        plan = client.post(
            f"{_BASE}/blueprints",
            json={
                "goal": "focus",
                "duration_seconds": 1600,
                "template_id": template["template_id"],
            },
        ).json()
        assert [stage["duration_seconds"] for stage in plan["stages"]] == [100] * 16


class TestOutcomesAndEfficacy:
    """Verify reports and rankings against persisted inputs."""

    def test_record_and_list_outcome(self, app: FastAPI) -> None:
        """Read back the saved outcome with its blueprint goal."""
        cm = _as(app, "alice")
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

    def test_efficacy_empty_then_populated(self, app: FastAPI) -> None:
        """Replace the neutral score with the first completed self-report."""
        cm = _as(app, "alice")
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

    def test_recommendations_rank_non_custom_goals(self, app: FastAPI) -> None:
        """Return the seven profiled goals in descending score order."""
        recs = _as(app).get(f"{_BASE}/recommendations").json()["recommendations"]
        goals = [r["goal"] for r in recs]
        # custom is excluded; the seven profiled goals are ranked.
        assert "custom" not in goals
        assert len(recs) == 7
        scores = [r["predicted_score"] for r in recs]
        assert scores == sorted(scores, reverse=True)

    def test_ranked_scores_use_one_history_read(self, app: FastAPI, _database: Engine) -> None:
        """Count real store queries and compare every ranked goal with its individual score."""
        with Session(_database) as db:
            generator = BlueprintGenerator(db)
            for owner, goal, completed, score in [
                ("alice", "focus", True, 8.0),
                ("alice", "sleep", True, 3.0),
                ("alice", "focus", True, 10.0),
                ("alice", "focus", False, 0.0),
                ("bob", "focus", True, 1.0),
                ("alice", "custom", True, 10.0),
            ]:
                key = generator.generate_blueprint(goal, user_id=owner).blueprint_id
                generator.record_outcome(key, owner, completed, score, owner=owner)
            assert generator.predict_efficacy("focus")["sample_size"] == 3
        reads: list[str] = []

        def observe(
            _conn: object,
            _cursor: object,
            statement: str,
            _params: object,
            _context: object,
            _many: bool,
        ) -> None:
            """Record the SQL executed during a single request."""
            reads.append(statement)

        client = _as(app, "alice")
        event.listen(_database, "before_cursor_execute", observe)
        try:
            ranked = client.get(f"{_BASE}/recommendations").json()["recommendations"]
        finally:
            event.remove(_database, "before_cursor_execute", observe)
        assert len([s for s in reads if "generic_store" in s and s.startswith("SELECT")]) == 1
        assert ranked[0] == {
            "goal": "focus",
            "predicted_score": 9.0,
            "confidence": 0.1,
            "sample_size": 2,
        }
        assert ranked[-1]["goal"] == "sleep"
        assert len(ranked) == 7
        for item in ranked:
            assert item == client.get(f"{_BASE}/efficacy/{item['goal']}").json()

    def test_negative_elapsed_time_is_rejected(self, app: FastAPI) -> None:
        """Never include a negative elapsed duration in a stored outcome."""
        client = _as(app)
        url = f"{_BASE}/outcomes"
        response = client.post(
            url,
            json={
                "blueprint_id": "missing",
                "completed": False,
                "self_report_score": 2,
                "duration_actual": -1,
            },
        )
        assert response.status_code == 422
        assert client.get(url).json()["outcomes"] == []


class TestAuthContract:
    """Require a signed-in caller for the protocol generator."""

    def test_surface_requires_authentication(self, app: FastAPI) -> None:
        """Reject anonymous catalogue, recommendation and generation requests."""
        anon = TestClient(app)
        assert anon.get(f"{_BASE}/goals").status_code == 401
        assert anon.get(f"{_BASE}/recommendations").status_code == 401
        assert anon.post(f"{_BASE}/blueprints", json={"goal": "focus"}).status_code == 401
