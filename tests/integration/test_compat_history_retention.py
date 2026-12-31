# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retention of recommendations, results and notification rules
"""Check process histories through their writers, readers and account-specific totals."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from tests.integration.retention_accounts import LARGE, accounts


def test_a_goal_disappears_when_its_last_outcome_expires(client: TestClient) -> None:
    """Keep learned ratings in the same window as the recommendation history."""
    path = "/api/v3/advanced-ai/learn"
    with accounts(client) as (alice, bob):
        entry = {"user_id": alice.user_id, "protocol": "slow", "goal": "rest", "duration": 5}
        bob.post(f"{path}/session", {**entry, "user_id": bob.user_id, "effectiveness": 81})
        alice.post(f"{path}/session", {**entry, "effectiveness": 1})
        for score in range(16):
            alice.post(f"{path}/session", {**entry, "goal": "focus", "effectiveness": score})
        alice.post(f"{path}/session", {**entry, "effectiveness": 9, "protocol": LARGE}, status=422)
        result = alice.get(f"{path}/patterns/{alice.user_id}")
        assert result["sessions_recorded"] == 16
        assert result["patterns"]["goal_effectiveness"] == {"focus": list(range(16))}
        assert bob.get(f"{path}/patterns/{bob.user_id}")["sessions_recorded"] == 1


def test_ai_generation_counts_variable_map_keys(client: TestClient) -> None:
    """A single key can take up more room than all the mapping's values."""
    path = "/api/v3/ai-gen"
    with accounts(client) as (alice, _):
        created = alice.post(f"{path}/generate", {"goal": "focus"})
        alice.post(f"{path}/generate", {"goal": "focus", "context": {LARGE: 1}}, status=422)
        alice.post(
            f"{path}/templates",
            {"goal": "focus", "name": "short", "stage_overrides": {LARGE: True}},
            status=422,
        )
        alice.post(
            f"{path}/outcomes",
            {"blueprint_id": created["blueprint_id"], "rating": 2, "metrics": {LARGE: 0}},
            status=422,
        )
        state = alice.get(f"{path}/status")
        assert state["blueprint_count"] == 1
        assert state["template_count"] == state["outcome_count"] == 0


@pytest.mark.usefixtures("pro_members")
def test_analytics_session_and_goal_refusals_leave_prior_history(client: TestClient) -> None:
    """Reject long labels and notes without losing accepted progress."""
    path = "/api/v3/analytics"
    now = datetime.now(UTC).isoformat()
    with accounts(client) as (alice, _):
        session = {
            "user_id": alice.user_id,
            "protocol_type": "focus",
            "started_at": now,
            "ended_at": now,
            "duration_seconds": 0,
        }
        alice.post(f"{path}/sessions/record", session)
        alice.post(f"{path}/sessions/record", {**session, "notes": LARGE}, status=422)
        assert alice.get(f"{path}/sessions/history/{alice.user_id}")["count"] == 1
        goal = {
            "user_id": alice.user_id,
            "goal_type": "streak",
            "target_value": 3,
            "unit": "days",
            "target_date": now,
        }
        saved = alice.post(f"{path}/goals", goal)["goal"]
        alice.post(f"{path}/goals", {**goal, "unit": LARGE}, status=422)
        own = f"{path}/goals/{alice.user_id}"
        alice.request("PATCH", f"{own}/{saved['goal_id']}", {"current_value": 1})
        assert [g["current_value"] for g in alice.get(own)["goals"]] == [1]


def test_consent_is_checked_before_an_outcome_can_be_kept(client: TestClient) -> None:
    """A refused context stores no outcome and does not withdraw consent."""
    path = "/api/v3/data"
    with accounts(client) as (alice, _):
        outcome = {"measurement_type": "score", "value": 5}
        wide = {**outcome, "context": {LARGE: 2}}
        assert alice.post(f"{path}/outcomes", wide)["reason"] == "No consent"
        alice.post(f"{path}/consent", {"consent_type": "research", "granted": True})
        alice.post(f"{path}/outcomes", wide, status=422)
        assert alice.post(f"{path}/outcomes", outcome)["recorded"] is True
        assert alice.get(f"{path}/outcomes/{alice.user_id}")["count"] == 1


def test_batch_size_check_precedes_the_first_write(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """The second point's large value must leave the first point out of history too."""
    path = "/api/v3/wellness-ai/data"
    with accounts(client) as (alice, _):
        grant_biometrics(alice.user_id)
        good = {"metric": "mood", "value": 5}
        alice.post(f"{path}/record", good)
        alice.post(f"{path}/record", {**good, "metadata": {"label": LARGE}}, status=422)
        alice.post(
            f"{path}/batch",
            {"data_points": [good, {**good, "source": LARGE}]},
            status=422,
        )
        history = f"{path}/{alice.user_id}/history"
        assert alice.get(history)["count"] == 1
        alice.post(f"{path}/batch", {"data_points": [good, good]})
        assert alice.get(history)["count"] == 3


def test_risk_monitor_with_no_readings_leaves_personal_history_empty(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A request without measurements must neither supply nor retain any personal points."""
    path = "/api/v3/wellness-ai"
    with accounts(client) as (alice, _):
        result = alice.post(f"{path}/risk/monitor", {"indicators": {}})
        assert result["success"]
        assert len(result["assessments"]) == 2
        grant_biometrics(alice.user_id)
        assert alice.get(f"{path}/data/{alice.user_id}/history")["count"] == 0


def test_genus_keeps_compliance_after_retiring_older_session_details(client: TestClient) -> None:
    """An invalid replacement cannot reset enrolment or account totals."""
    path = "/api/v5/genus"
    with accounts(client) as (alice, _):
        alice.post(f"{path}/enroll", {"age": 46})
        ids = [alice.post(f"{path}/session/start")["session_id"] for _ in range(16)]
        complete = f"{path}/session/{ids[0]}/complete?duration_minutes=30"
        alice.post(complete)
        alice.post(f"{path}/session/start")
        alice.post(f"{path}/enroll", {"age": 46, "cognitive_concerns": [LARGE]}, status=422)
        alice.post(complete, status=409)
        alice.post(f"{path}/session/{ids[1]}/complete?duration_minutes=30", status=404)
        progress = alice.get(f"{path}/progress/{alice.user_id}")
        assert progress["session_count"] == 17
        assert progress["compliance"]["total_sessions"] == 1
        alice.post(f"{path}/enroll", {"age": 47})
        assert alice.get(f"{path}/progress/me")["session_count"] == 0


def test_alert_rules_and_preferences_stay_with_their_owner(client: TestClient) -> None:
    """The latest sixteen rules survive. A refused edit leaves the old preferences."""
    path = "/api/v3/notifications"
    with accounts(client) as (alice, bob):
        rule = {
            "name": "usage",
            "conditions": [{"metric": "count", "operator": "gt", "threshold": 2}],
        }
        other = bob.post(f"{path}/rules", rule)
        ids = [alice.post(f"{path}/rules", rule)["id"] for _ in range(17)]
        alice.post(f"{path}/rules", {**rule, "template_id": LARGE}, status=422)
        assert [r["id"] for r in alice.get(f"{path}/rules")["rules"]] == ids[1:]
        assert bob.get(f"{path}/rules")["rules"] == [other]
        alice.get(f"{path}/rules/{ids[0]}", status=404)
        alice.post(f"{path}/preferences", {"muted_categories": ["events"]})
        alice.post(f"{path}/preferences", {"muted_categories": [LARGE]}, status=422)
        assert alice.get(f"{path}/preferences/{alice.user_id}")["muted_categories"] == ["events"]
