# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent for reported state and session feedback
"""Exercise the authenticated HTTP boundary with a real isolated rights store."""

from __future__ import annotations

from collections.abc import Callable, Mapping

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.roles import OPERATOR_ENV

_PROTOCOL = "/api/v1/advancedai/protocol/generate"
_V1 = "/api/v1/therapy/interventions/recommend"
_V3 = "/api/v3/therapy/interventions/recommend"
_CONTENT = "/api/v5/ai-content"
_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"


def _as(user: str) -> dict[str, str]:
    """Authenticate a distinct account through normal token verification."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def _refused(client: TestClient, path: str, body: Mapping[str, object], reason: str) -> None:
    """Require the purpose-specific refusal without disclosing the caller's answers."""
    response = client.post(path, json=body)
    assert response.status_code == 403, path
    detail = response.json()["detail"]
    assert detail["purpose"] == "PUR-BIOMETRIC"
    assert detail["code"] == "privacy_choice_required"
    assert detail["reason"] == reason
    assert "private-note" not in response.text


def test_protocol_state_needs_the_callers_choice(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Check consent before conversion and keep plain generation free of prior hints."""
    grant_biometrics("other-protocol")
    other = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-PERSONALISE", "granted": True}
    )
    assert other.status_code == 200
    plain = {"goal": "focus", "user_profile": {"experience_level": "beginner"}}
    baseline = client.post(_PROTOCOL, json=plain)
    assert baseline.status_code == 200
    history = "/api/v1/advancedai/learn/patterns"
    before = client.get(history)
    assert before.status_code == 200
    for path in (_PROTOCOL, "/api/v3/advanced-ai/protocol/generate"):
        _refused(client, path, {**plain, "current_state": {}}, "missing_grant")
        assert client.post(path, json={**plain, "current_state": None}).status_code == 200
    for field in ("stress_level", "fatigue_level"):
        for value in (0, "8", "private-note"):
            _refused(client, _PROTOCOL, {**plain, "current_state": {field: value}}, "missing_grant")
    grant_biometrics("test_user")
    state = {**plain, "current_state": {"stress_level": "9", "fatigue_level": 8}}
    adapted = client.post(_PROTOCOL, json=state)
    assert adapted.status_code == 200
    assert adapted.json()["beat_frequency"] == baseline.json()["beat_frequency"] - 2
    assert adapted.json()["session_duration"] == baseline.json()["session_duration"] + 10
    bad = client.post(_PROTOCOL, json={**plain, "current_state": {"stress_level": "private-note"}})
    assert bad.status_code == 400 and "private-note" not in bad.text
    assert client.post(_WITHDRAW).json() == {"withdrawn": True}
    _refused(client, _PROTOCOL, state, "withdrawn")
    assert client.post(_PROTOCOL, json=plain).json() == baseline.json()
    grant_biometrics("test_user")
    assert client.post(_PROTOCOL, json={**plain, "current_state": None}).json() == baseline.json()
    assert client.get(history).json() == before.json()
    decline = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": False}
    )
    assert decline.status_code == 200
    assert client.post(_PROTOCOL, json=state).status_code == 403
    assert client.post(_PROTOCOL, json=plain).json() == baseline.json()


@pytest.mark.parametrize(
    ("path", "plain", "report", "key"),
    [
        (_V1, {"framework": "cbt"}, {"emotional_state": "low"}, "exercises"),
        (_V1, {}, {"emotional_state": "neutral"}, "exercises"),
        (_V1, {}, {"context": "private-note"}, "exercises"),
        (
            _V3,
            {"emotional_state": {}},
            {"emotional_state": {"tone": "negative"}},
            "recommendations",
        ),
        (_V3, {"emotional_state": {}}, {"context": {"mood": "private-note"}}, "recommendations"),
    ],
)
def test_intervention_report_is_request_only(
    client: TestClient,
    grant_biometrics: Callable[[str], None],
    path: str,
    plain: dict[str, object],
    report: dict[str, object],
    key: str,
) -> None:
    """Refusing a report leaves the framework catalogue available on both API versions."""
    grant_biometrics("other-intervention")
    payload = plain | report
    baseline = client.post(path, json=plain)
    assert baseline.status_code == 200
    assert baseline.json()[key]
    _refused(client, path, payload, "missing_grant")
    grant_biometrics("test_user")
    granted = client.post(path, json=payload)
    assert granted.status_code == 200
    assert "private-note" not in granted.text
    if report.get("emotional_state") == "low":
        assert [item["category"] for item in granted.json()[key]] == ["behavioral"]
    else:
        assert granted.json()[key] == baseline.json()[key]
    assert client.post(_WITHDRAW).status_code == 200
    _refused(client, path, payload, "withdrawn")
    assert client.post(path, json=plain).json()[key] == baseline.json()[key]


def test_feedback_refusal_preserves_the_callers_session(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A rejected completion can be retried with consent or completed without feedback."""
    content = client.post(f"{_CONTENT}/generate", json={"intent": "focus", "duration_minutes": 10})
    assert content.status_code == 200
    feedback = {"feedback": {"stress_level": 5, "mood": "private-note"}}
    grant_biometrics("other-content")
    for attempt, reason in enumerate(("missing_grant", "withdrawn", "withdrawn")):
        start = client.post(
            f"{_CONTENT}/session/start", json={"content_id": content.json()["content_id"]}
        )
        assert start.status_code == 200
        url = f"{_CONTENT}/session/{start.json()['session_id']}/complete"
        assert client.post(url, headers=_as("other-content"), json=feedback).status_code == 404
        _refused(client, url, feedback, reason)
        if attempt == 0:
            grant_biometrics("test_user")
            result = client.post(url, json=feedback)
            assert client.post(_WITHDRAW).status_code == 200
        elif attempt == 1:
            result = client.post(url, json={"feedback": {}})
        else:
            result = client.post(url)
        assert result.status_code == 200
        assert result.json()["feedback_received"] is (attempt == 0)
        assert "private-note" not in result.text
        assert client.post(url).status_code == 404


def test_symbolic_scores_and_counts_stay_independent(
    client: TestClient, grant_biometrics: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Symbolic domains and activity counts remain usable after biometric withdrawal."""
    subject = "count-only"
    grant_biometrics(subject)
    owner = _as(subject)
    assert client.post(_WITHDRAW, headers=owner).status_code == 200
    scores = client.post(
        "/api/v1/chakra/assessment", headers=owner, json={"responses": {"root": 2, "heart": 8}}
    )
    assert scores.status_code == 200
    assert scores.json()["average_score"] == 0.5
    assert (
        client.post(
            "/api/v1/chakra/assessment", headers=owner, json={"responses": {"stress_level": 9}}
        ).status_code
        == 400
    )
    monkeypatch.setenv(OPERATOR_ENV, "counts-operator")
    operator = _as("counts-operator")
    game = "/api/v3/gamification"
    awards = client.post(
        f"{game}/achievements/check",
        headers=operator,
        json={"user_id": subject, "stats": {"sessions": 1}},
    )
    assert awards.status_code == 200
    assert [item["id"] for item in awards.json()["achievements_earned"]] == ["first_session"]
    created = client.post(f"{game}/challenges/create", headers=operator, json={"template_index": 0})
    assert created.status_code == 200
    challenge = f"{game}/challenges/{created.json()['challenge_id']}"
    assert (
        client.post(f"{challenge}/join", headers=owner, json={"user_id": subject}).status_code
        == 200
    )
    counted = client.post(
        f"{challenge}/progress",
        headers=owner,
        json={"user_id": subject, "progress_data": {"sessions": 1}},
    )
    assert counted.status_code == 200 and counted.json()["progress"] == 1
