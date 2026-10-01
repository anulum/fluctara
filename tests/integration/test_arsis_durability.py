# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS durability tests
"""ARSIS per-user profiles persist to disk and survive a restart.

ARSIS backs both the /api/v1/arsis and /api/v2/predictor routes. Its per-user
profile (session history, preferences, effectiveness, recorded outcomes) used to
live only in process memory and reset on restart. These tests drive the service
through its public API, simulate a restart by recreating the singleton against the
same on-disk store, and assert the profile is rehydrated intact.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path

import pytest

import fluctara.intelligence.arsis as arsis
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.intelligence.arsis import ARSISUserProfile, get_arsis_service


def test_profile_exports_explicitly_supplied_outcomes() -> None:
    """The public profile constructor still exports explicitly supplied typed outcomes."""
    tracker = OutcomeTracker()
    try:
        outcome = tracker.record("supplied", 60, user_id="owner")
        profile = ARSISUserProfile(user_id="owner", outcomes=[outcome])
        exported = profile.to_dict()
        assert exported["outcomes"] == [asdict(outcome)]
        assert ARSISUserProfile.from_dict(exported).to_dict()["outcomes"] == exported["outcomes"]
    finally:
        tracker.close()


@pytest.fixture()
def persistent_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    arsis._service = None
    try:
        yield
    finally:
        arsis._service = None


def _restart() -> None:
    """Drop the singleton; the next get_arsis_service reads the same store."""
    arsis._service = None


def test_profile_survives_restart(persistent_db: None) -> None:
    svc = get_arsis_service()
    svc.record_session(
        user_id="alice",
        goal="focus",
        protocol="alpha_10hz",
        duration_minutes=20,
        frequency_hz=10.0,
    )
    svc.record_session(
        user_id="alice",
        goal="focus",
        protocol="alpha_10hz",
        duration_minutes=15,
        frequency_hz=10.0,
    )
    svc.record_effectiveness(user_id="alice", goal_or_protocol="focus", score=0.82)
    svc.update_preferences(user_id="alice", preferred_goals=["focus", "relaxation"])

    _restart()

    profile = get_arsis_service()._get_profile("alice")
    assert profile.total_sessions == 2
    assert profile.preferred_goals == ["focus", "relaxation"]
    assert profile.effectiveness_scores == {}
    assert [o.score for o in profile.score_observations] == [0.82]
    assert profile.outcomes == []
    assert len(profile.session_history) == 2


def test_unknown_user_starts_fresh(persistent_db: None) -> None:
    get_arsis_service().record_session(
        user_id="alice",
        goal="focus",
        protocol="alpha_10hz",
        duration_minutes=10,
        frequency_hz=10.0,
    )
    _restart()
    fresh = get_arsis_service()._get_profile("stranger")
    assert fresh.total_sessions == 0
    assert fresh.outcomes == []


def test_stats_reflect_persisted_sessions(persistent_db: None) -> None:
    svc = get_arsis_service()
    for _ in range(3):
        svc.record_session(
            user_id="bob",
            goal="sleep",
            protocol="delta_2hz",
            duration_minutes=30,
            frequency_hz=2.0,
        )
    _restart()
    stats = get_arsis_service().get_user_stats("bob")
    assert stats["total_sessions"] == 3


def test_profile_dict_roundtrip_preserves_outcomes() -> None:
    svc = get_arsis_service()
    svc._profiles.clear()
    svc.record_session(
        user_id="carol",
        goal="focus",
        protocol="alpha_10hz",
        duration_minutes=12,
        frequency_hz=10.0,
    )
    original = svc._get_profile("carol")
    restored = ARSISUserProfile.from_dict(original.to_dict())
    assert restored.total_sessions == original.total_sessions
    assert restored.user_id == "carol"
    assert len(restored.outcomes) == len(original.outcomes)
    assert restored.session_history == original.session_history
    assert restored.score_observations == original.score_observations
    assert restored.created_at == original.created_at
