# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS observation provenance tests
"""Exercise ARSIS observation semantics through mounted, authenticated APIs."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import clinical, intelligence
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.closedloop.compat import (
    BiometricSample,
    EntrainmentParameters,
    get_closedloop_compat_orchestrator,
)
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.intelligence import arsis
from fluctara.intelligence.arsis_closedloop_compat import (
    ARSISClosedLoopBridge,
    IntegrationConfig,
    IntegrationMode,
    IntegrationState,
)
from fluctara.intelligence.arsis_context import time_bucket
from fluctara.intelligence.arsis_observations import ScoreSource
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def observation_server() -> Iterator[TestClient]:
    """Run the real application lifecycle once for this API behavior matrix."""
    with TestClient(create_app()) as client:
        yield client


@pytest.fixture()
def observation_client(
    observation_server: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Exercise the running server over per-case isolated durable SQL and ARSIS databases."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    init_db(sqlite_url_for_path(tmp_path / "fluctara.db"))
    arsis._service = None
    intelligence._tracker = None
    clinical._tracker = None
    observation_server.headers["Authorization"] = (
        f"Bearer {create_token('observer', get_auth_secret())}"
    )
    yield observation_server
    if arsis._service is not None:
        arsis._service.close()
    if intelligence._tracker is not None:
        intelligence._tracker.close()
    if clinical._tracker is not None:
        clinical._tracker.close()
    arsis._service = None
    intelligence._tracker = None
    clinical._tracker = None


@pytest.mark.parametrize("prefix", ["/api/v1/arsis", "/api/v2/arsis", "/api/v2/predictor"])
def test_session_metadata_creates_no_clinical_measurement(
    observation_client: TestClient, tmp_path: Path, prefix: str
) -> None:
    """Recording only protocol metadata cannot create an EVS or HRV outcome."""
    response = observation_client.post(
        f"{prefix}/session/record",
        json={
            "goal": "focus",
            "protocol": "beta_focus",
            "duration_minutes": 20,
            "frequency_hz": 18.0,
            "completed": True,
        },
    )
    assert response.status_code == 200
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    try:
        assert tracker.list_recent(user_id="observer") == []
    finally:
        tracker.close()
    assert response.json()["observation_source"] == "session_metadata"


@pytest.mark.parametrize("prefix", ["/api/v1/arsis", "/api/v2/arsis", "/api/v2/predictor"])
def test_unknown_input_is_not_a_prediction(observation_client: TestClient, prefix: str) -> None:
    """Missing biometric evidence yields unknown readiness and effectiveness."""
    suffix = "recommend" if prefix.endswith("predictor") else "recommendations"
    response = observation_client.post(f"{prefix}/{suffix}", json={})
    assert response.status_code == 200
    result = response.json()
    assert result["user_state"] == "unknown"
    assert result["readiness_score"] is None
    for recommendation in result["recommendations"]:
        assert recommendation["expected_effectiveness"] is None
        assert recommendation["confidence_kind"] == "editorial_rank"


def test_zero_recovery_is_retained(
    observation_client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A supplied zero recovery value must not become an invented midpoint.

    A supplied value is biometric context, so the observer first gives ``PUR-BIOMETRIC``.
    """
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    try:
        granted = observation_client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        )
        assert granted.status_code == 200, granted.text
        response = observation_client.post(
            "/api/v1/arsis/recommendations", json={"biometrics": {"recovery_score": 0.0}}
        )
        assert response.status_code == 200
        assert response.json()["user_state"] == "fatigued"
    finally:
        reset_rights_store()


@pytest.mark.parametrize("prefix", ["/api/v1/arsis", "/api/v2/arsis", "/api/v2/predictor"])
def test_ratings_and_session_rewards_remain_separate_after_restart(
    observation_client: TestClient, prefix: str
) -> None:
    """The public aliases retain zero ratings and keep session rewards separate."""
    suffix = "effectiveness/record" if prefix.endswith("predictor") else "effectiveness"
    service = arsis.get_arsis_service()
    service.record_effectiveness(
        "observer", "focus", 0.9, source=ScoreSource.SESSION_EVS, source_ref="supplied-session"
    )
    response = observation_client.post(
        f"{prefix}/{suffix}",
        json={"goal_or_protocol": "focus", "score": 0.0, "source": "session_evs"},
    )
    assert response.status_code == 200
    assert response.json()["observation_source"] == "user_rating"
    assert response.json()["average_score"] == 0.0
    assert response.json()["samples"] == 1
    service.close()
    arsis._service = None
    result = observation_client.get(f"{prefix}/user/ignored/stats").json()
    assert result["average_effectiveness"] == 0.0
    assert result["score_summaries"] == {
        "user_rating": {"samples": 1, "mean": 0.0},
        "session_evs": {"samples": 1, "mean": 0.9},
        "legacy_unknown": {"samples": 0, "mean": None},
    }


@pytest.mark.parametrize("snapshot_variant", ["original", "extra_fields"])
def test_legacy_values_are_retained_and_never_ranked(
    observation_client: TestClient, tmp_path: Path, snapshot_variant: str
) -> None:
    """An upgrade excludes old fabricated clinical rows and preserves their raw data."""
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    old = tracker.record(
        protocol_id="beta_focus",
        duration_s=1200,
        evs_grade="B",
        evs_avg=75,
        evs_peak=83,
        hrv_metrics={"rmssd": 43},
        user_id="observer",
    )
    supplied = tracker.record(
        protocol_id="separate_supplied_record", duration_s=60, evs_avg=12, user_id="observer"
    )
    tracker.close()
    legacy_snapshot = asdict(old)
    if snapshot_variant == "extra_fields":
        legacy_snapshot["user_id"] = "observer"
        legacy_snapshot["original_note"] = {"value": "owner-supplied legacy note"}
    raw = {
        "user_id": "observer",
        "session_history": [
            {
                "session_id": old.session_id,
                "protocol": "beta_focus",
                "goal": "focus",
                "duration_minutes": 20,
                "frequency_hz": 18,
                "completed": True,
                "timestamp": old.timestamp,
                "effectiveness_score": 0.7,
            }
        ],
        "outcomes": [legacy_snapshot],
        "effectiveness_scores": {"beta_focus": [1.0]},
        "created_at": old.timestamp,
        "last_session": old.timestamp,
        "total_sessions": 1,
        "retained_note": {"value": "original owner note"},
    }
    # Seed a real pre-upgrade profile in the actual durable store schema.
    arsis.get_arsis_service().close()
    arsis._service = None
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
        conn.execute(
            "INSERT INTO arsis_profiles VALUES (?, ?, ?)",
            ("observer", json.dumps(raw), old.timestamp),
        )
    with closing(sqlite3.connect(tmp_path / "outcomes.db")) as conn, conn:
        before = conn.execute("SELECT * FROM outcomes ORDER BY session_id").fetchall()
    response = observation_client.post(
        "/api/v1/arsis/recommendations", json={"requested_goal": "focus", "num_recommendations": 10}
    )
    assert response.status_code == 200
    assert all(
        "rating" not in reason.lower()
        for item in response.json()["recommendations"]
        for reason in item["reasoning"]
    )
    stats = observation_client.get("/api/v1/arsis/user/observer/stats").json()
    assert stats["average_effectiveness"] is None
    assert stats["legacy_unverified_outcomes"] == 1
    assert stats["score_summaries"]["legacy_unknown"] == {"samples": 1, "mean": 1.0}
    intelligence._tracker = None
    assert (
        observation_client.get(f"/api/v1/intelligence/insights/{old.session_id}").status_code == 404
    )
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    try:
        assert tracker.get(old.session_id) is None
        assert tracker.get(supplied.session_id) is not None
        assert [o.session_id for o in tracker.list_recent()] == [supplied.session_id]
        assert tracker.compliance_summary(user_id="observer")["avg_evs"] == 12.0
        assert tracker.compliance_summary()["total_sessions"] == 1
    finally:
        tracker.close()
    # Mutating preferences must retain all original legacy fields and notes.
    response = observation_client.post(
        "/api/v1/arsis/preferences", json={"preferred_goals": ["sleep"]}
    )
    assert response.status_code == 200
    response = observation_client.post(
        "/api/v1/arsis/effectiveness", json={"goal_or_protocol": "beta_focus", "score": 0.8}
    )
    assert response.status_code == 200
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
        restored = json.loads(conn.execute("SELECT profile_json FROM arsis_profiles").fetchone()[0])
    for key in ("session_history", "outcomes", "effectiveness_scores", "retained_note"):
        assert restored[key] == raw[key]
    with closing(sqlite3.connect(tmp_path / "outcomes.db")) as conn, conn:
        assert conn.execute("SELECT * FROM outcomes ORDER BY session_id").fetchall() == before
        assert conn.execute("SELECT COUNT(*) FROM arsis_synthetic_outcomes").fetchone()[0] == 1
    clinical._tracker = OutcomeTracker(tmp_path / "outcomes.db")
    assert observation_client.get(f"/api/v1/clinical/fhir/{old.session_id}").status_code == 404
    assert observation_client.get("/api/v1/clinical/compliance").json()["avg_evs"] == 12.0
    visible = observation_client.get("/api/v1/clinical/outcomes").json()["outcomes"]
    assert [item["session_id"] for item in visible] == [supplied.session_id]


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -0.1, 1.1])
def test_invalid_public_service_score_is_not_persisted(
    observation_client: TestClient, score: float
) -> None:
    """The Python recording entry point rejects invalid observations before mutation."""
    service = arsis.get_arsis_service()
    with pytest.raises(ValueError, match="finite and between"):
        service.record_effectiveness("observer", "focus", score)
    assert service.get_user_stats("observer")["score_summaries"]["user_rating"]["samples"] == 0


def test_unlinked_session_reward_is_refused(observation_client: TestClient) -> None:
    """A supplied session reward cannot masquerade as a linked session observation."""
    with pytest.raises(ValueError, match="session reference"):
        arsis.get_arsis_service().record_effectiveness(
            "observer", "focus", 0.8, source=ScoreSource.SESSION_EVS
        )


def test_ratings_change_only_editorial_rank(observation_client: TestClient) -> None:
    """A known user rating changes preference rank without predicting health benefit."""
    service = arsis.get_arsis_service()
    service.record_session("observer", "focus", "beta_focus", 10, 18, completed=False)
    service.record_session("observer", "sleep", "delta_sleep_prep", 20, 2)
    response = observation_client.post(
        "/api/v1/arsis/effectiveness", json={"goal_or_protocol": "beta_focus", "score": 0.8}
    )
    assert response.status_code == 200
    recommendation = observation_client.post(
        "/api/v1/arsis/recommendations", json={"requested_goal": "focus"}
    ).json()["recommendations"][0]
    assert recommendation["protocol_name"] == "beta_focus"
    assert "User rating mean 80%" in recommendation["reasoning"]
    assert recommendation["expected_effectiveness"] is None
    assert service.get_user_stats("observer")["completion_rate"] == 0.5


def test_metadata_with_unrecognised_goal_uses_editorial_fallback(
    observation_client: TestClient,
) -> None:
    """The established unknown-goal fallback stays metadata-only."""
    result = arsis.get_arsis_service().record_session("observer", "unrecognised", "custom", 1, 1)
    assert result["goal"] == "focus"
    assert result["observation_source"] == "session_metadata"


@pytest.mark.parametrize("has_table", [False, True])
def test_missing_legacy_profile_table_changes_no_outcomes(tmp_path: Path, has_table: bool) -> None:
    """An unrelated or empty sibling database never establishes a legacy ARSIS link."""
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as profiles, profiles:
        if has_table:
            profiles.execute("CREATE TABLE unrelated(value TEXT)")
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    try:
        outcome = tracker.record("supplied", 10.0, evs_avg=27.0, user_id="owner")
    finally:
        tracker.close()
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    try:
        assert tracker.get(outcome.session_id, user_id="owner") == outcome
        assert tracker.list_recent(user_id="owner") == [outcome]
    finally:
        tracker.close()
    with closing(sqlite3.connect(tmp_path / "outcomes.db")) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM arsis_synthetic_outcomes").fetchone()[0] == 0


def test_all_legacy_metadata_links_are_annotated_without_truncation(tmp_path: Path) -> None:
    """The old metadata history identifies synthetic rows beyond its 50-outcome cap."""
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    outcomes = [tracker.record("old", 60.0, user_id="owner") for _ in range(51)]
    mismatch = tracker.record("different", 60.0, user_id="other-owner")
    tracker.close()
    history = [
        {"session_id": outcome.session_id, "protocol": "old", "duration_minutes": 1}
        for outcome in outcomes
    ]
    history.append({"session_id": mismatch.session_id, "protocol": "old", "duration_minutes": 1})
    history.append({"session_id": "new-metadata", "observation_source": "session_metadata"})
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as profiles, profiles:
        profiles.execute("CREATE TABLE arsis_profiles(user_id TEXT, profile_json TEXT)")
        profiles.execute(
            "INSERT INTO arsis_profiles VALUES (?, ?)",
            ("owner", json.dumps({"session_history": history, "outcomes": []})),
        )
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    try:
        assert tracker.list_recent(user_id="owner") == []
        assert tracker.get(mismatch.session_id) is not None
        assert tracker.compliance_summary(user_id="owner")["total_sessions"] == 0
    finally:
        tracker.close()
    with closing(sqlite3.connect(tmp_path / "outcomes.db")) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0] == 52
        assert conn.execute("SELECT COUNT(*) FROM arsis_synthetic_outcomes").fetchone()[0] == 51


def test_new_metadata_source_never_annotations_a_supplied_outcome(tmp_path: Path) -> None:
    """A new metadata link is not evidence that an independently supplied row is synthetic."""
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    outcome = tracker.record("supplied", 60.0, evs_avg=42.0, user_id="owner")
    tracker.close()
    history = [{"session_id": outcome.session_id, "observation_source": "session_metadata"}]
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as profiles, profiles:
        profiles.execute("CREATE TABLE arsis_profiles(user_id TEXT, profile_json TEXT)")
        profiles.execute(
            "INSERT INTO arsis_profiles VALUES (?, ?)",
            ("owner", json.dumps({"session_history": history})),
        )
    tracker = OutcomeTracker(tmp_path / "outcomes.db")
    try:
        assert tracker.get(outcome.session_id, user_id="owner") == outcome
        assert tracker.list_recent(user_id="owner") == [outcome]
    finally:
        tracker.close()
    with closing(sqlite3.connect(tmp_path / "outcomes.db")) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM arsis_synthetic_outcomes").fetchone()[0] == 0


def test_native_database_refusal_does_not_publish_unpersisted_state(
    observation_client: TestClient, tmp_path: Path
) -> None:
    """A real SQLite refusal leaves public cached statistics and SQL history unchanged."""
    service = arsis.get_arsis_service()
    service.update_preferences("observer", preferred_goals=["focus"])
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
        conn.execute(
            "CREATE TRIGGER refuse_profile_update BEFORE UPDATE ON arsis_profiles "
            "BEGIN SELECT RAISE(ABORT, 'owned test write refusal'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="owned test write refusal"):
        service.record_session("observer", "focus", "beta_focus", 20, 18)
    with pytest.raises(sqlite3.IntegrityError, match="owned test write refusal"):
        service.record_effectiveness("observer", "focus", 0.8)
    assert service.get_user_stats("observer")["total_sessions"] == 0
    assert service.get_user_stats("observer")["average_effectiveness"] is None
    service.close()
    arsis._service = None
    assert service is not arsis.get_arsis_service()
    assert arsis.get_arsis_service().get_user_stats("observer")["total_sessions"] == 0


@pytest.mark.parametrize(
    ("minutes", "hz"), [(0, 10.0), (1, float("nan")), (1, float("inf")), (1, 0.0)]
)
def test_invalid_declared_metadata_cannot_be_persisted(
    observation_client: TestClient, minutes: int, hz: float
) -> None:
    """The public Python writer rejects nonfinite or nonpositive metadata too."""
    with pytest.raises(ValueError, match="finite and positive"):
        arsis.get_arsis_service().record_session("observer", "focus", "beta_focus", minutes, hz)


def test_actual_clock_preferences_and_unmatched_rating(observation_client: TestClient) -> None:
    """Stored clock preferences affect rank; unrelated ratings do not attach to a session."""
    service = arsis.get_arsis_service()
    buckets = ["early_morning", "morning", "afternoon", "evening", "night", "late_night"]
    service.update_preferences(
        "observer", circadian_preferences={f"{b}_goal": "focus" for b in buckets}
    )
    service.record_session("observer", "sleep", "delta_sleep_prep", 20, 2)
    service.record_effectiveness("observer", "custom_rating", 0.5)
    result = observation_client.post("/api/v1/arsis/recommendations", json={}).json()
    assert result["target_goal"] == "focus"
    assert any(
        "Aligned with circadian preference" in item["reasoning"]
        for item in result["recommendations"]
    )
    assert time_bucket(datetime.now(UTC)) in buckets


@pytest.mark.parametrize("mode", [IntegrationMode.FULL_AUTO, IntegrationMode.SEMI_AUTO])
def test_bridge_missing_context_and_rank_thresholds_do_not_apply(
    observation_client: TestClient, mode: IntegrationMode
) -> None:
    """Actual absent loop data and high editorial thresholds produce no adaptation."""
    bridge = ARSISClosedLoopBridge(
        IntegrationConfig(mode=mode, require_biometric_trigger=False, min_confidence_threshold=1.0),
        owner="observer",
    )
    assert bridge.check_and_adapt() is None
    try:
        bridge.start()
        assert bridge.check_and_adapt() is None
        assert bridge.get_status()["adaptations_this_hour"] == 0
        bridge.start()
        bridge.set_mode("manual")
        assert bridge.check_and_adapt() is None
    finally:
        bridge.stop()


def test_public_bridge_control_state_limits_and_cooldown(observation_client: TestClient) -> None:
    """Public control-state timestamps enforce hourly limits and actual recent cooldown."""
    bridge = ARSISClosedLoopBridge(owner="observer")
    get_closedloop_compat_orchestrator("observer").stop()
    bridge.initialize()
    bridge.state = IntegrationState(
        enabled=True,
        mode=IntegrationMode.SEMI_AUTO,
        hour_start=datetime.now(UTC),
        adaptations_this_hour=bridge.config.max_adaptations_per_hour,
    )
    assert bridge.check_and_adapt() is None
    bridge.state.hour_start = datetime.now(UTC) - timedelta(hours=2)
    assert bridge.check_and_adapt() is None
    assert bridge.state.adaptations_this_hour == 0
    bridge.state.hour_start = None
    assert bridge.check_and_adapt() is None
    assert bridge.state.hour_start is not None
    result = bridge.manual_apply({"goal": "focus", "frequency_hz": 18.0, "confidence": 0.9})
    assert result.success
    assert bridge.check_and_adapt() is None
    assert bridge.record_effectiveness(0.6)["observation_source"] == "user_rating"
    assert arsis.get_arsis_service().get_user_stats("observer")["average_effectiveness"] == 0.6
    bridge.stop()


@pytest.mark.parametrize(
    ("samples", "trigger"),
    [
        ({"coherence": 0.1}, "low_coherence"),
        ({"hrv_rmssd": 19.0, "coherence": 0.8}, "low_hrv"),
        ({"hrv_rmssd": 3.0}, "high_stress"),
    ],
)
def test_bridge_uses_available_components_for_manual_trigger(
    observation_client: TestClient, samples: dict[str, float], trigger: str
) -> None:
    """Supplied components drive their own trigger without missing HRV/HR constants."""
    loop = get_closedloop_compat_orchestrator("observer")
    loop.stop()
    loop.start()
    loop.ingest_biometric(
        BiometricSample(
            timestamp=time.time(),
            hrv_rmssd=samples.get("hrv_rmssd"),
            coherence=samples.get("coherence"),
        )
    )
    bridge = ARSISClosedLoopBridge(owner="observer")
    result = bridge.manual_apply(
        {"goal": "gamma_stimulation", "frequency_hz": 40, "confidence": 0.8}
    )
    assert result.success
    assert result.trigger_reason.startswith(trigger)
    assert result.parameters_after["secondary_frequency"] == 40
    assert result.confidence_kind == "editorial_rank"
    # A second lower suggestion exercises the real bounded negative frequency update.
    result = bridge.manual_apply({"goal": "relaxation", "frequency_hz": 2, "confidence": 0.8})
    assert result.success
    bridge.stop()


def test_unassociated_bridge_rating_and_invalid_score(observation_client: TestClient) -> None:
    """Unassociated bridge ratings are subjective; an invalid score cannot pollute them."""
    bridge = ARSISClosedLoopBridge(owner="observer")
    with pytest.raises(ValueError, match="finite and between"):
        bridge.record_effectiveness(float("nan"))
    assert bridge.get_status()["average_effectiveness"] is None
    assert bridge.record_effectiveness(0.4)["average_effectiveness"] == 0.4
    bridge.stop()


def test_semi_auto_applies_real_qualifying_editorial_suggestion(
    observation_client: TestClient,
) -> None:
    """Real supplied coherence permits a configured semi-auto editorial adaptation."""
    loop = get_closedloop_compat_orchestrator("observer")
    loop.stop()
    loop.start()
    loop.ingest_biometric(BiometricSample(timestamp=time.time(), coherence=0.1))
    bridge = ARSISClosedLoopBridge(
        IntegrationConfig(min_confidence_threshold=0.0), owner="observer"
    )
    bridge.initialize()
    bridge.state.enabled = True
    try:
        result = bridge.check_and_adapt()
        assert result is not None
        assert result.success
        assert result.automatic
        assert result.trigger_reason.startswith("low_coherence")
        assert result.confidence_kind == "editorial_rank"
    finally:
        bridge.stop()


def test_identical_manual_parameters_do_not_record_an_adaptation(
    observation_client: TestClient,
) -> None:
    """An unknown custom goal retains amplitude and a repeated apply reports no change."""
    loop = get_closedloop_compat_orchestrator("observer")
    loop.stop()
    assert loop.start(EntrainmentParameters())
    bridge = ARSISClosedLoopBridge(owner="observer")
    suggestion = {"goal": "custom", "frequency_hz": 11.0, "confidence": 0.5}
    try:
        first = bridge.manual_apply(suggestion)
        assert first.success
        assert first.parameters_before["primary_frequency"] == 10.0
        assert first.parameters_after["primary_frequency"] == 11.0
        assert first.parameters_after["amplitude"] == first.parameters_before["amplitude"]
        second = bridge.manual_apply(suggestion)
        assert not second.success
        assert second.applied_updates == {}
        assert second.error_message == "No parameters required updating"
        assert bridge.get_status()["adaptations_this_hour"] == 1
    finally:
        bridge.stop()
        loop.stop()


def test_http_bridge_rating_refusal_leaves_memory_and_sql_unchanged(
    observation_client: TestClient, tmp_path: Path
) -> None:
    """An actual SQL refusal cannot publish an unpersisted associated bridge rating."""
    service = arsis.get_arsis_service()
    service.update_preferences("observer", preferred_goals=["focus"])
    response = observation_client.post(
        "/api/v2/arsis-closedloop/apply",
        json={
            "goal": "focus",
            "protocol_name": "beta_focus",
            "frequency_hz": 21,
            "confidence": 0.8,
        },
    )
    assert response.status_code == 200
    assert response.json()["success"]
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
        conn.execute(
            "CREATE TRIGGER refuse_bridge_rating BEFORE UPDATE ON arsis_profiles "
            "BEGIN SELECT RAISE(ABORT, 'owned bridge write refusal'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="owned bridge write refusal"):
        observation_client.post("/api/v2/arsis-closedloop/effectiveness", json={"score": 0.8})
    assert (
        observation_client.get("/api/v2/arsis-closedloop/status").json()["average_effectiveness"]
        is None
    )
    assert service.get_user_stats("observer")["score_summaries"]["user_rating"]["samples"] == 0
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
        stored = json.loads(conn.execute("SELECT profile_json FROM arsis_profiles").fetchone()[0])
    assert stored["score_observations"] == []


def test_monitor_reports_corrupt_observation_and_recovers_without_fabrication(
    observation_client: TestClient, tmp_path: Path
) -> None:
    """Real invalid stored provenance becomes unavailable, then an actual SQL repair recovers."""
    service = arsis.get_arsis_service()
    service.close()
    arsis._service = None
    invalid = {
        "user_id": "observer",
        "score_observations": [
            {
                "key": "focus",
                "score": 0.8,
                "source": "unclassified",
                "recorded_at": datetime.now(UTC).isoformat(),
            }
        ],
    }
    with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
        conn.execute(
            "INSERT INTO arsis_profiles VALUES (?, ?, ?)",
            ("observer", json.dumps(invalid), datetime.now(UTC).isoformat()),
        )
    bridge = ARSISClosedLoopBridge(
        IntegrationConfig(require_biometric_trigger=False, min_confidence_threshold=1.0),
        owner="observer",
    )
    try:
        bridge.start()
        deadline = time.monotonic() + 120
        while bridge.get_status()["monitor_error"] is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert bridge.get_status()["monitor_error"] == "Recommendations unavailable"
        time.sleep(0.25)
        assert bridge.get_status()["adaptations_this_hour"] == 0
        with closing(sqlite3.connect(tmp_path / "arsis_profiles.db")) as conn, conn:
            conn.execute(
                "UPDATE arsis_profiles SET profile_json = ?", (json.dumps({"user_id": "observer"}),)
            )
        deadline = time.monotonic() + 120
        while bridge.get_status()["monitor_error"] is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert bridge.get_status()["monitor_error"] is None
        assert bridge.get_status()["adaptations_this_hour"] == 0
    finally:
        bridge.stop()
