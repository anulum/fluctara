# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Protocol Gen Compat Routes Tests
"""Integration tests for the 15 /api/v3/ai-gen/* standalone-compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.aigencompat as gen_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller; ai-gen state is module-global.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    gen_module._blueprints.clear()
    gen_module._templates.clear()
    gen_module._outcomes.clear()


class TestAIGenStatus:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "ai-protocol-gen"
        assert body["phase"] == 55
        assert body["blueprint_count"] == 0
        assert "focus" in body["supported_goals"]


class TestBlueprintGeneration:
    def test_generate_focus_blueprint(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "focus", "duration_sec": 1800},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "focus"
        assert body["duration_sec"] == 1800
        assert len(body["stages"]) == 3
        # Durations sum to 1800
        assert sum(s["duration_sec"] for s in body["stages"]) == 1800
        assert body["status"] == "draft"

    def test_generate_every_goal(self, client: TestClient) -> None:
        for goal in (
            "focus",
            "relaxation",
            "sleep",
            "meditation",
            "creativity",
            "energy",
            "stress_relief",
            "recovery",
        ):
            r = client.post(
                "/api/v3/ai-gen/generate",
                json={"user_id": "u", "goal": goal},
            )
            assert r.status_code == 200
            assert r.json()["goal"] == goal

    def test_generate_invalid_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "BOGUS"},
        )
        assert r.status_code == 400

    def test_generate_with_context(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/generate",
            json={
                "user_id": "u",
                "goal": "focus",
                "duration_sec": 600,
                "context": {"mood": "productive"},
            },
        )
        assert r.json()["context"] == {"mood": "productive"}

    def test_generate_duration_out_of_range(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "focus", "duration_sec": 99999},
        )
        assert r.status_code == 422


class TestGenerateFromTemplate:
    def test_template_not_found(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/generate/from-template",
            json={"user_id": "u", "template_id": "nonexistent"},
        )
        assert r.status_code == 404

    def test_generate_from_existing_template(self, client: TestClient) -> None:
        tpl = client.post(
            "/api/v3/ai-gen/templates",
            json={"name": "My Focus", "goal": "focus", "duration_sec": 1200},
        )
        template_id = tpl.json()["template_id"]
        r = client.post(
            "/api/v3/ai-gen/generate/from-template",
            json={"user_id": "u", "template_id": template_id, "context": {"k": 1}},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["template_id"] == template_id
        assert body["duration_sec"] == 1200
        assert body["context"] == {"k": 1}


class TestBlueprintListAndLookup:
    def test_list_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/blueprints")
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_list_filter_by_user(self, client: TestClient) -> None:
        # Each blueprint is owned by the token that generated it.
        client.post("/api/v3/ai-gen/generate", json={"goal": "focus"})
        _as("bob").post("/api/v3/ai-gen/generate", json={"goal": "sleep"})
        r = client.get("/api/v3/ai-gen/blueprints?user_id=test_user")
        assert r.json()["count"] == 1
        assert r.json()["blueprints"][0]["user_id"] == "test_user"

    def test_list_filter_by_status(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "focus"},
        )
        bp_id = gen.json()["blueprint_id"]
        client.post(f"/api/v3/ai-gen/blueprints/{bp_id}/activate")
        r = client.get("/api/v3/ai-gen/blueprints?status=active")
        assert r.json()["count"] == 1

    def test_list_invalid_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/blueprints?status=BOGUS")
        assert r.status_code == 400

    def test_get_blueprint(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "focus"},
        )
        bp_id = gen.json()["blueprint_id"]
        r = client.get(f"/api/v3/ai-gen/blueprints/{bp_id}")
        assert r.status_code == 200
        assert r.json()["blueprint_id"] == bp_id

    def test_get_blueprint_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/blueprints/nonexistent")
        assert r.status_code == 404


class TestBlueprintLifecycle:
    def test_activate_draft(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "focus"},
        )
        bp_id = gen.json()["blueprint_id"]
        r = client.post(f"/api/v3/ai-gen/blueprints/{bp_id}/activate")
        assert r.status_code == 200
        assert r.json()["status"] == "active"

    def test_activate_already_active(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "focus"},
        )
        bp_id = gen.json()["blueprint_id"]
        client.post(f"/api/v3/ai-gen/blueprints/{bp_id}/activate")
        # Second activation should fail — not in draft anymore
        r = client.post(f"/api/v3/ai-gen/blueprints/{bp_id}/activate")
        assert r.status_code == 400

    def test_activate_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/ai-gen/blueprints/nonexistent/activate")
        assert r.status_code == 400

    def test_archive(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "u", "goal": "focus"},
        )
        bp_id = gen.json()["blueprint_id"]
        r = client.post(f"/api/v3/ai-gen/blueprints/{bp_id}/archive")
        assert r.status_code == 200
        assert r.json()["status"] == "archived"

    def test_archive_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/ai-gen/blueprints/nonexistent/archive")
        assert r.status_code == 404


class TestTemplates:
    def test_create_template(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/templates",
            json={
                "name": "My Template",
                "goal": "meditation",
                "duration_sec": 600,
                "description": "Short meditation",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "My Template"
        assert "template_id" in body

    def test_create_template_invalid_goal(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/templates",
            json={"name": "X", "goal": "BOGUS"},
        )
        assert r.status_code == 400

    def test_list_templates(self, client: TestClient) -> None:
        client.post(
            "/api/v3/ai-gen/templates",
            json={"name": "A", "goal": "focus"},
        )
        client.post(
            "/api/v3/ai-gen/templates",
            json={"name": "B", "goal": "relaxation"},
        )
        r = client.get("/api/v3/ai-gen/templates")
        assert r.json()["count"] == 2

    def test_list_templates_filter_by_goal(self, client: TestClient) -> None:
        client.post(
            "/api/v3/ai-gen/templates",
            json={"name": "A", "goal": "focus"},
        )
        client.post(
            "/api/v3/ai-gen/templates",
            json={"name": "B", "goal": "relaxation"},
        )
        r = client.get("/api/v3/ai-gen/templates?goal=focus")
        assert r.json()["count"] == 1

    def test_list_templates_invalid_goal_filter(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/templates?goal=BOGUS")
        assert r.status_code == 400

    def test_get_template(self, client: TestClient) -> None:
        tpl = client.post(
            "/api/v3/ai-gen/templates",
            json={"name": "A", "goal": "focus"},
        )
        tpl_id = tpl.json()["template_id"]
        r = client.get(f"/api/v3/ai-gen/templates/{tpl_id}")
        assert r.status_code == 200
        assert r.json()["template_id"] == tpl_id

    def test_get_template_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/templates/nonexistent")
        assert r.status_code == 404


class TestOutcomes:
    def _seed_blueprint(self, client: TestClient, user: str = "u", goal: str = "focus") -> str:
        gen = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": user, "goal": goal},
        )
        bp_id: str = gen.json()["blueprint_id"]
        return bp_id

    def test_record_outcome(self, client: TestClient) -> None:
        bp_id = self._seed_blueprint(client)
        r = client.post(
            "/api/v3/ai-gen/outcomes",
            json={
                "blueprint_id": bp_id,
                "user_id": "u",
                "rating": 4,
                "completed": True,
                "notes": "Good",
            },
        )
        assert r.status_code == 200
        assert r.json()["rating"] == 4

    def test_record_outcome_unknown_blueprint(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": "nonexistent", "user_id": "u", "rating": 3},
        )
        assert r.status_code == 404

    def test_list_outcomes_all(self, client: TestClient) -> None:
        bp_id = self._seed_blueprint(client)
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_id, "user_id": "u", "rating": 5},
        )
        r = client.get("/api/v3/ai-gen/outcomes")
        assert r.json()["count"] == 1

    def test_list_outcomes_filter_by_user(self, client: TestClient) -> None:
        bob = _as("bob")
        bp_a = self._seed_blueprint(client)
        bp_b = self._seed_blueprint(bob)
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_a, "rating": 4},
        )
        bob.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_b, "rating": 2},
        )
        # Each outcome is owned by the token that recorded it.
        r = client.get("/api/v3/ai-gen/outcomes?user_id=test_user")
        assert r.json()["count"] == 1

    def test_list_outcomes_filter_by_blueprint(self, client: TestClient) -> None:
        bp_id = self._seed_blueprint(client)
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_id, "user_id": "u", "rating": 5},
        )
        r = client.get(f"/api/v3/ai-gen/outcomes?blueprint_id={bp_id}")
        assert r.json()["count"] == 1

    def test_efficacy_summary_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/outcomes/efficacy?user_id=ghost")
        body = r.json()
        assert body["sample_count"] == 0
        assert body["best_goal"] is None

    def test_efficacy_summary_with_data(self, client: TestClient) -> None:
        bp_focus = self._seed_blueprint(client, user="alice", goal="focus")
        bp_relax = self._seed_blueprint(client, user="alice", goal="relaxation")
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_focus, "user_id": "alice", "rating": 5},
        )
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_relax, "user_id": "alice", "rating": 3},
        )
        r = client.get("/api/v3/ai-gen/outcomes/efficacy?user_id=alice")
        body = r.json()
        assert body["sample_count"] == 2
        assert body["best_goal"] == "focus"


class TestUserHistoryAndRecommend:
    def test_history_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/users/ghost/history")
        body = r.json()
        assert body["blueprint_count"] == 0
        assert body["outcome_count"] == 0

    def test_history_with_data(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "alice", "goal": "meditation"},
        )
        bp_id = gen.json()["blueprint_id"]
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_id, "user_id": "alice", "rating": 5},
        )
        r = client.get("/api/v3/ai-gen/users/alice/history")
        body = r.json()
        assert body["blueprint_count"] == 1
        assert body["outcome_count"] == 1
        assert body["blueprints"][0]["goal"] == "meditation"

    def test_recommend_no_history(self, client: TestClient) -> None:
        r = client.get("/api/v3/ai-gen/users/ghost/recommend")
        body = r.json()
        assert body["recommended_goal"] == "relaxation"
        assert body["confidence"] == 0.3

    def test_recommend_with_history(self, client: TestClient) -> None:
        bp_focus = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "alice", "goal": "focus"},
        ).json()["blueprint_id"]
        bp_sleep = client.post(
            "/api/v3/ai-gen/generate",
            json={"user_id": "alice", "goal": "sleep"},
        ).json()["blueprint_id"]
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_focus, "user_id": "alice", "rating": 5},
        )
        client.post(
            "/api/v3/ai-gen/outcomes",
            json={"blueprint_id": bp_sleep, "user_id": "alice", "rating": 2},
        )
        r = client.get("/api/v3/ai-gen/users/alice/recommend")
        body = r.json()
        assert body["recommended_goal"] == "focus"
        assert body["confidence"] > 0.3
