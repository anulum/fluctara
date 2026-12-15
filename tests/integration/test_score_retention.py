# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS and IAF consent and retention
"""Consent, withdrawal, replay and account isolation through authenticated REST operations."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret

CONSENT = "/api/v1/privacy/consent"
DOSE = "/api/v1/discovery/dose"
WASH = "/api/v1/discovery/washout"
PROFILE = "/api/v1/personalization/profile"
OUTCOMES = "/api/v1/protocolgen/outcomes"
COACH = "/api/v3/coach"
PASSPORT = "/api/v1/calibration/passport"
ADAPTIVE = "/api/v2/phase14/adaptive"
THETA = "/api/v1/theta-gamma"


def _sign_in(client: TestClient, account: str) -> None:
    """Switch between two independent, signed account identities."""
    client.headers["Authorization"] = f"Bearer {create_token(account, get_auth_secret())}"


def _requests(account: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Valid bodies, including mixed reports, alternative routes and nested metadata."""
    theta = {"target": "attention", "iaf_hz": 10}
    peak = {"peak_evs": 70}
    baseline = {"measured_effect": 35, "hours_since_session": 2}
    return [
        (
            "POST",
            "/api/v1/coach/demo/debrief",
            dict(evs_avg=65, evs_peak=70, evs_grade="B", duration_min=5, protocol_id="p"),
        ),
        ("POST", DOSE, dict(evs_score=65, duration_min=5)),
        (
            "POST",
            OUTCOMES,
            dict(blueprint_id="p", completed=True, self_report_score=6, evs_score=65, notes="keep"),
        ),
        ("POST", COACH + "/record", dict(frequency_hz=10, duration_min=5, evs_score=65)),
        ("PATCH", PROFILE, dict(iaf_hz=10, has_epilepsy=True)),
        ("PATCH", PROFILE, dict(extra_context=[dict(heart_rate=70, label="keep")])),
        (
            "POST",
            "/api/v1/personalization/preferences",
            dict(custom=[{"evsScore": 0, "theme": "dark"}]),
        ),
        ("POST", WASH + "/peak", peak),
        ("POST", WASH + "/baseline", baseline),
        ("POST", WASH + "/" + account + "/peak", peak),
        (
            "POST",
            WASH + "/" + account + "/baseline",
            dict(measured_effect=17.5, hours_since_session=4),
        ),
        ("POST", "/api/v1/discovery/reproducibility", dict(evs_scores=[65, 70])),
        ("POST", "/api/v1/personalization/personalize", dict(iaf_hz=10)),
        ("POST", THETA + "/personalize", theta),
        ("POST", THETA + "/session/start", theta),
        (
            "POST",
            "/api/v1/federated/aggregate",
            dict(updates=[dict(protocol_id="p", parameters={"w": 0.3}, evs_score=0.5)]),
        ),
        ("POST", ADAPTIVE + "/import", dict(profile=dict(individual_alpha_freq=10.25))),
        (
            "POST",
            PASSPORT,
            dict(
                expected_revision=0,
                idempotency_key="alpha",
                components=dict(
                    iaf=dict(
                        iaf_hz=10.2, provenance="user_entered", measured_at="2026-01-01T00:00:00Z"
                    )
                ),
            ),
        ),
    ]


def test_scores_withdrawal(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Refuse unapproved writes and calculations. Erase scores while keeping independent fields."""
    owner, other = uuid4().hex, uuid4().hex
    grant_biometrics(other)
    _sign_in(client, other)
    assert client.patch(PROFILE, json={"iaf_hz": 12}).status_code == 200
    assert client.post(DOSE, json={"evs_score": 42, "duration_min": 4}).status_code == 200
    _sign_in(client, owner)
    assert (
        client.post(CONSENT, json={"purpose": "PUR-PERSONALISE", "granted": True}).status_code
        == 200
    )
    calls = _requests(owner)
    for method, path, body in calls:
        refused = client.request(method, path, json=body)
        assert refused.status_code == 403 and "PUR-BIOMETRIC" in refused.text, (path, refused.text)
    assert client.get(DOSE).json()["session_count"] == 0
    assert client.get(OUTCOMES).json()["outcomes"] == []
    assert client.get(COACH + "/state").json()["total_sessions"] == 0
    assert client.patch(PROFILE, json={"intent": "focus"}).status_code == 200
    grant_biometrics(owner)
    session = ""
    for method, path, body in calls:
        response = client.request(method, path, json=body)
        assert response.status_code == 200, (path, response.text)
        if path == THETA + "/session/start":
            session = response.json()["session_id"]
    assert client.get(WASH + "/remaining").json()["effect_remaining"] > 0
    assert client.get(COACH + "/state").json()["mean_evs"] == 65
    assert client.get(PROFILE).json()["iaf_hz"] == 10
    assert client.post(CONSENT + "/withdraw/PUR-BIOMETRIC").json()["withdrawn"]
    assert client.post(THETA + "/session/" + session + "/end").status_code == 404
    for method, path, body in calls:
        assert client.request(method, path, json=body).status_code == 403, path
    grant_biometrics(owner)
    assert client.get(DOSE).json()["session_count"] == 0
    assert client.get(WASH + "/remaining").json()["effect_remaining"] == 0
    (outcome,) = client.get(OUTCOMES).json()["outcomes"]
    assert outcome["evs_score"] is None and outcome["notes"] == "keep"
    assert outcome["self_report_score"] == 6
    state = client.get(COACH + "/state").json()
    assert state["total_sessions"] == 1 and state["last_session"]["duration_min"] == 5
    assert "evs_score" not in state["last_session"] and "evs_grade" not in state["last_session"]
    assert client.get(COACH + "/fingerprint").json()["sessions_completed"] == 0
    profile = client.get(PROFILE).json()
    assert profile.get("iaf_hz") is None and profile["has_epilepsy"] is True
    assert profile["extra_context"] == [{"label": "keep"}]
    assert profile["preferences"]["custom"] == [{"theme": "dark"}]
    assert client.get(PASSPORT).json()["passport"]["components"]["iaf"] is None
    assert (
        client.get(ADAPTIVE + "/export/" + owner).json()["profile"]["individual_alpha_freq"] is None
    )
    assert (
        client.post(
            COACH + "/record", json=dict(frequency_hz=9, duration_min=5, evs_score=90)
        ).status_code
        == 200
    )
    assert client.get(COACH + "/state").json()["mean_evs"] == 90
    assert (
        client.post(CONSENT, json={"purpose": "PUR-BIOMETRIC", "granted": False}).status_code == 200
    )
    assert "evs_score" not in client.get(COACH + "/state").json()["last_session"]
    _sign_in(client, other)
    assert client.get(PROFILE).json()["iaf_hz"] == 12
    assert client.get(DOSE).json()["session_count"] == 1


def test_nested_profile_aliases_and_settings(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Gate real score aliases individually and retain independent settings after withdrawal."""
    owner = uuid4().hex
    _sign_in(client, owner)
    assert client.post(CONSENT, json={"purpose": "PUR-PERSONALISE", "granted": True}).is_success
    preferences = "/api/v1/personalization/preferences"
    settings = {
        "pulse_volume": 0.25,
        "heartbeat_notifications": False,
        "heart_condition": True,
        "heartCondition": "keep",
        "heartRateAlerts": True,
        "evs_enabled": False,
    }
    scores = {
        "avg_evs_score": 0,
        "peakEvsScore": 83,
        "estimated_iaf_hz": 10,
        "estimatedIAFHz": 11,
        "mean EVS score": 57,
        "peak_evs_score": 76,
        "avgEvsScore": 72,
        "iafEstimate": 10,
        "heartRate": 72,
    }
    routes = [("PATCH", PROFILE, "extra_context"), ("POST", preferences, "custom")]
    for method, path, key in routes:
        for name, value in scores.items():
            refused = client.request(method, path, json={key: [{name: value}]})
            assert refused.status_code == 403 and "PUR-BIOMETRIC" in refused.text, name
        assert client.request(method, path, json={key: [settings]}).is_success
    grant_biometrics(owner)
    for method, path, key in routes:
        assert client.request(method, path, json={key: [settings | scores]}).is_success
    assert client.get(PROFILE).json()["extra_context"] == [settings | scores]
    assert client.get(preferences).json()["preferences"]["custom"] == [settings | scores]
    assert client.post(CONSENT + "/withdraw/PUR-BIOMETRIC").json()["withdrawn"]
    grant_biometrics(owner)
    assert client.get(PROFILE).json()["extra_context"] == [settings]
    assert client.get(preferences).json()["preferences"]["custom"] == [settings]
