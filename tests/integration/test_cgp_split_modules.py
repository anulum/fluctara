# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration tests for cgp.py split modules
"""Integration tests for the six routers extracted from `cgp.py`
into their own single-responsibility modules (spaceweatheralerts,
groupsessions, educational, knowledgebase, braincoach, cgmreports).

Covers the six mandatory test dimensions from
`feedback_test_sophistication.md`:

1. Empty / null inputs — missing/empty payloads rejected
2. Error handling — invalid IDs, out-of-range values
3. Negative cases — wrong types, unknown entries
4. Pipeline integration — cross-module call chain
5. Roundtrip — create → read, post → persisted-readback
6. Performance — wall-clock budget per endpoint

Route paths are unchanged by the split; the tests double as a
regression suite for the refactor.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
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
from tests.unit._perf_budget import perf_budget


@pytest.fixture
def reading_consent(grant_biometrics: Callable[[str], None]) -> None:
    """Grant the caller's choice before data requests and outside timed probes."""
    grant_biometrics("test")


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
    """Each test starts from an empty ORM store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
    return c


# --- Space Weather Alerts -------------------------------------------------


def test_sw_evaluate_default_returns_list() -> None:
    """Alert evaluation returns a list by default."""
    r = _client().get("/api/v1/spaceweather/alerts/evaluate")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_sw_evaluate_extreme_kp_produces_alert() -> None:
    """A severe storm raises at least one alert."""
    r = _client().get("/api/v1/spaceweather/alerts/evaluate?kp=9&solar_wind=700")
    assert r.status_code == 200
    alerts = r.json()
    # Under severe storm conditions at least one alert must fire.
    assert len(alerts) >= 1


def test_sw_evaluate_zero_kp_quiet_state() -> None:
    """A quiet state still returns a list."""
    r = _client().get("/api/v1/spaceweather/alerts/evaluate?kp=0&solar_wind=300")
    assert r.status_code == 200
    # Quiet geomagnetic state — accepts whatever list the evaluator returns
    # but it must be JSON-serialisable and not 500.
    assert isinstance(r.json(), list)


@pytest.mark.usefixtures("reading_consent")
def test_sw_hrv_correlation_empty_readings_returns_error() -> None:
    """No HRV readings answer an error."""
    r = _client().post("/api/v1/spaceweather/alerts/hrv-correlation", json={"readings": []})
    assert r.status_code == 200
    assert "error" in r.json()


def test_sw_hrv_correlation_malformed_rows_filtered() -> None:
    """Malformed HRV rows do not cause a server error."""
    r = _client().post(
        "/api/v1/spaceweather/alerts/hrv-correlation",
        json={"readings": [[40.0], [50.0, 3.0, 999.0], "trash"]},
    )
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"][:2] == ["body", "readings"]


@pytest.mark.usefixtures("reading_consent")
def test_sw_hrv_correlation_roundtrip_with_valid_rows() -> None:
    """Valid HRV and Kp rows give a correlation."""
    r = _client().post(
        "/api/v1/spaceweather/alerts/hrv-correlation",
        json={
            "readings": [
                [45.0, 2.0],
                [40.0, 3.0],
                [35.0, 4.0],
                [30.0, 5.0],
                [25.0, 6.0],
            ]
        },
    )
    assert r.status_code == 200
    payload = r.json()
    assert payload["sample_count"] == 5
    assert payload["correlation_coefficient"] == pytest.approx(-1.0)
    assert payload["p_value"] == pytest.approx(0.0)


# --- Group Sessions -------------------------------------------------------


def test_group_create_room_rejects_low_participant_count() -> None:
    """A room for one participant is 422."""
    r = _client().post(
        "/api/v1/sessions/group/rooms",
        json={"host_user_id": "u1", "max_participants": 1},
    )
    assert r.status_code == 422


def test_group_create_room_rejects_high_participant_count() -> None:
    """A room for 101 participants is 422."""
    r = _client().post(
        "/api/v1/sessions/group/rooms",
        json={"host_user_id": "u1", "max_participants": 101},
    )
    assert r.status_code == 422


def test_group_create_room_hosts_as_token_user() -> None:
    """A room is hosted by the token's account."""
    # The host is the bearer-token user; no body host_user_id is needed.
    r = _client().post("/api/v1/sessions/group/rooms", json={"max_participants": 5})
    assert r.status_code == 200
    assert r.json()["host_user_id"] == "test"


def test_group_join_unknown_room_reports_not_joined() -> None:
    """Joining an unknown room reports not joined."""
    r = _client().post(
        "/api/v1/sessions/group/rooms/does_not_exist/join",
        json={"user_id": "u2", "display_name": "Alice"},
    )
    assert r.status_code == 200
    assert r.json()["joined"] is False


def test_group_get_unknown_room_returns_error() -> None:
    """An unknown room answers an error."""
    r = _client().get("/api/v1/sessions/group/rooms/does_not_exist")
    assert r.status_code == 200
    assert "error" in r.json()


def test_group_evs_unknown_room_returns_null_avg() -> None:
    """An unknown room has no EVS average."""
    r = _client().get("/api/v1/sessions/group/rooms/does_not_exist/evs")
    assert r.status_code == 200
    # avg may be null/None when no participants
    assert "evs_avg" in r.json()


def test_group_full_room_lifecycle_roundtrip() -> None:
    """A room can be created, joined, read and ended."""
    c = _client()
    # Create
    created = c.post(
        "/api/v1/sessions/group/rooms",
        json={"host_user_id": "host-1", "max_participants": 3},
    )
    assert created.status_code == 200
    room = created.json()
    room_id = room["room_id"]

    # Join
    joined = c.post(
        f"/api/v1/sessions/group/rooms/{room_id}/join",
        json={"user_id": "guest-1", "display_name": "Bob"},
    )
    assert joined.status_code == 200
    assert joined.json()["joined"] is True

    # Read
    read = c.get(f"/api/v1/sessions/group/rooms/{room_id}")
    assert read.status_code == 200
    assert read.json()["room_id"] == room_id

    # End
    ended = c.post(f"/api/v1/sessions/group/rooms/{room_id}/end")
    assert ended.status_code == 200


# --- Educational ---------------------------------------------------------


def test_edu_list_lessons_returns_iterable() -> None:
    """Lessons are listed."""
    r = _client().get("/api/v1/education/lessons")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_edu_list_lessons_filters_by_category() -> None:
    """Lessons can be filtered by category."""
    r = _client().get("/api/v1/education/lessons?category=physics")
    assert r.status_code == 200


def test_edu_unknown_lesson_returns_error() -> None:
    """An unknown lesson answers an error."""
    r = _client().get("/api/v1/education/lessons/does_not_exist")
    assert r.status_code == 200
    assert "error" in r.json()


def test_edu_progress_for_anonymous_user_empty() -> None:
    """A new learner has no progress."""
    r = _client().get("/api/v1/education/progress/fresh_user_42")
    assert r.status_code == 200
    payload = r.json()
    assert payload["progress"] == []
    assert payload["completion_pct"] == 0.0


def test_edu_next_lesson_for_fresh_user() -> None:
    """A new learner gets a next lesson or the completion message."""
    r = _client().get("/api/v1/education/next/fresh_user_43")
    assert r.status_code == 200
    payload = r.json()
    # Either returns a lesson (non-error body) or "All lessons completed"
    assert "message" in payload or ("body" in payload or "title" in payload)


def test_edu_roundtrip_complete_then_progress_reflects_it() -> None:
    """A completed lesson appears in progress."""
    c = _client()
    # Grab any available lesson
    lessons = c.get("/api/v1/education/lessons").json()
    if not lessons:
        pytest.skip("no lessons available in this fixture")
    lesson_id = lessons[0]["lesson_id"]

    completed = c.post(
        f"/api/v1/education/lessons/{lesson_id}/complete?user_id=roundtrip-user&quiz_score=1.0"
    )
    assert completed.status_code == 200

    progress = c.get("/api/v1/education/progress/roundtrip-user").json()
    assert progress["completion_pct"] > 0


# --- Knowledge Base ------------------------------------------------------


def test_kb_categories_returns_list() -> None:
    """Knowledge categories are listed."""
    r = _client().get("/api/v1/knowledge/categories")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_kb_empty_query_returns_empty_list() -> None:
    """An empty search returns a list."""
    r = _client().get("/api/v1/knowledge/search?q=")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_kb_search_unknown_term_returns_empty_list() -> None:
    """An unknown term finds nothing."""
    r = _client().get("/api/v1/knowledge/search?q=xyzzy_unknowable_glyph")
    assert r.status_code == 200
    assert r.json() == []


def test_kb_search_limit_is_respected() -> None:
    """Search results respect the limit."""
    r = _client().get("/api/v1/knowledge/search?q=a&limit=2")
    assert r.status_code == 200
    assert len(r.json()) <= 2


def test_kb_search_post_shape_matches_get_shape() -> None:
    """GET and POST search return the same number of results."""
    c = _client()
    get_r = c.get("/api/v1/knowledge/search?q=heart&limit=5").json()
    post_r = c.post(
        "/api/v1/knowledge/search",
        json={"query": "heart", "limit": 5},
    ).json()
    assert len(get_r) == len(post_r)


def test_kb_unknown_entry_returns_error() -> None:
    """An unknown entry answers an error."""
    r = _client().get("/api/v1/knowledge/unknown_entry_id")
    assert r.status_code == 200
    assert "error" in r.json()


# --- Brain Coach ---------------------------------------------------------


def test_coach_start_unknown_style_rejected() -> None:
    """An unknown coaching style is rejected."""
    r = _client().post(
        "/api/v1/coach/start",
        json={"user_id": "u-coach-1", "style": "super_aggressive"},
    )
    assert r.status_code == 422
    assert "invalid style 'super_aggressive'" in r.json()["detail"]


def test_coach_message_unknown_session_returns_error() -> None:
    """A message to an unknown session answers an error."""
    r = _client().post(
        "/api/v1/coach/deadbeef-nonexistent/message",
        json={"text": "hi"},
    )
    assert r.status_code == 200
    assert "error" in r.json()


def test_coach_debrief_unknown_session_returns_404_shape() -> None:
    """A debrief of an unknown session is 404."""
    r = _client().get("/api/v1/coach/deadbeef-nonexistent/debrief")
    assert r.status_code == 404


def test_coach_roundtrip_start_message_debrief(grant_biometrics: Callable[[str], None]) -> None:
    """A coaching session can be started, messaged and debriefed."""
    grant_biometrics("test")
    c = _client()
    started = c.post(
        "/api/v1/coach/start",
        json={"user_id": "u-coach-roundtrip", "style": "supportive"},
    )
    assert started.status_code == 200
    sid = started.json()["session_id"]

    msg = c.post(
        f"/api/v1/coach/{sid}/message",
        json={"text": "How is my HRV?"},
    )
    assert msg.status_code == 200
    assert "response" in msg.json()

    debrief = c.post(
        f"/api/v1/coach/{sid}/debrief",
        json={
            "evs_avg": 72.0,
            "evs_peak": 85.0,
            "evs_grade": "B",
            "duration_min": 20.0,
            "protocol_id": "focus_alpha",
        },
    )
    assert debrief.status_code == 200

    frontend_debrief = c.get(f"/api/v1/coach/{sid}/debrief")
    assert frontend_debrief.status_code == 200
    assert frontend_debrief.json()["messages"] == 3


# --- CGM Reports ---------------------------------------------------------


@pytest.mark.usefixtures("reading_consent")
def test_cgm_adaptation_shape_is_complete() -> None:
    """A supplied reading gets every adaptation field."""
    r = _client().post("/api/v1/cgm/adaptation", json={"glucose_mg_dl": 95, "trend": "falling"})
    assert r.status_code == 200
    payload = r.json()
    for key in (
        "current_glucose_mg_dl",
        "trend",
        "recommendation",
        "protocol_action",
        "glucose_range",
        "basis",
    ):
        assert key in payload


def test_cgm_demo_readings_has_96_quarters() -> None:
    """The CGM demonstration day has 96 readings."""
    r = _client().post("/api/v1/cgm/demo-readings")
    assert r.status_code == 200
    payload = r.json()
    assert payload["count"] == 96  # 24h × 4 quarter-hour samples
    assert len(payload["readings"]) == 96


@pytest.mark.usefixtures("reading_consent")
def test_cgm_summary_empty_returns_error() -> None:
    """A CGM summary without readings answers an error."""
    r = _client().post("/api/v1/cgm/summary", json={"readings": []})
    assert r.status_code == 200
    assert "error" in r.json()


@pytest.mark.usefixtures("reading_consent")
def test_cgm_hourly_accepts_readings() -> None:
    """The hourly profile accepts the demonstration day."""
    demo = _client().post("/api/v1/cgm/demo-readings").json()["readings"]
    r = _client().post("/api/v1/cgm/hourly", json={"readings": demo})
    assert r.status_code == 200


@pytest.mark.usefixtures("reading_consent")
def test_cgm_csv_export_roundtrip() -> None:
    """The CSV export returns every demonstration reading."""
    demo = _client().post("/api/v1/cgm/demo-readings").json()["readings"]
    r = _client().post("/api/v1/cgm/export/csv", json={"readings": demo})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    # Every row back — one line per reading plus header (engine decides)
    assert len(r.text.splitlines()) >= len(demo)


# --- Performance budget (Dimension 6) ------------------------------------


@pytest.mark.usefixtures("reading_consent")
def test_split_endpoints_respect_wall_clock_budget() -> None:
    """Every split endpoint must respond in < 500 ms on warm cache.

    The budget is deliberately generous so local CPU jitter does not
    flake the suite; it still catches a regression that pushes the
    thin passthroughs into multi-second territory."""
    c = _client()
    budget_s = perf_budget(0.5)

    probes = [
        ("GET", "/api/v1/spaceweather/alerts/evaluate", None),
        ("GET", "/api/v1/education/lessons", None),
        ("GET", "/api/v1/knowledge/categories", None),
        ("POST", "/api/v1/cgm/adaptation", {"glucose_mg_dl": 95, "trend": "stable"}),
    ]
    # Warm lazily-loaded resources (skyfield ephemeris, catalogue caches) once so
    # the budget measures steady-state latency on a warm cache — as the docstring
    # states — not one-time cold-start cost on a slow CI runner.
    for method, path, body in probes:
        c.get(path) if method == "GET" else c.post(path, json=body or {})
    for method, path, body in probes:
        elapsed_samples = []
        for _ in range(3):
            start = time.perf_counter()
            r = c.get(path) if method == "GET" else c.post(path, json=body or {})
            elapsed_samples.append(time.perf_counter() - start)
            assert r.status_code == 200, f"{path} returned {r.status_code}"
        elapsed = min(elapsed_samples)
        assert elapsed < budget_s, (
            f"{path} took {elapsed:.2f}s fastest warm sample "
            f"(budget {budget_s}s, samples {[round(item, 2) for item in elapsed_samples]})"
        )
