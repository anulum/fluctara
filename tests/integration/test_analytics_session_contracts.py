# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics session contracts
"""Verify chronology, measurement validity and daily metrics through authenticated requests."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.analyticscompat.state import erase_user_data
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

pytestmark = pytest.mark.usefixtures("pro_members")

_ROOT = "/api/v3/analytics"


@pytest.fixture
def account(app: FastAPI) -> Iterator[tuple[TestClient, str]]:
    """Keep each scenario under a fresh bearer subject and erase it afterwards."""
    uid = uuid4().hex
    client = TestClient(app, headers={"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"})
    try:
        yield client, uid
    finally:
        erase_user_data(uid)


def _payload(uid: str, when: datetime) -> dict[str, object]:
    """Describe a short session in the caller's original timezone."""
    return {
        "user_id": uid,
        "protocol_type": "rain",
        "started_at": when.isoformat(),
        "ended_at": (when + timedelta(minutes=2)).isoformat(),
        "duration_seconds": 120,
    }


def test_offset_order_and_days(account: tuple[TestClient, str]) -> None:
    """History, chart, trend and streak use the same UTC day across offsets."""
    client, uid = account
    start = (datetime.now(UTC) - timedelta(days=2)).replace(
        hour=0, minute=10, second=0, microsecond=0
    )
    later = start + timedelta(hours=2)
    for instant, offset in [(later, -6), (start, 10)]:
        body = _payload(uid, instant.astimezone(timezone(timedelta(hours=offset))))
        assert client.post(f"{_ROOT}/sessions/record", json=body).status_code == 200
    history = client.get(f"{_ROOT}/users/{uid}/sessions?limit=1").json()
    assert history["sessions"][0]["started_at"] == later.isoformat()
    day = start.date().isoformat()
    chart = client.post(f"{_ROOT}/charts", json={"user_id": uid}).json()
    assert chart["labels"] == [day] and chart["datasets"][0]["data"] == [2]
    trend = client.get(f"{_ROOT}/trends/{uid}").json()["trend"]
    assert trend["data_points"] == [{"date": day, "value": 2}]
    assert client.get(f"{_ROOT}/metrics/{uid}").json()["metrics"]["longest_streak"] == 1


def test_all_time_reaches_earliest_session(account: tuple[TestClient, str]) -> None:
    """Retained sessions older than a decade remain in the lifetime report."""
    client, uid = account
    old = datetime(2000, 1, 1)
    assert client.post(f"{_ROOT}/sessions/record", json=_payload(uid, old)).status_code == 200
    summary = client.get(f"{_ROOT}/users/{uid}/statistics").json()["summary"]
    assert summary["month"]["sessions"] == 0
    assert summary["all_time"]["sessions"] == 1
    export = client.get(f"{_ROOT}/export/{uid}?time_range=all_time").json()
    assert export["sessions"][0]["started_at"] == old.replace(tzinfo=UTC).isoformat()


@pytest.mark.parametrize(
    "invalid",
    [
        {"started_at": "2025-01-01T10:00:00Z", "ended_at": "2025-01-01T11:00:00+02:00"},
        {"started_at": "0001-01-01T00:00:00+01:00"},
        {"duration_seconds": 10**320},
        {"duration_seconds": True},
        {"post_rating": True},
        {"pre_rating": True},
        {"biometrics": {"hrv": "not numeric"}},
        {"biometrics": {"hrv": True}},
        {"biometrics": {"hrv": 10**320}},
    ],
)
def test_invalid_sessions_are_atomic(
    account: tuple[TestClient, str],
    invalid: dict[str, object],
    grant_biometrics: Callable[[str], None],
) -> None:
    """Invalid intervals and unusable readings cannot poison later reports."""
    client, uid = account
    grant_biometrics(uid)
    body = _payload(uid, datetime.now(UTC)) | invalid
    response = client.post(f"{_ROOT}/sessions/record", json=body)
    assert response.status_code == 422
    assert client.get(f"{_ROOT}/sessions/history/{uid}?time_range=all_time").json()["count"] == 0


@pytest.mark.parametrize(
    ("metric", "expected"),
    [
        ("session_count", 2.0),
        ("total_duration", 4.0),
        ("effectiveness", 70.0),
        ("engagement", 50.0),
        ("consistency", 13.3),
        ("improvement_rate", 50.0),
    ],
)
def test_daily_metric_agrees_with_report(
    account: tuple[TestClient, str], metric: str, expected: float
) -> None:
    """Charts and trends honour the selected metric and compare only paired ratings."""
    client, uid = account
    instant = datetime.now(UTC) - timedelta(days=1)
    for pre, post, done in [(4, 6, True), (None, 8, False)]:
        body = _payload(uid, instant) | {"pre_rating": pre, "post_rating": post, "completed": done}
        assert client.post(f"{_ROOT}/sessions/record", json=body).status_code == 200
    trend = client.get(f"{_ROOT}/trends/{uid}", params={"metric": metric}).json()["trend"]
    chart = client.post(f"{_ROOT}/charts", json={"user_id": uid, "metric": metric}).json()
    assert chart["datasets"][0]["data"] == [expected]
    assert trend["data_points"][0]["value"] == expected
    stats = client.get(f"{_ROOT}/metrics/{uid}").json()["metrics"]
    assert stats["improvement_rate"] == 50.0


def test_readings_follow_sample_time_and_withdrawal(
    account: tuple[TestClient, str], grant_biometrics: Callable[[str], None]
) -> None:
    """Compare observed endpoints only and erase their readings on withdrawal."""
    client, uid = account
    grant_biometrics(uid)
    now = datetime.now(UTC)
    for minutes, bio in [
        (10, {"hrv": 60, "focus": 1e300}),
        (20, {"hrv": 40, "focus": 1e-300}),
        (5, {}),
    ]:
        body = _payload(uid, now - timedelta(minutes=minutes)) | {"biometrics": bio}
        assert client.post(f"{_ROOT}/sessions/record", json=body).status_code == 200
    summary = client.get(f"{_ROOT}/biometrics/{uid}").json()["biometrics"]
    assert summary["hrv_improvement_percent"] == 50.0
    assert summary["focus_improvement_percent"] == 0.0
    assert (
        client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": False}
        ).status_code
        == 200
    )
    export = client.get(f"{_ROOT}/export/{uid}").json()
    assert [s["biometrics"] for s in export["sessions"]] == [{}, {}, {}]
    assert (
        client.post(
            f"{_ROOT}/sessions/record", json=_payload(uid, now) | {"biometrics": {"hrv": 55}}
        ).status_code
        == 403
    )
    assert erase_user_data(uid) == 3
    assert erase_user_data(uid) == 0


def test_incomplete_pairs_do_not_generate_false_improvement(
    account: tuple[TestClient, str],
) -> None:
    """A pre-only day followed by a post-only day has no comparable outcomes."""
    client, uid = account
    now = datetime.now(UTC)
    for days, rating in [(2, {"pre_rating": 1}), (1, {"post_rating": 9})]:
        assert (
            client.post(
                f"{_ROOT}/sessions/record", json=_payload(uid, now - timedelta(days=days)) | rating
            ).status_code
            == 200
        )
    report = client.get(f"{_ROOT}/metrics/{uid}").json()["metrics"]
    assert (report["avg_pre_rating"], report["avg_post_rating"], report["improvement_rate"]) == (
        1,
        9,
        0,
    )
    insights = client.post(f"{_ROOT}/insights/{uid}/generate").json()["insights"]
    assert [i["type"] for i in insights] == ["consistency_alert"]
    trend = client.get(f"{_ROOT}/trends/{uid}?metric=effectiveness").json()["trend"]
    assert [p["value"] for p in trend["data_points"]] == [0, 90]
    assert trend["percent_change"] == 0


def test_recovery_from_negative_baseline(account: tuple[TestClient, str]) -> None:
    """A smaller decline is an upward change relative to the magnitude of the first decline."""
    client, uid = account
    for days, post in [(2, 4), (1, 6)]:
        body = _payload(uid, datetime.now(UTC) - timedelta(days=days)) | {
            "pre_rating": 8,
            "post_rating": post,
        }
        assert client.post(f"{_ROOT}/sessions/record", json=body).status_code == 200
    trend = client.get(f"{_ROOT}/trends/{uid}?metric=improvement_rate").json()["trend"]
    assert [p["value"] for p in trend["data_points"]] == [-50, -25]
    assert (trend["direction"], trend["percent_change"]) == ("increasing", 50)
