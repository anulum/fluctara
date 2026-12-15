# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Session Routes
"""End-to-end contract tests for ``/api/v1/sessions`` and session recordings.

All tests exercise the real session store, SQLite ORM persistence, rights store,
and completion feed with real consent records and database isolation.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import fluctara.api.v1.intelligence as intel
import fluctara.api.v1.sessions as sessions_mod
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.engine import get_engine, init_db, sqlite_url_for_path
from fluctara.db.sessions import SessionStore
from fluctara.intelligence.arsis import reset_arsis_service
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/sessions"
_APP = create_app()
_ENV_KEYS = ("FLUCTARA_DB_PATH", "FLUCTARA_RIGHTS_DB_PATH")
_GRADES = ("A", "B", "C", "D", "F")


def _reset_stores() -> None:
    """Close any open session or outcome stores and clear cached singletons."""
    store = sessions_mod._store
    if store is not None:
        store.close()
    sessions_mod._store = None
    tracker = intel._tracker
    if tracker is not None:
        tracker.close()
    intel._tracker = None
    intel._recommender = None
    intel._optimizer = None
    intel._monitor = None
    intel._hydrated.clear()
    intel._session_rewards.clear()
    reset_arsis_service()


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path) -> Iterator[None]:
    """Isolate SQLite databases, rights store, and session singletons per test."""
    present = tuple(_ENV_KEYS & os.environ.keys())
    saved_env = dict(zip(present, map(os.environ.__getitem__, present), strict=True))
    os.environ["FLUCTARA_DB_PATH"] = str(tmp_path / "fluctara.db")
    os.environ["FLUCTARA_RIGHTS_DB_PATH"] = str(tmp_path / "rights.db")
    init_db(sqlite_url_for_path(tmp_path / "fluctara.db"))
    reset_rights_store()
    _reset_stores()
    try:
        yield
    finally:
        _reset_stores()
        reset_rights_store()
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update(saved_env)


def _as(user_id: str = "sess-owner") -> TestClient:
    """Return an authenticated test client for ``user_id``."""
    client = TestClient(_APP)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    """Record an explicit ``PUR-BIOMETRIC`` grant in the real rights store."""
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _request_raw(client: TestClient, method: str, path: str, payload: dict[str, object]) -> int:
    """Send ``payload`` with ``allow_nan=True`` so non-finite JSON tokens reach the API."""
    response = client.request(
        method,
        path,
        content=json.dumps(payload, allow_nan=True).encode(),
        headers={"Content-Type": "application/json"},
    )
    return response.status_code


class TestSessionCrudAndStore:
    """Session CRUD lifecycle, lazy sibling store, and explicit store replacement."""

    def test_lazy_store_crud_and_owner_isolation(self) -> None:
        """Cold get_store creates sibling DB, serves owner CRUD, and isolates foreign callers."""
        alice = _as("crud-alice")
        bob = _as("crud-bob")

        created = alice.post(
            _BASE,
            json={"protocol_id": "instant_calm", "state": {"phase": "baseline", "step": 0}},
        )
        assert created.status_code == 200
        body = created.json()
        sid = body["id"]
        assert body["protocol_id"] == "instant_calm"
        assert body["state"] == {"phase": "baseline", "step": 0}

        # Second session plus a foreign user's session verify list scoping and caching.
        second = alice.post(_BASE, json={}).json()
        bob.post(_BASE, json={"protocol_id": "bob_proto"})
        listed = alice.get(f"{_BASE}?limit=10")
        assert listed.status_code == 200
        assert {item["id"] for item in listed.json()} == {sid, second["id"]}

        assert alice.get(f"{_BASE}/{sid}").status_code == 200
        assert alice.get(f"{_BASE}/missing-session").status_code == 404
        assert bob.get(f"{_BASE}/{sid}").status_code == 404
        assert bob.patch(f"{_BASE}/{sid}", json={"duration_s": 1.0}).status_code == 404
        assert bob.delete(f"{_BASE}/{sid}").status_code == 404
        assert alice.delete(f"{_BASE}/missing-session").status_code == 404

        # Unscored duration/state updates need no biometric consent.
        updated = alice.patch(
            f"{_BASE}/{sid}",
            json={"duration_s": 120.0, "state": {"phase": "ramp"}},
        )
        assert updated.status_code == 200
        assert updated.json()["duration_s"] == 120.0
        assert updated.json()["state"] == {"phase": "ramp"}

        deleted = alice.delete(f"{_BASE}/{sid}")
        assert deleted.status_code == 200
        assert deleted.json() == {"status": "deleted"}
        assert alice.get(f"{_BASE}/{sid}").status_code == 404

    def test_set_store_and_legacy_unattributed_session_rules(self) -> None:
        """Explicit set_store works; legacy unattributed rows are readable but refuse scores."""
        memory_store = SessionStore(":memory:")
        sessions_mod.set_store(memory_store)
        legacy = memory_store.create(protocol_id="legacy_proto", user_id=None)

        alice = _as("legacy-alice")
        assert alice.get(f"{_BASE}/{legacy.id}").status_code == 200
        _grant("legacy-alice")
        assert alice.patch(f"{_BASE}/{legacy.id}", json={"evs_peak": 75.0}).status_code == 404
        assert alice.patch(f"{_BASE}/missing", json={"duration_s": 1.0}).status_code == 404


class TestSessionScoringConsentAndCompletionFeed:
    """EVS scoring consent, completion feed idempotency, and biometric withdrawal."""

    def test_scored_update_consent_feed_idempotency_and_forgetting(self) -> None:
        """EVS updates require PUR-BIOMETRIC, feed intelligence once, and clear on withdrawal."""
        user = "score-alice"
        alice = _as(user)
        sid = alice.post(_BASE, json={"protocol_id": "deep_focus"}).json()["id"]

        # Without consent, any EVS field is refused with 403.
        assert alice.patch(f"{_BASE}/{sid}", json={"evs_grade": "F"}).status_code == 403

        _grant(user)
        # Protocol + telemetry sample provides target_hz for optimiser/ARSIS feed.
        assert (
            alice.post(
                f"{_BASE}/{sid}/recording",
                json={
                    "samples": [
                        {
                            "t_s": 1.0,
                            "phase_name": "entraining",
                            "target_hz": 10.0,
                            "intensity": 0.65,
                            "eeg_alpha": 0.55,
                        }
                    ]
                },
            ).status_code
            == 200
        )

        # Updating evs_peak alone (evs_avg is None) does not trigger completion feed.
        peak_only = alice.patch(f"{_BASE}/{sid}", json={"evs_peak": 88.0})
        assert peak_only.status_code == 200
        assert "intelligence_fed" not in peak_only.json()["state"]

        # First evs_avg update feeds intelligence and marks intelligence_fed=True.
        completed = alice.patch(
            f"{_BASE}/{sid}",
            json={"duration_s": 600.0, "evs_grade": "A", "evs_avg": 85.0, "evs_peak": 92.0},
        )
        assert completed.status_code == 200
        assert completed.json()["evs_grade"] == "A"
        assert completed.json()["state"]["intelligence_fed"] is True
        assert intel._lazy_optimizer().get_profile(user).session_count == 1

        # Second evs_avg update sees already_fed=True and does not double-feed.
        repeat = alice.patch(f"{_BASE}/{sid}", json={"evs_avg": 90.0})
        assert repeat.status_code == 200
        assert intel._lazy_optimizer().get_profile(user).session_count == 1

        with Session(get_engine()) as db:
            removed = sessions_mod.forget_session_recordings(user, db)
        assert removed >= 2
        cleared = alice.get(f"{_BASE}/{sid}").json()
        assert cleared["evs_avg"] is None
        assert cleared["evs_peak"] is None
        assert cleared["evs_grade"] is None
        assert alice.get(f"{_BASE}/{sid}/recording").json()["sample_count"] == 0


class TestSessionRecordings:
    """Recording append, consent gating, timeline read, summary, delete, and isolation."""

    def test_recording_lifecycle_consent_and_isolation(self) -> None:
        """Protocol samples stay open; readings need consent; timeline routes stay scoped."""
        owner = _as("rec-owner")
        intruder = _as("rec-intruder")
        sid = owner.post(_BASE, json={"protocol_id": "alpha_10hz"}).json()["id"]

        # Empty recording timeline and summary before any samples arrive.
        empty_tl = owner.get(f"{_BASE}/{sid}/recording")
        assert empty_tl.status_code == 200
        assert empty_tl.json() == {
            "session_id": sid,
            "sample_count": 0,
            "duration_s": 0.0,
            "samples": [],
        }
        empty_sum = owner.get(f"{_BASE}/{sid}/recording/summary")
        assert empty_sum.status_code == 200
        assert empty_sum.json() == {
            "session_id": sid,
            "sample_count": 0,
            "duration_s": 0.0,
            "has_recording": False,
        }

        # Protocol-only sample needs no biometric consent; readings need PUR-BIOMETRIC.
        protocol_only = {
            "samples": [
                {
                    "t_s": 2.0,
                    "phase_name": "ramp",
                    "target_hz": 10.0,
                    "carrier_hz": 220.0,
                    "intensity": 0.7,
                }
            ]
        }
        assert owner.post(f"{_BASE}/{sid}/recording", json=protocol_only).status_code == 200

        reading_batch = {
            "samples": [
                {
                    "t_s": 0.0,
                    "evs_score": 74.0,
                    "evs_verified": True,
                    "hrv_rmssd": 46.5,
                    "hrv_coherence": 0.72,
                    "heart_rate": 64.0,
                    "eeg_delta": 0.1,
                    "eeg_theta": 0.2,
                    "eeg_alpha": 0.5,
                    "eeg_beta": 0.15,
                    "eeg_gamma": 0.05,
                    "extra": {"source": "muse2"},
                }
            ]
        }
        assert owner.post(f"{_BASE}/{sid}/recording", json=reading_batch).status_code == 403

        _grant("rec-owner")
        added = owner.post(f"{_BASE}/{sid}/recording", json=reading_batch)
        assert added.status_code == 200
        assert added.json() == {"session_id": sid, "samples_added": 1}

        # Foreign caller is refused across all four recording endpoints.
        assert intruder.get(f"{_BASE}/{sid}/recording").status_code == 404
        assert intruder.get(f"{_BASE}/{sid}/recording/summary").status_code == 404
        assert intruder.post(f"{_BASE}/{sid}/recording", json=protocol_only).status_code == 404
        assert intruder.delete(f"{_BASE}/{sid}/recording").status_code == 404

        timeline = owner.get(f"{_BASE}/{sid}/recording").json()
        assert timeline["sample_count"] == 2
        assert timeline["duration_s"] == 2.0
        assert [s["t_s"] for s in timeline["samples"]] == [0.0, 2.0]
        assert timeline["samples"][0]["extra"] == {"source": "muse2"}

        summary = owner.get(f"{_BASE}/{sid}/recording/summary").json()
        assert summary == {
            "session_id": sid,
            "sample_count": 2,
            "duration_s": 2.0,
            "has_recording": True,
        }

        deleted = owner.delete(f"{_BASE}/{sid}/recording")
        assert deleted.status_code == 200
        assert deleted.json() == {"session_id": sid, "samples_deleted": 2}
        assert owner.get(f"{_BASE}/{sid}/recording/summary").json()["has_recording"] is False


class TestValidationOpenApiAndAuth:
    """OpenAPI schema enum, strict 422 validation matrix, and 401 auth rejection."""

    def test_openapi_publishes_evs_grade_enum(self) -> None:
        """OpenAPI schema publishes the exact five-value evs_grade enum."""
        schema_app = FastAPI()
        schema_app.include_router(sessions_mod.router)
        schemas = schema_app.openapi()["components"]["schemas"]
        grade_prop = schemas["UpdateSessionRequest"]["properties"]["evs_grade"]
        enum_values = {val for branch in grade_prop["anyOf"] for val in branch.get("enum", ())}
        assert enum_values == set(_GRADES)

    @pytest.mark.parametrize(
        ("method", "suffix", "payload"),
        [
            ("POST", "", {"protocol_id": "   "}),
            ("POST", "", {"protocol_id": 123}),
            ("POST", "", {"state": "not-a-dict"}),
            ("PATCH", "/{sid}", {"duration_s": -1.0}),
            ("PATCH", "/{sid}", {"duration_s": True}),
            ("PATCH", "/{sid}", {"evs_grade": "Z"}),
            ("PATCH", "/{sid}", {"evs_grade": ""}),
            ("PATCH", "/{sid}", {"evs_avg": -0.1}),
            ("PATCH", "/{sid}", {"evs_avg": 100.1}),
            ("PATCH", "/{sid}", {"evs_peak": 120.0}),
            ("PATCH", "/{sid}", {"evs_avg": float("nan")}),
            ("POST", "/{sid}/recording", {"samples": []}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": -0.5}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": float("nan")}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": True}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": 1.0, "evs_verified": "yes"}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": 1.0, "phase_name": "  "}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": 1.0, "evs_score": 101.0}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": 1.0, "intensity": 1.5}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": 1.0, "heart_rate": -10.0}]}),
            ("POST", "/{sid}/recording", {"samples": [{"t_s": 1.0, "eeg_alpha": -0.1}]}),
        ],
    )
    def test_invalid_payloads_return_422(
        self, method: str, suffix: str, payload: dict[str, object]
    ) -> None:
        """Malformed session creation, score updates, and telemetry samples return HTTP 422."""
        _grant("val-owner")
        client = _as("val-owner")
        sid = client.post(_BASE, json={"protocol_id": "valid_proto"}).json()["id"]
        path = f"{_BASE}{suffix.format(sid=sid)}"
        assert _request_raw(client, method, path, payload) == 422

    def test_unauthenticated_list_is_rejected(self) -> None:
        """Anonymous requests to /api/v1/sessions are rejected with 401."""
        anon = TestClient(_APP)
        assert anon.get(_BASE).status_code == 401
