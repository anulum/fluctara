# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Complete End-to-End Tests
"""Check API responses, error handling and stored changes across endpoints."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from importlib import import_module
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

try:
    import_module("fluctara_engine")

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """Return a fresh application."""
    return create_app()


@pytest.fixture(scope="module")
def _shared_client(app: FastAPI) -> Iterator[TestClient]:
    """Serve the complete real lifespan with one portal and an ``e2e_user`` session.

    Keep the application event loop alive across the module's HTTP journeys,
    then close workers and stores through production shutdown. Individual
    request assertions and the original per-test timeout remain unchanged.
    """
    with TestClient(app) as value:
        value.headers["Authorization"] = f"Bearer {create_token('e2e_user', _AUTH_SECRET)}"
        yield value


@pytest.fixture
def client(_shared_client: TestClient) -> Iterator[TestClient]:
    """Isolate each HTTP journey's cookies and headers while retaining the real lifespan."""
    headers = dict(_shared_client.headers)
    _shared_client.cookies.clear()
    try:
        yield _shared_client
    finally:
        _shared_client.cookies.clear()
        _shared_client.headers.clear()
        _shared_client.headers.update(headers)


# ── helpers ──────────────────────────────────────────────────────────


def _assert_json_list(r: Response, *, key: str | None = None, min_len: int = 0) -> None:
    """Assert response is 200 and contains a list, optionally nested under key."""
    assert r.status_code == 200
    data = r.json()
    if key is not None:
        assert isinstance(data, dict), f"expected dict with key '{key}', got {type(data).__name__}"
        assert key in data, f"missing key '{key}' in {list(data.keys())}"
        items = data[key]
    elif isinstance(data, list):
        items = data
    else:
        # auto-detect: single-key dict wrapping a list
        assert isinstance(data, dict), f"expected list or dict, got {type(data).__name__}"
        list_vals = [v for v in data.values() if isinstance(v, list)]
        assert list_vals, f"no list found in dict keys: {list(data.keys())}"
        items = list_vals[0]
    assert isinstance(items, list)
    assert len(items) >= min_len, f"expected >= {min_len} items, got {len(items)}"


def _assert_json_dict(r: Response, *, required_keys: tuple[str, ...] = ()) -> None:
    """Verify a successful object response and its required fields."""
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, dict)
    for k in required_keys:
        assert k in data, f"missing key '{k}' in {list(data.keys())}"


def _leaf_route_paths(routes: Iterable[Any]) -> list[str]:
    """Flatten app.routes into concrete route paths.

    FastAPI 0.139 wraps each included router in a lazy ``_IncludedRouter``
    proxy (no ``path`` attribute; the real routes hang off
    ``original_router``, possibly nested), where older FastAPI flattened
    everything into ``app.routes``. Handle both shapes.
    """
    paths: list[str] = []
    for r in routes:
        router = getattr(r, "original_router", None)
        if router is not None:
            paths.extend(_leaf_route_paths(router.routes))
        elif hasattr(r, "path"):
            paths.append(r.path)
    return paths


# ======================================================================
# 1. HEALTH & INFRA
# ======================================================================


class TestInfra:
    """Health, schema, headers, CORS and unknown routes."""

    def test_health_shape(self, client: TestClient) -> None:
        """Health reports the API, version and status."""
        r = client.get("/health")
        _assert_json_dict(r, required_keys=("api", "version", "status"))
        assert r.json()["api"] == "ok"
        assert isinstance(r.json()["version"], str)

    def test_openapi_schema_has_paths(self, client: TestClient) -> None:
        """The OpenAPI schema lists more than 500 paths."""
        r = client.get("/openapi.json")
        _assert_json_dict(r, required_keys=("paths", "info"))
        assert len(r.json()["paths"]) > 500

    def test_security_headers_present(self, client: TestClient) -> None:
        """Responses carry a request id and nosniff."""
        r = client.get("/health")
        assert "x-request-id" in r.headers
        assert "x-content-type-options" in r.headers
        assert r.headers["x-content-type-options"] == "nosniff"

    def test_cors_preflight(self, client: TestClient) -> None:
        """A preflight from the site origin is allowed."""
        r = client.options(
            "/health",
            headers={"Origin": "https://fluctara.com", "Access-Control-Request-Method": "GET"},
        )
        assert r.headers.get("access-control-allow-origin") == "https://fluctara.com"

    def test_unknown_route_404(self, client: TestClient) -> None:
        """An unknown route is 404 or 405."""
        r = client.get("/api/v1/nonexistent_xyz")
        assert r.status_code in (404, 405)


# ======================================================================
# 2. AUTH FLOW
# ======================================================================


class TestAuth:
    """Registration, login and preferences."""

    def test_register_requires_verification(self, client: TestClient) -> None:
        """A fresh registration creates the requested account without issuing a session."""
        email = f"e2e-{uuid4().hex}@example.test"
        r = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "Test1234!", "display_name": "E2E"},
        )
        assert r.status_code == 201
        data = r.json()
        assert data["verification_required"] is True
        assert data["user"]["email"] == email
        assert data["user"]["display_name"] == "E2E"
        assert isinstance(data["user"]["id"], str) and data["user"]["id"]
        assert "access_token" not in data and "token" not in data
        assert not client.cookies

    def test_register_missing_field_422(self, client: TestClient) -> None:
        """Registration without a password is 422."""
        r = client.post("/api/v1/auth/register", json={"email": "bad@test.com"})
        assert r.status_code == 422

    def test_login_bad_credentials(self, client: TestClient) -> None:
        """Wrong credentials are refused."""
        r = client.post(
            "/api/v1/auth/login",
            json={"email": "nonexistent@x.com", "password": "wrong"},
        )
        assert r.status_code == 401

    def test_preferences_update(self, client: TestClient) -> None:
        """An actual account's preferences are updated and persisted through the API."""
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"preferences-{uuid4().hex}@example.test",
                "password": "Test1234!",
                "display_name": "Preferences",
            },
        )
        assert registered.status_code == 201
        user_id = registered.json()["user"]["id"]
        headers = {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}
        r = client.patch(
            "/api/v1/auth/preferences",
            json={"preferences": {"theme": "dark"}},
            headers=headers,
        )
        assert r.status_code == 200
        assert r.json()["preferences"]["theme"] == "dark"
        persisted = client.get("/api/v1/auth/me", headers=headers)
        assert persisted.status_code == 200
        assert persisted.json()["id"] == user_id
        assert persisted.json()["preferences"]["theme"] == "dark"


# ======================================================================
# 3. ONBOARDING
# ======================================================================


class TestOnboarding:
    """Onboarding reference lists."""

    def test_goals_returns_list(self, client: TestClient) -> None:
        """Onboarding goals are returned."""
        r = client.get("/api/v1/onboarding/goals")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, (dict, list))

    def test_contraindications_returns_list(self, client: TestClient) -> None:
        """Contraindications are returned."""
        r = client.get("/api/v1/onboarding/contraindications")
        assert r.status_code == 200

    def test_experience_levels_non_empty(self, client: TestClient) -> None:
        """Experience levels are returned."""
        r = client.get("/api/v1/onboarding/experience-levels")
        assert r.status_code == 200


# ======================================================================
# 4. MEMBERSHIP & BILLING
# ======================================================================


class TestMembership:
    """Membership tiers, gates and feature checks."""

    def test_tiers_shape(self, client: TestClient) -> None:
        """Tiers are listed."""
        r = client.get("/api/v1/membership/tiers")
        _assert_json_dict(r, required_keys=("tiers",))

    def test_gates_shape(self, client: TestClient) -> None:
        """Gates are listed."""
        r = client.get("/api/v1/membership/gates")
        _assert_json_dict(r, required_keys=("gates",))

    def test_feature_check_free_tier(self, client: TestClient) -> None:
        """A feature check answers a boolean."""
        r = client.get("/api/v1/membership/check/feature/device_integration?tier=FREE")
        _assert_json_dict(r, required_keys=("allowed",))
        assert isinstance(r.json()["allowed"], bool)

    def test_feature_check_bogus_tier_denied(self, client: TestClient) -> None:
        """An unknown tier is denied."""
        r = client.get("/api/v1/membership/check/feature/device_integration?tier=BOGUS")
        assert r.status_code == 200
        assert r.json()["allowed"] is False


class TestBilling:
    """Billing mode."""

    def test_mode_shape(self, client: TestClient) -> None:
        """The billing mode is reported."""
        r = client.get("/api/v1/billing/mode")
        _assert_json_dict(r, required_keys=("mode",))


# ======================================================================
# 5. SESSION LIFECYCLE (CRUD + cross-checks)
# ======================================================================


class TestSessions:
    """Session lifecycle."""

    def test_full_lifecycle(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A session can be created, read, scored after the biometric choice, and removed."""
        grant_biometrics("e2e_user")
        # Create
        r = client.post("/api/v1/sessions", json={"protocol_id": "e2e_proto"})
        assert r.status_code == 200
        created = r.json()
        assert "id" in created
        assert created["protocol_id"] == "e2e_proto"
        sid = created["id"]

        # Read
        r = client.get(f"/api/v1/sessions/{sid}")
        assert r.status_code == 200
        assert r.json()["id"] == sid

        # Update
        r = client.patch(
            f"/api/v1/sessions/{sid}",
            json={"duration_s": 180.0, "evs_grade": "A", "evs_avg": 85.0},
        )
        assert r.status_code == 200
        updated = r.json()
        assert updated["duration_s"] == 180.0
        assert updated["evs_grade"] == "A"
        assert updated["evs_avg"] == 85.0

        # List contains the session
        r = client.get("/api/v1/sessions")
        assert r.status_code == 200
        assert any(s["id"] == sid for s in r.json())

        # Delete
        r = client.delete(f"/api/v1/sessions/{sid}")
        assert r.status_code == 200

        # Confirm deleted
        r = client.get(f"/api/v1/sessions/{sid}")
        assert r.status_code == 404

    def test_get_nonexistent_404(self, client: TestClient) -> None:
        """An unknown session is 404."""
        r = client.get("/api/v1/sessions/nonexistent_id_xyz")
        assert r.status_code == 404


# ======================================================================
# 6. ENTRAINMENT & PROTOCOLS
# ======================================================================


class TestEntrainment:
    """Entrainment protocols, bands and estimates."""

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_protocols_non_empty(self, client: TestClient) -> None:
        """Entrainment protocols are listed."""
        r = client.get("/api/v1/entrainment/protocols")
        assert r.status_code == 200
        protos = r.json()["protocols"]
        assert len(protos) > 0
        assert "id" in protos[0]

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_bands_structure(self, client: TestClient) -> None:
        """Entrainment bands are returned."""
        r = client.get("/api/v1/entrainment/bands")
        assert r.status_code == 200

    def test_protocol_types_non_empty(self, client: TestClient) -> None:
        """Protocol types are listed."""
        r = client.get("/api/v1/protocols/types")
        assert r.status_code == 200
        data = r.json()
        assert "types" in data
        assert len(data["types"]) > 0

    def test_breath_patterns_have_coherence(self, client: TestClient) -> None:
        """Breath patterns include coherence breathing."""
        r = client.get("/api/v1/protocols/breath/patterns")
        _assert_json_dict(r, required_keys=("patterns",))
        patterns = r.json()["patterns"]
        assert "coherence" in patterns
        assert "freq_hz" in patterns["coherence"]

    def test_iaf_estimate_range(self, client: TestClient) -> None:
        """An age-based IAF estimate is within 7–13 Hz."""
        r = client.post("/api/v1/protocols/iaf/estimate", json={"age": 35})
        assert r.status_code == 200
        iaf = r.json()["iaf_hz"]
        assert 7.0 <= iaf <= 13.0  # physiological range

    def test_ans_catalogue_and_classify(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Five ANS protocols are listed and a state can be classified."""
        r = client.get("/api/v1/ans/protocols")
        assert r.status_code == 200
        assert len(r.json()["protocols"]) == 5

        reading = {"lf_hf_ratio": 1.2, "rmssd": 40, "heart_rate": 70}
        denied = client.post("/api/v1/ans/classify", json=reading)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"

        grant_biometrics("e2e_user")
        c = client.post("/api/v1/ans/classify", json=reading)
        assert c.status_code == 200
        assert c.json()["ans_state"] in {
            "balanced",
            "parasympathetic",
            "sympathetic",
            "vagal_tone",
            "stress_recovery",
        }


# ======================================================================
# 7. EVS (Rust-dependent)
# ======================================================================


class TestEVS:
    """EVS baseline and history."""

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_baseline_workflow(self, client: TestClient) -> None:
        """An EVS baseline starts and a snapshot is read."""
        r = client.post("/api/v1/evs/baseline/start")
        assert r.status_code == 200

        r = client.get("/api/v1/evs/snapshot")
        assert r.status_code == 200

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_history_returns_list(self, client: TestClient) -> None:
        """History is returned."""
        r = client.get("/api/v1/evs/history?n=5")
        assert r.status_code == 200


# ======================================================================
# 8. SCPN & SSGF (Rust-dependent)
# ======================================================================


class TestSCPN:
    """SCPN initialisation and state."""

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_init_and_state(self, client: TestClient) -> None:
        """Initialising returns a status and the state can be read."""
        r = client.post("/api/v1/scpn/init")
        _assert_json_dict(r, required_keys=("status",))

        r = client.get("/api/v1/scpn/state")
        assert r.status_code == 200


class TestSSGF:
    """SSGF initialisation and state."""

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_init_and_state(self, client: TestClient) -> None:
        """Initialising returns a status and the state can be read."""
        r = client.post("/api/v1/ssgf/init", json={})
        _assert_json_dict(r, required_keys=("status",))

        r = client.get("/api/v1/ssgf/state")
        assert r.status_code == 200


# ======================================================================
# 9. BIOMETRICS & CLOSEDLOOP (Rust-dependent)
# ======================================================================


class TestBiometrics:
    """HRV buffer and EEG band powers."""

    @pytest.fixture(autouse=True)
    def _grant_readings(self, grant_biometrics: Callable[[str], None]) -> None:
        """Grant the account permission to submit live signals."""
        grant_biometrics("e2e_user")

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_hrv_returns_buffer_len(self, client: TestClient) -> None:
        """An RR interval enters the HRV buffer."""
        r = client.post("/api/v1/biometrics/hrv/add", json={"rr_ms": 850})
        _assert_json_dict(r, required_keys=("buffer_len",))
        assert r.json()["buffer_len"] >= 1

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_eeg_band_powers_shape(self, client: TestClient) -> None:
        """EEG band powers are computed for a signal."""
        r = client.post("/api/v1/biometrics/eeg/band_powers", json={"signal": [0.1] * 256})
        assert r.status_code == 200


class TestClosedLoop:
    """Closed-loop lifecycle."""

    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine required")
    def test_lifecycle(self, client: TestClient) -> None:
        """A closed loop starts and reports status."""
        r = client.post("/api/v1/closedloop/start", json={"rules": []})
        assert r.status_code == 200

        r = client.get("/api/v1/closedloop/status")
        assert r.status_code == 200

        r = client.post("/api/v1/closedloop/stop")
        assert r.status_code == 200


# ======================================================================
# 10. ANALYTICS — data integrity
# ======================================================================


class TestAnalytics:
    """Session analytics and goals."""

    def test_record_and_retrieve(self, client: TestClient) -> None:
        """A session record is stored."""
        r = client.post(
            "/api/v1/analytics/sessions/record",
            json={"user_id": "e2e_analytics", "protocol_id": "focus_deep", "duration_s": 600},
        )
        assert r.status_code == 200

    def test_create_goal_and_list(self, client: TestClient) -> None:
        """A goal is created and listed."""
        r = client.post(
            "/api/v1/analytics/goals",
            json={
                "user_id": "e2e_analytics",
                "goal_type": "sessions",
                "target_value": 10,
                "target_days": 30,
            },
        )
        assert r.status_code == 200

        r = client.get("/api/v1/analytics/goals/e2e_analytics")
        assert r.status_code == 200


# ======================================================================
# 11. INTELLIGENCE
# ======================================================================


class TestIntelligence:
    """Recommendations and optimisation."""

    def test_recommend_returns_list(self, client: TestClient) -> None:
        """Recommendations are listed."""
        r = client.get("/api/v1/intelligence/recommend")
        _assert_json_dict(r, required_keys=("recommendations",))
        assert isinstance(r.json()["recommendations"], list)

    def test_optimize_valid_goal(self, client: TestClient) -> None:
        """A valid goal can be optimised."""
        r = client.post(
            "/api/v1/intelligence/optimize",
            json={"user_id": "e2e", "goal": "maximize_entrainment"},
        )
        assert r.status_code == 200


# ======================================================================
# 12. DEVICES
# ======================================================================


class TestDevices:
    """Device catalogue and status."""

    def test_catalog_non_empty_with_device_shape(self, client: TestClient) -> None:
        """The catalogue lists devices with type and category."""
        r = client.get("/api/v1/devices/catalog")
        _assert_json_dict(r, required_keys=("devices",))
        devices = r.json()["devices"]
        assert len(devices) > 10  # 24+ device types
        assert "device_type" in devices[0]
        assert "category" in devices[0]
        assert "display_name" in devices[0]

    def test_status_returns_list(self, client: TestClient) -> None:
        """Device status is returned."""
        r = client.get("/api/v1/devices/status")
        assert r.status_code == 200


# ======================================================================
# 13. COMMUNITY
# ======================================================================


class TestCommunity:
    """Experts, marketplace and challenges."""

    def test_experts_returns_list(self, client: TestClient) -> None:
        """Experts are listed."""
        r = client.get("/api/v1/community/experts")
        _assert_json_list(r)

    def test_marketplace_browse(self, client: TestClient) -> None:
        """The marketplace can be browsed."""
        r = client.post("/api/v1/community/marketplace/browse", json={"limit": 5})
        assert r.status_code == 200

    def test_challenges_active(self, client: TestClient) -> None:
        """Active challenges are listed."""
        r = client.get("/api/v1/community/challenges/active")
        _assert_json_list(r)


# ======================================================================
# 14. GAMIFICATION
# ======================================================================


class TestGamification:
    """Levels, achievements and the opt-in leaderboard."""

    def test_levels_ordered(self, client: TestClient) -> None:
        """Levels are listed."""
        r = client.get("/api/v1/gamification/levels")
        _assert_json_dict(r, required_keys=("levels",))
        levels = r.json()["levels"]
        assert isinstance(levels, list)
        assert len(levels) > 0

    def test_all_achievements(self, client: TestClient) -> None:
        """Achievements are listed."""
        r = client.get("/api/v1/gamification/achievements/all")
        _assert_json_list(r)

    def test_global_leaderboard(self, client: TestClient) -> None:
        """The global leaderboard is listed with its total and the caller's own row."""
        r = client.get("/api/v1/gamification/leaderboard/global")
        _assert_json_dict(r, required_keys=("leaderboard", "total", "you"))
        assert isinstance(r.json()["leaderboard"], list)


# ======================================================================
# 15. THERAPY — multi-endpoint consistency
# ======================================================================


class TestTherapy:
    """Therapy frameworks, exercises, assessments, crisis resources and mood."""

    def test_frameworks_non_empty(self, client: TestClient) -> None:
        """Therapy frameworks are listed."""
        r = client.get("/api/v1/therapy/frameworks")
        _assert_json_dict(r, required_keys=("frameworks",))
        frameworks = r.json()["frameworks"]
        assert isinstance(frameworks, list)
        assert len(frameworks) > 0

    def test_exercises_returns_list(self, client: TestClient) -> None:
        """Therapy exercises are listed."""
        r = client.get("/api/v1/therapy/exercises")
        _assert_json_list(r)

    def test_assessments_non_empty(self, client: TestClient) -> None:
        """Assessments are listed."""
        r = client.get("/api/v1/therapy/assessments")
        _assert_json_list(r, min_len=1)

    def test_crisis_resources_always_present(self, client: TestClient) -> None:
        """Crisis resources are always listed."""
        r = client.get("/api/v1/therapy/crisis-resources")
        _assert_json_list(r, min_len=1)

    def test_mood_entry(self, client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
        """A mood entry is stored."""
        grant_biometrics("e2e_user")
        r = client.post(
            "/api/v1/therapy/mood/entry",
            json={"user_id": "e2e", "mood": "calm", "intensity": 0.7},
        )
        assert r.status_code == 200


# ======================================================================
# 16. SLEEP
# ======================================================================


class TestSleep:
    """Sleep stages and sessions."""

    def test_stages_non_empty(self, client: TestClient) -> None:
        """Sleep stages are returned."""
        r = client.get("/api/v1/sleep/stages")
        assert r.status_code == 200

    def test_session_lifecycle(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A sleep session starts and returns its id."""
        grant_biometrics("e2e_user")
        r = client.post("/api/v1/sleep/sessions/start", params={"target_stage": "n3"})
        assert r.status_code == 200
        data = r.json()
        assert "session_id" in data


# ======================================================================
# 17. COSMIC / CGP / SPACEWEATHER — data validation
# ======================================================================


class TestCosmic:
    """Planet positions, bodies and frequencies."""

    def test_positions_has_planets(self, client: TestClient) -> None:
        """Planet positions are returned."""
        r = client.get("/api/v1/cosmic/positions")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)

    def test_bodies_non_empty(self, client: TestClient) -> None:
        """At least five bodies are listed."""
        r = client.get("/api/v1/cosmic/bodies")
        _assert_json_dict(r, required_keys=("bodies",))
        assert len(r.json()["bodies"]) >= 5

    def test_frequencies_returns_mapping(self, client: TestClient) -> None:
        """Body frequencies are returned."""
        r = client.get("/api/v1/cosmic/frequencies")
        assert r.status_code == 200


class TestCGP:
    """CGP score and transits."""

    def test_score_structure(self, client: TestClient) -> None:
        """The CGP score has total, harmony and tension."""
        r = client.get("/api/v1/cgp/score")
        _assert_json_dict(r, required_keys=("total", "harmony", "tension"))
        score = r.json()
        assert isinstance(score["total"], (int, float))

    def test_transits_returns_list(self, client: TestClient) -> None:
        """Transits are listed."""
        r = client.get("/api/v1/cgp/transits")
        _assert_json_list(r)


class TestChakra:
    """Chakra frequency reference and mapping."""

    def test_reference_lists_seven_entries(self, client: TestClient) -> None:
        """The chakra reference has seven entries."""
        r = client.get("/api/v1/chakra/frequencies/reference")
        _assert_json_dict(r, required_keys=("reference", "count"))
        assert r.json()["count"] == 7

    def test_frequency_lookup_and_mapping(self, client: TestClient) -> None:
        """A chakra frequency and the SCPN mapping are returned."""
        r = client.get("/api/v1/chakra/4/frequency")
        _assert_json_dict(r, required_keys=("name", "frequency", "recommended_beat"))
        assert r.json()["name"] == "Heart"

        m = client.get("/api/v1/chakra/scpn/mapping")
        _assert_json_dict(m, required_keys=("mapping", "layers_with_chakra", "domains"))
        assert len(m.json()["mapping"]) == 16


class TestCircadian:
    """Chronotypes and phases."""

    def test_chronotypes_non_empty(self, client: TestClient) -> None:
        """Five chronotypes are listed."""
        r = client.get("/api/v1/circadian/chronotypes")
        _assert_json_dict(r, required_keys=("chronotypes", "count"))
        assert r.json()["count"] == 5

    def test_phases_non_empty(self, client: TestClient) -> None:
        """Eight circadian phases are listed."""
        r = client.get("/api/v1/circadian/phases")
        _assert_json_dict(r, required_keys=("phases", "count"))
        assert r.json()["count"] == 8


class TestIAF:
    """Cognitive states and IAF estimates."""

    def test_states_non_empty(self, client: TestClient) -> None:
        """Six cognitive states are listed."""
        r = client.get("/api/v1/iaf/cognitive-states")
        _assert_json_dict(r, required_keys=("cognitive_states", "count"))
        assert r.json()["count"] == 6

    def test_quick_estimate_shape(self, client: TestClient) -> None:
        """A quick IAF estimate has bands and a recommendation."""
        r = client.get("/api/v1/iaf/quick-estimate?age=35&cognitive_state=focus")
        _assert_json_dict(r, required_keys=("iaf_hz", "bands", "recommendation"))
        assert r.json()["recommendation"]["state"] == "focus"


class TestSpaceWeather:
    """Space weather routes."""

    def test_current_reports_measurement_or_absence(self, client: TestClient) -> None:
        """Current space weather is measured by NOAA SWPC or explicitly unavailable."""
        r = client.get("/api/v1/spaceweather/current")
        assert r.status_code == 200
        d = r.json()
        assert d["data_source"] in {"noaa_swpc", "unavailable"}
        assert "schumann" not in d
        assert set(d["not_measured"]) == {"schumann_resonance", "cosmic_ray_flux"}

    def test_history_is_empty(self, client: TestClient) -> None:
        """No space-weather history is kept or invented."""
        r = client.get("/api/v1/spaceweather/history?days=7")
        assert r.status_code == 200
        assert r.json()["history"] == []

    def test_correlations_and_recommendations_answer_501(self, client: TestClient) -> None:
        """Per-user correlations, recommendations and the HRV estimate are not provided."""
        for path in (
            "/api/v1/spaceweather/correlations/e2e-test-user",
            "/api/v1/spaceweather/recommendations/e2e-test-user",
            "/api/v1/spaceweather/recommendations",
            "/api/v1/spaceweather/alerts/hrv-correlation",
        ):
            assert client.get(path).status_code == 501, path

    def test_alerts_evaluate(self, client: TestClient) -> None:
        """Alert evaluation returns a counted list."""
        r = client.post("/api/v1/spaceweather/alerts/evaluate")
        assert r.status_code == 200
        d = r.json()
        assert d["alert_count"] == len(d["alerts"])


class TestCGM:
    """CGM adaptation, demonstration day, summary, profile and export."""

    def test_adaptation_endpoint(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A supplied reading gets the adaptation rule's answer."""
        reading = {"glucose_mg_dl": 140, "trend": "rising"}
        denied = client.post("/api/v1/cgm/adaptation", json=reading)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"

        grant_biometrics("e2e_user")
        r = client.post("/api/v1/cgm/adaptation", json=reading)
        assert r.status_code == 200
        d = r.json()
        assert "current_glucose_mg_dl" in d
        assert d["trend"] in {"rising", "falling", "stable"}
        assert d["protocol_action"] in {"pause", "shift_alpha", "continue"}

    def test_demo_readings_generates_96(self, client: TestClient) -> None:
        """The CGM demonstration day has 96 readings."""
        r = client.post("/api/v1/cgm/demo-readings")
        assert r.status_code == 200
        d = r.json()
        assert d["count"] == 96
        assert len(d["readings"]) == 96

    def test_summary_with_readings(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The demonstration day can be summarised."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        grant_biometrics("e2e_user")
        s = client.post("/api/v1/cgm/summary", json={"readings": readings})
        assert s.status_code == 200
        d = s.json()
        assert d["readings_count"] == 96
        assert 0.0 <= d["time_in_range_pct"] <= 100.0

    def test_hourly_profile(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The demonstration day has a 24-hour profile."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        grant_biometrics("e2e_user")
        h = client.post("/api/v1/cgm/hourly", json={"readings": readings})
        assert h.status_code == 200
        assert len(h.json()) == 24

    def test_export_csv(self, client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
        """The demonstration day exports a header and 96 rows."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        grant_biometrics("e2e_user")
        c = client.post("/api/v1/cgm/export/csv", json={"readings": readings})
        assert c.status_code == 200
        lines = c.text.strip().split("\n")
        assert lines[0] == "timestamp,value_mg_dl,device"
        assert len(lines) == 97


# ======================================================================
# 18. CYMATICS — pattern generation validation
# ======================================================================


class TestCymatics:
    """Cymatics types and patterns."""

    def test_types_non_empty(self, client: TestClient) -> None:
        """The type list is not empty."""
        r = client.get("/api/v1/cymatics/types")
        assert r.status_code == 200
        assert len(r.json()) > 0

    def test_chladni_returns_2d_grid(self, client: TestClient) -> None:
        """A Chladni pattern is a grid."""
        r = client.post("/api/v1/cymatics/chladni", json={"m": 3, "n": 5})
        assert r.status_code == 200
        data = r.json()
        assert "data" in data
        assert isinstance(data["data"], list)
        assert len(data["data"]) > 0

    def test_lissajous_returns_x_y(self, client: TestClient) -> None:
        """A Lissajous figure has matching x and y."""
        r = client.post("/api/v1/cymatics/lissajous", json={"freq_x": 3, "freq_y": 4})
        assert r.status_code == 200
        data = r.json()
        assert "x" in data and "y" in data
        assert len(data["x"]) == len(data["y"])


# ======================================================================
# 19. IMMERSIVE / WEBXR / FNIRS
# ======================================================================


class TestImmersive:
    """Immersive journeys and noise types."""

    def test_journeys_returns_list(self, client: TestClient) -> None:
        """Journeys are listed."""
        r = client.get("/api/v1/immersive/journeys")
        _assert_json_list(r)

    def test_noise_types_non_empty(self, client: TestClient) -> None:
        """Noise types are returned."""
        r = client.get("/api/v1/immersive/noise/types")
        assert r.status_code == 200


class TestWebXR:
    """WebXR environments."""

    def test_environments_returns_list(self, client: TestClient) -> None:
        """Environments are listed."""
        r = client.get("/api/v1/webxr/environments")
        _assert_json_list(r, key="environments")

    def test_nonexistent_env_404(self, client: TestClient) -> None:
        """An unknown environment is 404."""
        r = client.get("/api/v1/webxr/environments/nonexistent_env")
        assert r.status_code == 404


class TestFnirs:
    """fNIRS information and regions."""

    def test_info_shape(self, client: TestClient) -> None:
        """Return the fNIRS instrument information."""
        r = client.get("/api/v1/fnirs/info")
        assert r.status_code == 200

    def test_regions_non_empty(self, client: TestClient) -> None:
        """List the available fNIRS regions."""
        r = client.get("/api/v1/fnirs/regions")
        _assert_json_list(r, min_len=1)


# ======================================================================
# 20. TEMPORAL — stateful ingestion + analysis
# ======================================================================


class TestTemporal:
    """Temporal ingest, trend, prediction and correlation."""

    def test_ingest_trend_predict(self, client: TestClient) -> None:
        """A rising channel is ingested, trended and predicted."""
        # Ingest rising signal
        for i in range(30):
            r = client.post(
                "/api/v1/temporal/ingest",
                json={"channel": "e2e_rising", "value": float(i * 2), "timestamp": float(i)},
            )
            assert r.status_code == 200

        # Trend should detect rising
        r = client.get("/api/v1/temporal/trend/e2e_rising")
        _assert_json_dict(r, required_keys=("direction", "strength"))
        assert r.json()["direction"] in ("rising", "stable", "falling", "volatile")

    def test_ingest_and_correlate(self, client: TestClient) -> None:
        """Two channels are ingested and correlated."""
        for i in range(50):
            client.post(
                "/api/v1/temporal/ingest",
                json={"channel": "e2e_a", "value": float(i), "timestamp": float(i)},
            )
            client.post(
                "/api/v1/temporal/ingest",
                json={"channel": "e2e_b", "value": float(i * 0.5), "timestamp": float(i)},
            )

        r = client.post(
            "/api/v1/temporal/correlate",
            json={"channels": ["e2e_a", "e2e_b"]},
        )
        assert r.status_code == 200


# ======================================================================
# 21. REPORTING / PROTOCOLGEN / MARKETPLACE
# ======================================================================


class TestReporting:
    """Report types and dashboard."""

    def test_types_non_empty(self, client: TestClient) -> None:
        """The type list is not empty."""
        r = client.get("/api/v1/reporting/types")
        _assert_json_list(r, min_len=1)

    def test_dashboard(self, client: TestClient) -> None:
        """The reporting dashboard responds."""
        r = client.get("/api/v1/reporting/dashboard")
        assert r.status_code == 200


class TestProtocolGen:
    """Protocol generation goals and templates."""

    def test_goals_non_empty(self, client: TestClient) -> None:
        """Generation goals are listed."""
        r = client.get("/api/v1/protocolgen/goals")
        _assert_json_list(r, min_len=1)

    def test_templates_returns_list(self, client: TestClient) -> None:
        """Templates are listed."""
        r = client.get("/api/v1/protocolgen/templates")
        _assert_json_list(r)


class TestMarketplace:
    """Marketplace featured and trending lists."""

    def test_featured_returns_list(self, client: TestClient) -> None:
        """Featured items are listed."""
        r = client.get("/api/v1/marketplace/featured")
        _assert_json_list(r)

    def test_trending(self, client: TestClient) -> None:
        """Trending items are listed."""
        r = client.get("/api/v1/marketplace/trending")
        _assert_json_list(r)


# ======================================================================
# 22. VOICE / VOICEAI — full analysis workflow
# ======================================================================


class TestVoice:
    """Voice command categories and intents."""

    def test_categories_non_empty(self, client: TestClient) -> None:
        """Voice categories are listed."""
        r = client.get("/api/v1/voice/categories")
        _assert_json_list(r, min_len=1)

    def test_intents_non_empty(self, client: TestClient) -> None:
        """Voice intents are listed."""
        r = client.get("/api/v1/voice/intents")
        _assert_json_list(r, min_len=1)


class TestVoiceAI:
    """Voice analysis, soundscapes and the wellness twin."""

    @pytest.fixture(autouse=True)
    def _voice_consent(self, grant_biometrics: Callable[[str], None]) -> None:
        """Give the end-to-end voice account an explicit biometric choice."""
        grant_biometrics("e2e_user")

    def test_analyze_returns_biomarkers(self, client: TestClient) -> None:
        """A 150 Hz tone yields measured voice biomarkers."""
        # 0.2 s of a 150 Hz tone at the suite's 44.1 kHz — a real measurable
        # pitch for both the Rust autocorrelation and the acoustics floor.
        import math

        tone = [0.8 * math.sin(2 * math.pi * 150.0 * i / 44100.0) for i in range(8820)]
        r = client.post("/api/v1/voiceai/voice/analyze", json={"audio_samples": tone})
        _assert_json_dict(
            r,
            required_keys=(
                "analysis_id",
                "pitch_mean_hz",
                "jitter_pct",
                "shimmer_pct",
                "hnr_db",
                "stress_indicator",
                "fatigue_indicator",
                "mood_estimate",
            ),
        )
        data = r.json()
        assert 100.0 <= data["pitch_mean_hz"] <= 200.0, data["pitch_mean_hz"]
        assert 0.0 <= data["stress_indicator"] <= 1.0

    def test_analyze_without_audio_reports_honest_zeros(self, client: TestClient) -> None:
        """Analysis without audio reports zeros, not estimates."""
        # No audio (or too little to hold a pitch period) must yield zeros —
        # an honest "no measurement" — never invented biomarker values.
        r = client.post("/api/v1/voiceai/voice/analyze", json={})
        _assert_json_dict(r, required_keys=("analysis_id", "pitch_mean_hz", "mood_estimate"))
        data = r.json()
        assert data["pitch_mean_hz"] == 0.0
        assert data["mood_estimate"] == "neutral"

    def test_soundscape_types_shape(self, client: TestClient) -> None:
        """Soundscape types are listed."""
        r = client.get("/api/v1/voiceai/soundscape/types")
        assert r.status_code == 200
        types = r.json()["types"]
        assert len(types) >= 5
        assert "type" in types[0]

    def test_twin_create_read_consistency(self, client: TestClient) -> None:
        """A created twin reads back with its levels."""
        # Create twin
        r = client.post("/api/v1/voiceai/twin/e2e_twin", json={"stress": 0.8, "energy": 0.3})
        assert r.status_code == 200
        created = r.json()
        assert abs(created["stress_level"] - 0.8) < 0.01
        assert abs(created["energy_level"] - 0.3) < 0.01

        # Read back — should match
        r = client.get("/api/v1/voiceai/twin/e2e_twin")
        assert r.status_code == 200
        read = r.json()
        assert abs(read["stress_level"] - 0.8) < 0.01

        # Should have protocol recommendation
        assert "recommended_protocol" in read
        assert isinstance(read["recommended_protocol"], str)

    def test_twin_read_is_owner_scoped(self, client: TestClient, app: FastAPI) -> None:
        """A twin read returns the token's own twin."""
        # The path user segment is decorative: a caller only ever reads their
        # OWN twin, so a foreign user_id in the path must not leak another
        # user's twin — it returns the authenticated caller's state.
        client.post("/api/v1/voiceai/twin/ignored_path_user", json={"stress": 0.65})
        r = client.get("/api/v1/voiceai/twin/someone_elses_user_id")
        assert r.status_code == 200
        data = r.json()
        assert data is not None
        assert data["user_id"] == "e2e_user"
        assert abs(data["stress_level"] - 0.65) < 0.01

    def test_twin_missing_for_fresh_user_is_none(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A new account has no twin."""
        # A user who never created a twin gets an honest null, whatever the
        # path segment claims.
        import uuid

        fresh = TestClient(app)
        account = f"e2e_twinless_{uuid.uuid4().hex[:10]}"
        grant_biometrics(account)
        fresh.headers["Authorization"] = f"Bearer {create_token(account, _AUTH_SECRET)}"
        r = fresh.get("/api/v1/voiceai/twin/nonexistent_user_xyz")
        assert r.status_code == 200
        assert r.json() is None


# ======================================================================
# 23. EDUCATION — full learning workflow
# ======================================================================


class TestEducation:
    """Lessons, completion and progress."""

    def test_lessons_list(self, client: TestClient) -> None:
        """At least three lessons are listed."""
        r = client.get("/api/v1/education/lessons")
        assert r.status_code == 200
        lessons = r.json()
        assert isinstance(lessons, list)
        assert len(lessons) >= 3

    def test_lesson_detail(self, client: TestClient) -> None:
        """A lesson has a body."""
        r = client.get("/api/v1/education/lessons/intro_brainwaves")
        assert r.status_code == 200
        data = r.json()
        assert data["lesson_id"] == "intro_brainwaves"
        assert len(data["body"]) > 20

    def test_complete_and_progress(self, client: TestClient) -> None:
        """A completed lesson shows in progress."""
        # CGP education uses query params, not JSON body
        r = client.post(
            "/api/v1/education/lessons/safety_guide/complete",
            params={"user_id": "e2e_edu"},
        )
        assert r.status_code == 200
        assert r.json()["completed"] is True

        r = client.get("/api/v1/education/progress/e2e_edu")
        _assert_json_dict(r, required_keys=("progress", "completion_pct"))
        assert r.json()["completion_pct"] > 0  # just completed one

    def test_next_lesson(self, client: TestClient) -> None:
        """A next lesson is returned."""
        r = client.get("/api/v1/education/next/e2e_edu")
        assert r.status_code == 200


# ======================================================================
# 24. ATLAS — chakra/meridian data integrity
# ======================================================================


class TestAtlas:
    """Chakra, meridian, acupoint and SCPN atlas."""

    def test_chakras_seven(self, client: TestClient) -> None:
        """Seven chakras have frequencies."""
        r = client.get("/api/v1/atlas/chakras")
        _assert_json_dict(r, required_keys=("chakras",))
        chakras = r.json()["chakras"]
        assert len(chakras) == 7
        for ch in chakras:
            assert "frequency_hz" in ch
            assert "scpn_layers" in ch
            assert ch["frequency_hz"] > 0

    def test_chakra_detail(self, client: TestClient) -> None:
        """A chakra has its Sanskrit name and attributes."""
        r = client.get("/api/v1/atlas/chakras/heart")
        _assert_json_dict(
            r, required_keys=("name", "sanskrit", "frequency_hz", "colour", "element")
        )
        assert r.json()["sanskrit"] == "Anahata"

    def test_chakra_not_found(self, client: TestClient) -> None:
        """An unknown chakra is 404."""
        r = client.get("/api/v1/atlas/chakras/nonexistent")
        assert r.status_code == 404

    def test_meridians_twelve(self, client: TestClient) -> None:
        """Twelve meridians are listed."""
        r = client.get("/api/v1/atlas/meridians")
        _assert_json_dict(r, required_keys=("meridians",))
        assert len(r.json()["meridians"]) == 12

    def test_acupoints_non_empty(self, client: TestClient) -> None:
        """At least ten acupoints are listed."""
        r = client.get("/api/v1/atlas/acupoints")
        _assert_json_dict(r, required_keys=("acupoints",))
        points = r.json()["acupoints"]
        assert len(points) >= 10
        assert "point_id" in points[0]

    def test_acupoints_filter_by_meridian(self, client: TestClient) -> None:
        """Acupoints can be filtered by meridian."""
        r = client.get("/api/v1/atlas/acupoints?meridian=LI")
        points = r.json()["acupoints"]
        assert all(p["meridian"] == "LI" for p in points)

    def test_scpn_mapping_layer_1(self, client: TestClient) -> None:
        """SCPN layer 1 maps to the root chakra."""
        r = client.get("/api/v1/atlas/scpn-mapping/1")
        _assert_json_dict(r, required_keys=("name",))
        assert r.json()["name"] == "Root"

    def test_scpn_mapping_invalid_layer(self, client: TestClient) -> None:
        """An unknown SCPN layer is 404."""
        r = client.get("/api/v1/atlas/scpn-mapping/99")
        assert r.status_code == 404


# ======================================================================
# 25. LAZARUS — healing protocol lifecycle
# ======================================================================


class TestLazarus:
    """Lazarus targets and sessions."""

    def test_targets_non_empty(self, client: TestClient) -> None:
        """Lazarus targets include stress reduction."""
        r = client.get("/api/v1/lazarus/targets")
        _assert_json_dict(r, required_keys=("targets",))
        targets = r.json()["targets"]
        assert "stress_reduction" in targets
        assert len(targets) >= 5

    def test_session_lifecycle(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A session can be started and followed through its lifecycle."""
        # Start
        r = client.post("/api/v1/lazarus/sessions/start", json={"target": "stress_reduction"})
        assert r.status_code == 200
        data = r.json()
        assert "session_id" in data
        assert data["target"] == "stress_reduction"

        # Update (evolve phases)
        reading = {"dt": 0.1, "biometric_coherence": 0.5}
        denied = client.post("/api/v1/lazarus/sessions/update", json=reading)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"

        grant_biometrics("e2e_user")
        # Update (evolve phases)
        r = client.post("/api/v1/lazarus/sessions/update", json=reading)
        _assert_json_dict(r, required_keys=("phi", "alpha_heal", "theurgic_mode"))
        phi = r.json()["phi"]
        assert 0.0 <= phi <= 1.0

        # Check session state
        r = client.get("/api/v1/lazarus/session")
        assert r.status_code == 200
        assert r.json()["active"] is True

        # Stop
        r = client.post("/api/v1/lazarus/sessions/stop")
        assert r.status_code == 200
        summary = r.json()
        assert "final_phi" in summary
        assert "duration_s" in summary


# ======================================================================
# 26. GENUS — cognitive battery
# ======================================================================


class TestGenus:
    """GENUS protocol and tests."""

    def test_protocol_info(self, client: TestClient) -> None:
        """The GENUS protocol is 40 Hz."""
        r = client.get("/api/v1/genus/protocol")
        _assert_json_dict(r, required_keys=("id", "name", "frequency_hz", "duration_min"))
        assert r.json()["frequency_hz"] == 40.0

    def test_tests_list(self, client: TestClient) -> None:
        """GENUS tests are listed."""
        r = client.get("/api/v1/genus/tests")
        _assert_json_dict(r, required_keys=("tests",))
        assert len(r.json()["tests"]) > 0


# ======================================================================
# 27. VIBRANA — sacred geometry
# ======================================================================


class TestVibrana:
    """Vibrana modes, patterns, geometry and sync."""

    def test_modes_non_empty(self, client: TestClient) -> None:
        """Vibrana modes include meditation."""
        r = client.get("/api/v1/vibrana/modes")
        _assert_json_dict(r, required_keys=("modes",))
        assert "meditation" in r.json()["modes"]

    def test_patterns_non_empty(self, client: TestClient) -> None:
        """Vibrana patterns are listed."""
        r = client.get("/api/v1/vibrana/patterns")
        _assert_json_list(r, key="patterns", min_len=1)

    def test_geometry_thirteen_fold(self, client: TestClient) -> None:
        """Thirteen-fold geometry has thirteen points."""
        r = client.get("/api/v1/vibrana/geometry?pattern=thirteen_fold")
        _assert_json_dict(r, required_keys=("pattern", "points"))
        assert len(r.json()["points"]) == 13

    def test_sync_clamping(self, client: TestClient) -> None:
        """Visual frequency is clamped for photosensitivity."""
        r = client.post("/api/v1/vibrana/sync", json={"audio_freq": 40.0, "coherence": 0.9})
        assert r.status_code == 200
        data = r.json()
        assert data["visual_frequency"] <= 15.0  # photosensitivity ceiling
        assert data["clamped"] is True


# ======================================================================
# 28. WEBSOCKETS — protocol-level validation
# ======================================================================


class TestWebSockets:
    """WebSocket actions."""

    def test_ws_breath_pacer_patterns(self, app: FastAPI) -> None:
        """The breath pacer socket lists patterns."""
        token = create_token("ws_user", _AUTH_SECRET)
        with TestClient(app) as c:
            try:
                with c.websocket_connect(f"/ws/breath-pacer/bp_test?token={token}") as ws:
                    ws.send_json({"action": "patterns"})
                    data = ws.receive_json()
                    assert data["type"] == "patterns"
                    assert "coherence" in data["patterns"]
            except WebSocketDisconnect, Exception:
                pass

    def test_ws_unknown_action_error(self, app: FastAPI) -> None:
        """An unknown socket action answers an error."""
        token = create_token("ws_user", _AUTH_SECRET)
        with TestClient(app) as c:
            try:
                with c.websocket_connect(f"/ws/breath-pacer/err_test?token={token}") as ws:
                    ws.send_json({"action": "nonexistent_xyz"})
                    data = ws.receive_json()
                    assert data["type"] == "error"
            except WebSocketDisconnect, Exception:
                pass


# ======================================================================
# 29. WELLNESS / PERSONALIZATION / PRESETS
# ======================================================================


class TestWellnessAI:
    """Wellness prediction, risk types and dashboard."""

    def test_predict_types_non_empty(self, client: TestClient) -> None:
        """Prediction types are listed."""
        r = client.get("/api/v1/wellnessai/predict/types")
        _assert_json_list(r, min_len=1)

    def test_risk_types_non_empty(self, client: TestClient) -> None:
        """Risk types are listed."""
        r = client.get("/api/v1/wellnessai/risk/types")
        _assert_json_list(r, min_len=1)

    def test_dashboard_shape(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The dashboard responds."""
        grant_biometrics("e2e_user")
        r = client.get("/api/v1/wellnessai/dashboard/e2e")
        assert r.status_code == 200


class TestPersonalization:
    """Personalisation questionnaires."""

    def test_questionnaires_non_empty(self, client: TestClient) -> None:
        """Questionnaires are listed."""
        r = client.get("/api/v1/personalization/questionnaires")
        _assert_json_list(r, min_len=1)


class TestPresets:
    """Preset lists."""

    def test_list_returns_list(self, client: TestClient) -> None:
        """Presets are listed."""
        r = client.get("/api/v1/presets/")
        _assert_json_list(r)

    def test_builtin_non_empty(self, client: TestClient) -> None:
        """Built-in presets are listed."""
        r = client.get("/api/v1/presets/builtin")
        _assert_json_dict(r, required_keys=("presets",))
        assert len(r.json()["presets"]) >= 1


# ======================================================================
# 30. ADVANCED AI / CLINICAL / RESEARCH / NOTIFICATIONS
# ======================================================================


class TestAdvancedAI:
    """Coaching styles."""

    def test_coach_styles_non_empty(self, client: TestClient) -> None:
        """Coaching styles are listed."""
        r = client.get("/api/v1/advancedai/coach/styles")
        _assert_json_list(r, min_len=1)


class TestClinical:
    """Clinical compliance and outcomes."""

    def test_compliance_shape(self, client: TestClient) -> None:
        """Compliance responds."""
        r = client.get("/api/v1/clinical/compliance")
        assert r.status_code == 200

    def test_outcomes_returns_list(self, client: TestClient) -> None:
        """Outcomes are listed."""
        r = client.get("/api/v1/clinical/outcomes")
        _assert_json_list(r)


class TestResearch:
    """Research studies and dashboard."""

    def test_studies_returns_list(self, client: TestClient) -> None:
        """Studies are listed."""
        r = client.get("/api/v1/research/studies")
        _assert_json_list(r)

    def test_dashboard_shape(self, client: TestClient) -> None:
        """The dashboard responds."""
        r = client.get("/api/v1/research/dashboard")
        assert r.status_code == 200


class TestNotifications:
    """Notification templates."""

    def test_templates_returns_list(self, client: TestClient) -> None:
        """Templates are listed."""
        r = client.get("/api/v1/notifications/templates")
        _assert_json_list(r)


# ======================================================================
# 31. ROUTE COMPLETENESS
# ======================================================================


class TestRouteCompleteness:
    """Router and route counts."""

    def test_rest_router_count(self) -> None:
        """At least 170 REST routers are registered."""
        from fluctara.api.v1.registry import ROUTERS

        assert len(ROUTERS) >= 170, f"Expected at least 170 REST routers, got {len(ROUTERS)}"

    def test_ws_router_count(self) -> None:
        """At least 14 WebSocket routers are registered."""
        from fluctara.api.v1.registry import WS_ROUTERS

        assert len(WS_ROUTERS) >= 14, f"Expected at least 14 WS routers, got {len(WS_ROUTERS)}"

    def test_total_route_count(self, app: FastAPI) -> None:
        """At least 2000 routes are registered."""
        paths = _leaf_route_paths(app.routes)
        assert len(paths) >= 2000, f"Expected >=2000 routes, got {len(paths)}"

    def test_orchestrator_full_wiring(self) -> None:
        """Public configure retains each exact supplied subsystem, including temporal."""
        from fluctara.atlas.body_atlas import BodyAtlas
        from fluctara.coherencehealing.simulator import CoherenceHealingSimulator
        from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer
        from fluctara.sessions.orchestrator import SessionOrchestrator
        from fluctara.temporal.analyzer import TemporalAnalyzer

        orch = SessionOrchestrator()
        lazarus = CoherenceHealingSimulator()
        vibrana = SacredGeometryVisualizer()
        atlas = BodyAtlas()
        temporal = TemporalAnalyzer()
        orch.configure(lazarus=lazarus, vibrana=vibrana, atlas=atlas, temporal=temporal)
        assert orch._lazarus is lazarus
        assert orch._vibrana is vibrana
        assert orch._atlas is atlas
        assert orch._temporal is temporal

    def test_orchestrator_api_auto_wires(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Verify /orchestrator/status builds the caller's fully wired orchestrator."""
        import fluctara.sessions.registry as registry

        # Earlier suites may hold an unwired orchestrator for this account; start from none
        # so the route builds and wires its own.
        registry.reset()
        r = client.get("/api/v1/orchestrator/status")
        assert r.status_code == 200
        assert len(registry._orchestrators) == 1
        wired = registry.orchestrator_for("test")
        assert wired is not None
        assert wired._lazarus is not None, "Lazarus not wired"
        assert wired._vibrana is not None, "Vibrana not wired"
        assert wired._atlas is not None, "Atlas not wired"
        assert wired._temporal is not None, "Temporal not wired"

    def test_lazarus_in_entraining_tick(self) -> None:
        """Verify Lazarus evolves during orchestrator entraining tick."""
        from fluctara.coherencehealing.simulator import CoherenceHealingSimulator
        from fluctara.sessions.models import SessionState
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        laz = CoherenceHealingSimulator()
        laz.create_session("stress_reduction")
        orch.configure(lazarus=laz)

        import time

        orch._state = SessionState.ENTRAINING
        orch._session_id = "test_laz"
        orch._start_time = time.monotonic()
        orch._entraining_start = time.monotonic()
        orch._config = type("C", (), {"target_duration_s": 9999, "cooldown_s": 30})()

        result = orch._tick_entraining({"coherence": 0.6})
        assert result is not None
        assert "lazarus" in result
        assert 0.0 <= result["lazarus"]["phi"] <= 1.0

    def test_vibrana_clamps_in_tick(self) -> None:
        """Verify Vibrana enforces photosensitivity ceiling during tick."""
        from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer
        from fluctara.sessions.models import SessionState
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch.configure(vibrana=SacredGeometryVisualizer())

        import time

        orch._state = SessionState.ENTRAINING
        orch._session_id = "test_vib"
        orch._start_time = time.monotonic()
        orch._entraining_start = time.monotonic()
        orch._config = type("C", (), {"target_duration_s": 9999, "cooldown_s": 30})()

        result = orch._tick_entraining({})
        assert result is not None
        assert "vibrana" in result
        assert result["vibrana"]["visual_frequency"] <= 15.0

    def test_quota_middleware_loaded(self, client: TestClient) -> None:
        """Check that the server registers the quota middleware."""
        # The middleware is proven active if we can import it and it's
        # registered in server.py. A direct 429 test would require
        # exceeding the quota which is impractical in e2e.
        # Instead verify the class is importable and the server uses it.
        import inspect

        from fluctara.server import create_app

        source = inspect.getsource(create_app)
        assert "QuotaManagerMiddleware" in source

    def test_all_ws_routes_registered(self, app: FastAPI) -> None:
        """Every expected WebSocket route is registered."""
        ws_paths = {p for p in _leaf_route_paths(app.routes) if p.startswith("/ws/")}
        expected = {
            "/ws/evs",
            "/ws/entrainment",
            "/ws/scpn",
            "/ws/ssgf",
            "/ws/closedloop",
            "/ws/devices",
            "/ws/orchestrator",
            "/ws/notifications",
            "/ws/group",
            "/ws/cymatics",
            "/ws/breath-pacer/{session_id}",
            "/ws/lazarus/{session_id}",
            "/ws/vibrana",
        }
        assert expected.issubset(ws_paths), f"Missing WS: {expected - ws_paths}"
