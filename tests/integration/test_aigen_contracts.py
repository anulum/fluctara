# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session plan and rating contracts
"""Exercise catalogue plans, completed ratings and private account limits."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import aigencompat as plans
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

ROOT = "/api/v3/ai-gen"


@pytest.fixture
def account() -> Iterator[tuple[TestClient, str]]:
    """Authenticate a fresh caller and remove its in-process plans on exit."""
    uid = uuid4().hex
    client = TestClient(
        create_app(), headers={"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}
    )
    try:
        yield client, uid
    finally:
        plans.erase_user_data(uid)
        client.close()


def test_incomplete_sessions_remain_in_history_only(account: tuple[TestClient, str]) -> None:
    """Keep an incomplete rating out of both ranked views."""
    client, uid = account
    bp = client.post(f"{ROOT}/generate", json={"goal": "focus"}).raise_for_status().json()
    outcome = {"blueprint_id": bp["blueprint_id"], "rating": 5, "completed": False}
    client.post(f"{ROOT}/outcomes", json=outcome).raise_for_status()
    assert client.get(f"{ROOT}/users/{uid}/history").json()["outcome_count"] == 1
    assert client.get(f"{ROOT}/outcomes").json()["outcomes"][0]["completed"] is False
    assert client.get(f"{ROOT}/outcomes/efficacy").json()["sample_count"] == 0
    choice = client.get(f"{ROOT}/users/{uid}/recommend").json()
    assert (choice["recommended_goal"], choice["rated_sessions"]) == ("relaxation", 0)


def test_close_means_rank_before_rounding(account: tuple[TestClient, str]) -> None:
    """Distinguish 49/12 from 53/13 even though each displays as 4.08."""
    client, uid = account
    for goal, count in [("focus", 12), ("sleep", 13)]:
        bp = client.post(f"{ROOT}/generate", json={"goal": goal}).raise_for_status().json()
        for rating in [5] + [4] * (count - 1):
            client.post(
                f"{ROOT}/outcomes", json={"blueprint_id": bp["blueprint_id"], "rating": rating}
            ).raise_for_status()
    summary = client.get(f"{ROOT}/outcomes/efficacy").json()
    choice = client.get(f"{ROOT}/users/{uid}/recommend").json()
    assert summary["mean_rating_by_goal"] == {"focus": 4.08, "sleep": 4.08}
    assert summary["best_rated_goal"] == choice["recommended_goal"] == "focus"
    assert summary["sample_count"] == choice["rated_sessions"] == 25


@pytest.mark.parametrize("route", ["generate", "generate/from-template", "templates"])
def test_readings_stay_out_of_generation_fields(
    account: tuple[TestClient, str], route: str
) -> None:
    """Accept ordinary context and reject a body reading before storing a plan."""
    client, _ = account
    seed = {"name": "Night", "goal": "sleep"}
    template = client.post(f"{ROOT}/templates", json=seed).raise_for_status().json()
    fields = {"template_id": template["template_id"]} if route.endswith("from-template") else seed
    key = "stage_overrides" if route == "templates" else "context"
    before = client.get(f"{ROOT}/status").json()
    response = client.post(f"{ROOT}/{route}", json={**fields, key: {" HeartRate ": 70}})
    assert response.status_code == 422
    assert client.get(f"{ROOT}/status").json() == before
    client.post(f"{ROOT}/{route}", json={**fields, key: {"room": "quiet"}}).raise_for_status()


def test_withdrawal_removes_only_readings(account: tuple[TestClient, str]) -> None:
    """Exercise the real consent API and preserve the caller's rating."""
    client, _ = account
    bp = client.post(f"{ROOT}/generate", json={"goal": "focus"}).raise_for_status().json()
    row = {"blueprint_id": bp["blueprint_id"], "rating": 3, "metrics": {"hrv": 45, "minutes": 10}}
    assert client.post(f"{ROOT}/outcomes", json=row).status_code == 403
    client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    ).raise_for_status()
    client.post(f"{ROOT}/outcomes", json=row).raise_for_status()
    other = uuid4().hex
    headers = {"Authorization": f"Bearer {create_token(other, _AUTH_SECRET)}"}
    other_bp = (
        client.post(f"{ROOT}/generate", headers=headers, json={"goal": "sleep"})
        .raise_for_status()
        .json()
    )
    consent = "/api/v1/privacy/consent"
    withdrawal = consent + "/withdraw/PUR-BIOMETRIC"
    try:
        client.post(
            consent, headers=headers, json={"purpose": "PUR-BIOMETRIC", "granted": True}
        ).raise_for_status()
        client.post(
            f"{ROOT}/outcomes",
            headers=headers,
            json={**row, "blueprint_id": other_bp["blueprint_id"]},
        ).raise_for_status()
        client.post(withdrawal).raise_for_status()
        saved = client.get(f"{ROOT}/outcomes").json()["outcomes"][0]
        assert (saved["rating"], saved["metrics"]) == (3, {"minutes": 10})
        retained = client.get(f"{ROOT}/outcomes", headers=headers).json()["outcomes"]
        assert retained[0]["metrics"] == row["metrics"]
    finally:
        client.post(withdrawal, headers=headers).raise_for_status()
        plans.erase_user_data(other)


def test_account_limits_with_competing_writers(account: tuple[TestClient, str]) -> None:
    """Fill production stores via public handlers and compete for each last slot over HTTP."""
    client, uid = account
    template = plans.CreateTemplateRequest(
        name="Focus", goal="focus", duration_sec=1800, description=""
    )
    for _ in range(plans.MAX_TEMPLATES - 1):
        plans.create_template(template, uid)
    request = plans.GenerateRequest(goal="focus", duration_sec=1800)
    bp = plans.generate_blueprint(request, uid)
    for _ in range(plans.MAX_BLUEPRINTS - 2):
        plans.generate_blueprint(request, uid)
    outcome = plans.RecordOutcomeRequest(blueprint_id=bp["blueprint_id"], rating=4, notes="")
    for _ in range(plans.MAX_OUTCOMES - 1):
        plans.record_outcome(outcome, uid)
    for route, body in [
        ("templates", template.model_dump()),
        ("generate", request.model_dump()),
        ("outcomes", outcome.model_dump()),
    ]:
        barrier = Barrier(6, timeout=120)

        def submit(
            index: int,
            path: str = route,
            start: Barrier = barrier,
            payload: dict[str, object] = body,
        ) -> int:
            """Release all requests together and collect their actual response codes."""
            start.wait()
            return client.post(f"{ROOT}/{path}", json=payload).status_code

        with ThreadPoolExecutor(max_workers=6) as pool:
            assert sorted(pool.map(submit, range(6))) == [200] + [409] * 5


def test_openapi_describes_all_plan_operations(account: tuple[TestClient, str]) -> None:
    """Check the deployed schema for a description on every plan operation."""
    client, _ = account
    schema = client.get("/openapi.json").raise_for_status().json()
    operations = [
        op
        for path, methods in schema["paths"].items()
        if path.startswith(ROOT + "/")
        for op in methods.values()
    ]
    assert len(operations) == 15
    assert all(op.get("description") for op in operations)
