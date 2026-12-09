# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Onboarding Route Contract Tests
"""End-to-end contract for the onboarding surface at ``/api/v1/onboarding``.

Real e2e against ``create_app()`` on a temporary SQLite database — no mocks; the
``/process`` route runs the real onboarding workflow, anchors the auth-store user
in the ORM database (``ensure_orm_user``) so the profile foreign key resolves, and
persists the result to the ``Profile`` row + audit log. Covers the goal-filtering
(valid goals kept, unknown ones dropped), the completed vs terms-not-accepted
outcomes, a contraindication-driven safety warning, real persistence to the
Profile row, and the three exempt reference-data reads (goals / contraindications /
experience levels) which are reachable without authentication. The workflow logic
is pinned at unit level in ``tests/unit/test_orm_onboarding.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Profile
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/onboarding"


@pytest.fixture
def onboarding_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    provider.reset_user_store()
    engine_mod.init_db(sqlite_url_for_path(app_db))
    try:
        yield create_app()
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()


def _client(app: Any, subject: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return client


class TestProcess:
    def test_completed_onboarding_drops_unknown_goals_and_persists(
        self, onboarding_app: Any
    ) -> None:
        body = (
            _client(onboarding_app, "alice")
            .post(
                f"{_BASE}/process",
                json={"goals": ["focus", "not_a_goal"], "accepts_terms": True},
            )
            .json()
        )
        assert body["completed"] is True
        # Unknown goals are filtered; the primary goal (focus) selects its preset.
        assert body["profile"]["goals"] == ["focus"]
        assert body["recommended_preset"] == "focus_attention"
        assert body["warnings"] == []
        # The workflow really persisted to the subject's Profile row.
        db = engine_mod.get_session()
        try:
            row = db.query(Profile).filter(Profile.user_id == "alice").first()
            assert row is not None
            assert row.onboarding_completed is True
            assert row.goals_json == '["focus"]'
            assert row.experience_level == "beginner"
        finally:
            db.close()

    def test_terms_not_accepted_is_incomplete_and_not_persisted(self, onboarding_app: Any) -> None:
        body = (
            _client(onboarding_app, "bob")
            .post(
                f"{_BASE}/process",
                json={"goals": ["sleep"], "accepts_terms": False},
            )
            .json()
        )
        assert body["completed"] is False
        assert body["recommended_preset"] == ""
        assert body["warnings"] == ["Must accept terms"]
        # An incomplete run leaves no Profile behind.
        db = engine_mod.get_session()
        try:
            assert db.query(Profile).filter(Profile.user_id == "bob").first() is None
        finally:
            db.close()

    def test_epilepsy_contraindication_replaces_a_gamma_preset(self, onboarding_app: Any) -> None:
        body = (
            _client(onboarding_app, "carol")
            .post(
                f"{_BASE}/process",
                json={
                    "goals": ["performance"],  # maps to gamma_40hz
                    "contraindications": ["epilepsy"],
                    "accepts_terms": True,
                },
            )
            .json()
        )
        assert body["completed"] is True
        # The gamma protocol is swapped out for a safe preset on epilepsy risk.
        assert body["recommended_preset"] == "deep_relaxation"
        assert "Avoid photic/visual stimulation protocols" in body["warnings"]
        assert "Gamma protocol replaced due to epilepsy risk" in body["warnings"]

    def test_declared_pregnancy_is_cautioned(self, onboarding_app: Any) -> None:
        """A declared pregnancy gets the caution; pacemaker persists and invalid inputs are 422."""
        body = (
            _client(onboarding_app, "dana")
            .post(
                f"{_BASE}/process",
                json={"goals": ["sleep"], "contraindications": ["pregnant"], "accepts_terms": True},
            )
            .json()
        )
        assert body["completed"] is True
        assert body["warnings"] == [
            "Limited safety data in pregnancy; consult provider before using entrainment"
        ]

        # Pacemaker is an absolute contraindication: withhold preset and persist has_pacemaker.
        pm_resp = _client(onboarding_app, "erin").post(
            f"{_BASE}/process",
            json={
                "goals": ["focus"],
                "contraindications": ["pacemaker"],
                "accepts_terms": True,
            },
        )
        assert pm_resp.status_code == 200
        pm_body = pm_resp.json()
        assert pm_body["completed"] is True
        assert pm_body["recommended_preset"] == ""
        assert any("pacemaker" in w.lower() for w in pm_body["warnings"])
        db = engine_mod.get_session()
        try:
            row = db.query(Profile).filter(Profile.user_id == "erin").first()
            assert row is not None
            assert row.has_pacemaker is True
        finally:
            db.close()

        # Unknown experience level or out-of-range age is refused with 422 (never HTTP 500).
        bad_exp = _client(onboarding_app, "dana").post(
            f"{_BASE}/process",
            json={"experience": "wizard", "accepts_terms": True},
        )
        assert bad_exp.status_code == 422
        bad_age = _client(onboarding_app, "dana").post(
            f"{_BASE}/process",
            json={"age": -5, "accepts_terms": True},
        )
        assert bad_age.status_code == 422


class TestReferenceData:
    def test_goals_are_public_reference_data(self, onboarding_app: Any) -> None:
        # /goals is an exempt prefix — reachable without authentication.
        body = TestClient(onboarding_app).get(f"{_BASE}/goals").json()
        assert body["goals"]["focus"] == "focus_attention"
        assert body["goals"]["performance"] == "gamma_40hz"
        assert set(body["goals"]) == {
            "sleep",
            "focus",
            "relaxation",
            "meditation",
            "performance",
            "exploration",
        }

    def test_contraindications_are_public_reference_data(self, onboarding_app: Any) -> None:
        body = TestClient(onboarding_app).get(f"{_BASE}/contraindications").json()
        assert body["contraindications"] == [
            "epilepsy",
            "heart_condition",
            "pacemaker",
            "pregnant",
            "psychiatric_medication",
        ]

    def test_experience_levels_are_public_reference_data(self, onboarding_app: Any) -> None:
        body = TestClient(onboarding_app).get(f"{_BASE}/experience-levels").json()
        assert body["levels"] == ["beginner", "intermediate", "advanced"]


class TestAuth:
    def test_process_requires_authentication(self, onboarding_app: Any) -> None:
        # /process is not exempt — the anonymous caller is refused.
        resp = TestClient(onboarding_app).post(
            f"{_BASE}/process",
            json={"goals": ["focus"], "accepts_terms": True},
        )
        assert resp.status_code == 401
