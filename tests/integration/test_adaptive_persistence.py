# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive-compatibility Persistence Tests
"""Restart-survival contract for the adaptive-compatibility service.

Pins the Tier 4.2 conversion of the process-global
``AdaptiveCompatibilityService`` state onto the ORM store (engine
``"intelligence_adaptive"``): the learned per-user profile, the session
history, and the per-(protocol, goal) Bayesian-optimiser observations all
survive a process restart (simulated by dropping the module singleton over the
same database); rows are owner-scoped; plain reads write nothing; and the
import route lands on the token identity — a payload user_id can no longer
overwrite another account's learned profile (previously it could, and
persistence would have made that overwrite durable).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.intelligence.adaptive_compat as adaptive_compat
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.intelligence.adaptive import OptimizationGoal
from fluctara.intelligence.adaptive_compat import (
    AdaptiveCompatibilityService,
    AdaptiveSessionRecord,
    ResponsePattern,
    UserProfile,
)
from fluctara.intelligence.adaptive_persistence import AdaptiveCompatStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v2/phase14/adaptive"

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
def _fresh(grant_biometrics: Callable[[str], None]) -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    adaptive_compat._service = None
    yield
    adaptive_compat._service = None


def _restart() -> None:
    """Drop the module singleton; the database is the only surviving state."""
    adaptive_compat._service = None


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    response = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert response.status_code == 200
    return client


def _rows() -> dict[tuple[str, str], str | None]:
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "intelligence_adaptive")
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


def _session_payload(index: int, protocol: str = "deep_relaxation") -> dict[str, Any]:
    return {
        "session_id": f"adaptive-session-{index}",
        "protocol_name": protocol,
        "duration_seconds": 900 + index * 60,
        "phases_completed": 4,
        "total_phases": 4,
        "peak_entrainment": 74 + index * 2,
        "average_entrainment": 62 + index * 3,
        "final_entrainment": 58 + index * 2,
        "peak_coherence": 0.71 + index * 0.03,
        "average_coherence": 0.58 + index * 0.02,
        "modality_scores": {
            "audio_binaural": 0.82,
            "haptic_apollo": 0.76,
            "visual_geometric": 0.61,
        },
        "user_rating": 0.8,
        "user_comfort": 0.74,
        "parameters": {
            "intensity": 0.58 + index * 0.02,
            "ramp_duration": 34 + index * 2,
            "frequency_offset": 0.05 * index,
            "adaptation_rate": 0.12,
            "phase_duration_multiplier": 1.05 + index * 0.04,
            "alpha_peak": 10.2,
        },
    }


def _record(client: TestClient, index: int, protocol: str = "deep_relaxation") -> None:
    r = client.post(f"{_BASE}/record-session", json=_session_payload(index, protocol))
    assert r.status_code == 200, r.text
    assert r.json()["success"] is True


def _sample_record(user_id: str, session_id: str = "s1") -> AdaptiveSessionRecord:
    return AdaptiveSessionRecord(
        session_id=session_id,
        user_id=user_id,
        timestamp=datetime(2026, 7, 17, 9, 30, tzinfo=UTC),
        protocol_name="deep_relaxation",
        duration_seconds=900.0,
        phases_completed=4,
        total_phases=4,
        peak_entrainment=74.0,
        average_entrainment=62.0,
        final_entrainment=58.0,
        peak_coherence=0.71,
        average_coherence=0.58,
        modality_scores={"audio_binaural": 0.82},
        user_rating=0.8,
        user_comfort=None,
        parameters={"intensity": 0.6},
    )


class TestStoreRoundTrip:
    def test_profile_round_trips_raw_values(self) -> None:
        created = datetime(2026, 7, 1, 8, 0, tzinfo=UTC)
        profile = UserProfile(
            user_id="srt_a",
            created_at=created,
            updated_at=datetime(2026, 7, 17, 9, 0, tzinfo=UTC),
            response_pattern=ResponsePattern.AUDIO_DOMINANT,
            optimal_ramp_duration=33.333333333,
            intensity_preference=0.6180339887,
            frequency_sensitivity=1.05,
            modality_effectiveness={"audio_binaural": 0.7071067811},
            morning_effectiveness=0.51,
            afternoon_effectiveness=0.52,
            evening_effectiveness=0.53,
            adaptation_rate=0.11,
            sessions_analyzed=7,
            individual_alpha_freq=10.25,
            period_zone="Asia/Tokyo",
        )
        with _TestSession() as db:
            AdaptiveCompatStore(db=db).save_profile(profile)
        with _TestSession() as db:
            loaded = AdaptiveCompatStore(db=db).load_profile("srt_a")
        assert loaded is not None
        # Raw, unrounded values round-trip exactly (JSON preserves IEEE doubles).
        assert loaded.intensity_preference == 0.6180339887
        assert loaded.modality_effectiveness == {"audio_binaural": 0.7071067811}
        assert loaded.response_pattern is ResponsePattern.AUDIO_DOMINANT
        assert loaded.created_at == created
        assert loaded.sessions_analyzed == 7
        assert loaded.individual_alpha_freq == 10.25
        assert loaded.period_zone == "Asia/Tokyo"

    def test_profile_none_alpha_round_trips(self) -> None:
        now = datetime(2026, 7, 17, 9, 0, tzinfo=UTC)
        profile = UserProfile(user_id="srt_b", created_at=now, updated_at=now)
        with _TestSession() as db:
            AdaptiveCompatStore(db=db).save_profile(profile)
        with _TestSession() as db:
            loaded = AdaptiveCompatStore(db=db).load_profile("srt_b")
        assert loaded is not None
        assert loaded.individual_alpha_freq is None

    def test_foreign_owner_profile_loads_none(self) -> None:
        now = datetime(2026, 7, 17, 9, 0, tzinfo=UTC)
        with _TestSession() as db:
            AdaptiveCompatStore(db=db).save_profile(
                UserProfile(user_id="owner_a", created_at=now, updated_at=now)
            )
        with _TestSession() as db:
            assert AdaptiveCompatStore(db=db).load_profile("owner_b") is None

    def test_records_round_trip_oldest_first(self) -> None:
        params = {"intensity": 0.6, "ramp_duration": 34.0}
        with _TestSession() as db:
            store = AdaptiveCompatStore(db=db)
            for idx in range(3):
                record = _sample_record("rec_a", session_id=f"s{idx}")
                record.timestamp = datetime(2026, 7, 17, 9, idx, tzinfo=UTC)
                store.append_record(record, {**params, "frequency_offset": float(idx)})
        with _TestSession() as db:
            entries = AdaptiveCompatStore(db=db).records_of("rec_a")
        assert [entry[0].session_id for entry in entries] == ["s0", "s1", "s2"]
        assert [entry[1]["frequency_offset"] for entry in entries] == [0.0, 1.0, 2.0]
        assert entries[0][0].user_comfort is None
        assert entries[0][0].user_rating == 0.8
        with _TestSession() as db:
            assert AdaptiveCompatStore(db=db).records_of("rec_b") == []


class TestRestartSurvival:
    def test_profile_history_and_insights_survive(self) -> None:
        alice = _as("adapt_alice")
        for idx in range(3):
            _record(alice, idx)
        pre_export = alice.get(f"{_BASE}/export/ignored").json()
        assert pre_export["profile"]["sessions_analyzed"] == 3

        _restart()

        post_export = alice.get(f"{_BASE}/export/ignored").json()
        # The whole learned profile (rounded projection) is bit-identical after
        # the restart; only the export timestamp moves.
        assert post_export["profile"] == pre_export["profile"]
        assert post_export["session_count"] == 3

        insights = alice.get(f"{_BASE}/insights/ignored").json()
        assert insights["sessions_completed"] == 3
        assert insights["best_modality"] == "audio_binaural"

    def test_optimizer_history_survives(self) -> None:
        alice = _as("adapt_opt")
        for idx in range(3):
            _record(alice, idx)
        _restart()
        optimized = alice.post(
            f"{_BASE}/optimize",
            json={"protocol_name": "deep_relaxation", "goal": "deep_state"},
        ).json()
        assert not any("Insufficient" in item for item in optimized["rationale"])

    def test_optimizer_observations_replayed_past_exploration(self) -> None:
        # Five recorded sessions put every (protocol, goal) optimiser past the
        # BayesianOptimizer exploration threshold (< 5 observations => confidence
        # exactly 0.0), so a non-zero confidence after the restart proves the
        # observations were replayed, not merely the history length.
        alice = _as("adapt_five")
        for idx in range(5):
            _record(alice, idx)
        _restart()
        optimized = alice.post(
            f"{_BASE}/optimize",
            json={"protocol_name": "deep_relaxation", "goal": "maximize_entrainment"},
        ).json()
        assert not any("Insufficient" in item for item in optimized["rationale"])
        assert optimized["confidence"] > 0.0

    def test_recording_continues_across_restart(self) -> None:
        alice = _as("adapt_cont")
        for idx in range(2):
            _record(alice, idx)
        _restart()
        _record(alice, 2)
        profile = alice.get(f"{_BASE}/profile/ignored").json()["profile"]
        assert profile["sessions_analyzed"] == 3


class TestImportAuthz:
    def test_import_lands_on_token_identity_not_payload(self) -> None:
        alice, bob = _as("import_alice"), _as("import_bob")
        payload = {
            "profile": {
                "user_id": "import_bob",
                "intensity_preference": 0.9,
            }
        }
        assert alice.post(f"{_BASE}/import", json=payload).json()["success"] is True
        # Bob's profile is untouched — the payload user_id could not target him.
        bob_profile = bob.get(f"{_BASE}/profile/ignored").json()["profile"]
        assert bob_profile["intensity_preference"] == 0.5
        # The import landed on the caller instead.
        alice_profile = alice.get(f"{_BASE}/profile/ignored").json()["profile"]
        assert alice_profile["intensity_preference"] == 0.9
        assert _rows() == {("profile", "import_alice"): "import_alice"}

    def test_imported_profile_survives_restart(self) -> None:
        alice = _as("import_surv")
        exported = alice.get(f"{_BASE}/export/ignored").json()
        edited = dict(exported)
        edited["profile"] = dict(exported["profile"])
        edited["profile"]["intensity_preference"] = 0.77
        assert alice.post(f"{_BASE}/import", json=edited).json()["success"] is True
        _restart()
        profile = alice.get(f"{_BASE}/profile/ignored").json()["profile"]
        assert profile["intensity_preference"] == 0.77

    def test_import_after_restart_keeps_replayed_history(self) -> None:
        alice = _as("import_hist")
        for idx in range(3):
            _record(alice, idx)
        _restart()
        # The import hydrates first, so the stored history and optimiser
        # observations stay live underneath the replaced profile.
        payload = {"profile": {"intensity_preference": 0.66}}
        assert alice.post(f"{_BASE}/import", json=payload).json()["success"] is True
        optimized = alice.post(
            f"{_BASE}/optimize",
            json={"protocol_name": "deep_relaxation", "goal": "deep_state"},
        ).json()
        assert not any("Insufficient" in item for item in optimized["rationale"])
        profile = alice.get(f"{_BASE}/profile/ignored").json()["profile"]
        assert profile["intensity_preference"] == 0.66


class TestBoundaries:
    def test_plain_reads_write_nothing(self) -> None:
        alice = _as("read_only")
        assert alice.get(f"{_BASE}/profile/ignored").status_code == 200
        assert alice.get(f"{_BASE}/insights/ignored").status_code == 200
        assert (
            alice.get(f"{_BASE}/recommend/ignored", params={"target_state": "theta"}).status_code
            == 200
        )
        assert alice.get(f"{_BASE}/export/ignored").status_code == 200
        assert _rows() == {}

    def test_empty_import_fails_and_writes_nothing(self) -> None:
        alice = _as("import_empty")
        assert alice.post(f"{_BASE}/import", json={}).json()["success"] is False
        assert _rows() == {}

    def test_rows_carry_the_owner(self) -> None:
        alice = _as("row_owner")
        _record(alice, 0)
        rows = _rows()
        assert rows[("profile", "row_owner")] == "row_owner"
        record_rows = [key for key in rows if key[0] == "record"]
        assert len(record_rows) == 1
        assert rows[record_rows[0]] == "row_owner"

    def test_record_response_shape_unchanged(self) -> None:
        alice = _as("resp_shape")
        r = alice.post(f"{_BASE}/record-session", json=_session_payload(0))
        assert r.json() == {
            "success": True,
            "message": "Session recorded successfully",
            "sessions_analyzed": 1,
        }

    def test_concurrent_appends_all_survive(self, tmp_path: Path) -> None:
        db_file = tmp_path / "adaptive.db"
        file_engine = create_engine(
            sqlite_url_for_path(db_file), connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(bind=file_engine)
        file_session = sessionmaker(bind=file_engine, autoflush=False, expire_on_commit=False)

        def _append(i: int) -> None:
            """Use one independent session per writer and close it even on failure."""
            with file_session() as db:
                AdaptiveCompatStore(db).append_record(
                    _sample_record("conc", session_id=f"s{i}"), {"intensity": 0.6}
                )

        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(_append, range(32)))

            with file_session() as reader:
                entries = AdaptiveCompatStore(reader).records_of("conc")
            assert len(entries) == 32
            assert {entry[0].session_id for entry in entries} == {f"s{i}" for i in range(32)}
        finally:
            file_engine.dispose()

    @pytest.mark.parametrize("release", [True, False])
    def test_busy_append_before_first_write(self, tmp_path: Path, release: bool) -> None:
        """A real rival holds the first reservation and optionally yields before the second."""
        engine = create_engine(
            sqlite_url_for_path(tmp_path / "busy.db"), connect_args={"timeout": 0}
        )
        try:
            GenericStore.metadata.tables[GenericStore.__tablename__].create(engine)
            sessions = sessionmaker(bind=engine)
            with sessions() as rival, sessions() as db:
                rival.connection().exec_driver_sql("BEGIN IMMEDIATE")
                attempts = 0

                def observe(
                    _conn: Any, _cursor: Any, statement: str, _params: Any, _ctx: Any, _many: bool
                ) -> None:
                    """Coordinate the two SQLite connections without timing assumptions."""
                    nonlocal attempts
                    if statement == "BEGIN IMMEDIATE":
                        attempts += 1
                        if release and attempts == 2:
                            rival.commit()

                event.listen(engine, "before_cursor_execute", observe)
                store = AdaptiveCompatStore(db)
                record = _sample_record("writer")
                if release:
                    store.append_record(record, {})
                else:
                    with pytest.raises(OperationalError) as failure:
                        store.append_record(record, {})
                    assert failure.value.statement == "BEGIN IMMEDIATE"
                    assert isinstance(failure.value.orig, sqlite3.OperationalError)
                    assert failure.value.orig.sqlite_errorcode == sqlite3.SQLITE_BUSY
                    rival.rollback()
                assert attempts == 2
                assert not db.in_transaction()
                entries = store.records_of("writer")
                assert [item.session_id for item, _ in entries] == (["s1"] if release else [])
        finally:
            engine.dispose()

    def test_busy_append_preserves_pending_work(self, tmp_path: Path) -> None:
        """A busy writer must not roll back unrelated unflushed changes."""
        engine = create_engine(
            sqlite_url_for_path(tmp_path / "pending.db"), connect_args={"timeout": 0}
        )
        try:
            GenericStore.metadata.tables[GenericStore.__tablename__].create(engine)
            sessions = sessionmaker(bind=engine, autoflush=False)
            with sessions() as rival, sessions() as db:
                rival.connection().exec_driver_sql("BEGIN IMMEDIATE")
                pending = GenericStore(
                    engine="test", entity_type="item", entity_id="one", data_json="{}"
                )
                db.add(pending)
                with pytest.raises(OperationalError) as failure:
                    AdaptiveCompatStore(db).append_record(_sample_record("writer"), {})
                assert failure.value.statement == "BEGIN IMMEDIATE"
                assert pending in db.new
                rival.rollback()
                db.commit()
            with sessions() as reader:
                assert reader.query(GenericStore).one().entity_id == "one"
        finally:
            engine.dispose()

    def test_loaded_profile_user_id_is_restamped_from_owner(self) -> None:
        # Defence-in-depth (second-eye suggestion): the decode path re-stamps
        # the query owner instead of trusting the stored blob, so an
        # out-of-band tampered user_id inside the JSON cannot leak through.
        profile = UserProfile(
            user_id="restamp_a",
            created_at=datetime(2026, 7, 1, tzinfo=UTC),
            updated_at=datetime(2026, 7, 1, tzinfo=UTC),
        )
        with _TestSession() as db:
            AdaptiveCompatStore(db=db).save_profile(profile)
        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(GenericStore.engine == "intelligence_adaptive")
                .filter(GenericStore.entity_type == "profile")
                .filter(GenericStore.entity_id == "restamp_a")
                .one()
            )
            blob = json.loads(row.data_json)
            blob["user_id"] = "mallory"
            row.data_json = json.dumps(blob)
            db.commit()
        with _TestSession() as db:
            loaded = AdaptiveCompatStore(db=db).load_profile("restamp_a")
        assert loaded is not None
        assert loaded.user_id == "restamp_a"


class TestPureHooks:
    def test_has_user_and_restore_skip_if_live(self) -> None:
        service = AdaptiveCompatibilityService()
        assert service.has_user("hook_a") is False
        live = service.get_or_create_profile("hook_a")
        live.intensity_preference = 0.9
        assert service.has_user("hook_a") is True
        now = datetime(2026, 7, 17, 9, 0, tzinfo=UTC)
        stale = UserProfile(user_id="hook_a", created_at=now, updated_at=now)
        service.restore_user(stale, [(_sample_record("hook_a"), {"intensity": 0.5})])
        # The live profile wins; the stale restore is a no-op.
        assert service.get_or_create_profile("hook_a").intensity_preference == 0.9
        assert service.get_user_insights("hook_a")["sessions_completed"] == 0

    def test_restore_user_replays_observations(self) -> None:
        service = AdaptiveCompatibilityService()
        now = datetime(2026, 7, 17, 9, 0, tzinfo=UTC)
        # A persisted profile always carries the full modality map (both
        # creation paths seed it), so the restored fixture mirrors that.
        profile = UserProfile(
            user_id="hook_b",
            created_at=now,
            updated_at=now,
            modality_effectiveness={m: 0.5 for m in service.DEFAULT_MODALITIES},
        )
        entries = [
            (_sample_record("hook_b", session_id=f"s{idx}"), {"intensity": 0.5 + idx * 0.1})
            for idx in range(3)
        ]
        service.restore_user(profile, entries)
        for goal in OptimizationGoal:
            optimizer = service._get_optimizer("hook_b", "deep_relaxation", goal)
            assert optimizer.observation_count == 3
        assert service.get_user_insights("hook_b")["sessions_completed"] == 3

    def test_last_replay_entry_matches_fed_observation(self) -> None:
        service = AdaptiveCompatibilityService()
        result = service.record_session(user_id="hook_c", **_session_payload(1))
        assert result["success"] is True
        record, params = service.last_replay_entry("hook_c")
        assert record.session_id == "adaptive-session-1"
        # The recomputed snapshot equals the exact parameters the optimisers
        # observed (the profile has not moved since record_session fed them).
        expected = service._optimizer_params(record, service.get_or_create_profile("hook_c"))
        assert params == expected
        assert params["intensity"] == 0.6

    def test_import_profile_forces_owner_and_rejects_empty(self) -> None:
        service = AdaptiveCompatibilityService()
        assert service.import_profile({}, owner="hook_d") is False
        assert service.import_profile({"profile": {}}, owner="hook_d") is False
        ok = service.import_profile(
            {"profile": {"user_id": "someone_else", "intensity_preference": 0.9}},
            owner="hook_d",
        )
        assert ok is True
        assert service.has_user("someone_else") is False
        imported = service.get_or_create_profile("hook_d")
        assert imported.user_id == "hook_d"
        assert imported.intensity_preference == 0.9
