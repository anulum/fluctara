# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Session Recording (telemetry timeline, replay, biometrics)
"""Multi-angle tests for the session recording subsystem.

Coverage axes:
  - Schema: table creation, column types, foreign key enforcement
  - CRUD: single sample insert, batch insert, retrieval, deletion
  - Ordering: timeline samples returned in ascending t_s order
  - Boundary: empty recordings, zero-time samples, nullable biometrics
  - Data integrity: biometric fields round-trip through SQLite without loss
  - Performance: batch insert of 1000+ samples completes without error
  - Cascade: deleting a session cascades to recording samples
  - Concurrency: multiple sessions with interleaved recordings
  - Serialisation: recording_sample_to_dict round-trip
  - API endpoints: REST POST/GET/DELETE recording routes
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from fluctara.api.v1 import sessions
from fluctara.api.v1.privacy import get_rights_store
from fluctara.db.sessions import RecordingSample, SessionStore
from fluctara.privacy.registry import notice_version_for
from tests.recording_store_support import recording_files
from tests.unit._optional import must

# ── Fixtures ────────────────────────────────────────────────────


_CALLER = "test-user"


@pytest.fixture
def store() -> Iterator[SessionStore]:
    """Close each isolated recording store after its last caller."""
    with closing(SessionStore(":memory:")) as isolated:
        yield isolated


@pytest.fixture
def store_with_session(store: SessionStore) -> tuple[SessionStore, str]:
    s = store.create(protocol_id="alpha_entrainment")
    return store, s.id


@pytest.fixture
def sample_factory() -> Callable[..., RecordingSample]:
    """Create RecordingSample instances with sensible defaults."""

    def _make(
        t_s: float = 0.0,
        evs_score: float | None = 72.5,
        phase_name: str | None = "entraining",
        target_hz: float | None = 10.0,
        carrier_hz: float | None = 400.0,
        intensity: float | None = 0.8,
        hrv_rmssd: float | None = 45.2,
        hrv_coherence: float | None = 0.65,
        heart_rate: float | None = 68.0,
        eeg_delta: float | None = 0.2,
        eeg_theta: float | None = 0.3,
        eeg_alpha: float | None = 0.5,
        eeg_beta: float | None = 0.15,
        eeg_gamma: float | None = 0.05,
    ) -> RecordingSample:
        return RecordingSample(
            t_s=t_s,
            evs_score=evs_score,
            evs_verified=evs_score is not None and evs_score > 70,
            phase_name=phase_name,
            target_hz=target_hz,
            carrier_hz=carrier_hz,
            intensity=intensity,
            hrv_rmssd=hrv_rmssd,
            hrv_coherence=hrv_coherence,
            heart_rate=heart_rate,
            eeg_delta=eeg_delta,
            eeg_theta=eeg_theta,
            eeg_alpha=eeg_alpha,
            eeg_beta=eeg_beta,
            eeg_gamma=eeg_gamma,
            extra={"note": "test"},
        )

    return _make


@pytest.fixture
def client(store: SessionStore, tmp_path: Path) -> Iterator[TestClient]:
    """Exercise the recording router with a signed token and an isolated real grant."""
    from fastapi import FastAPI

    from fluctara.middleware.auth import AuthMiddleware
    from fluctara.platform.auth import create_token, get_auth_secret

    app = FastAPI()
    secret = get_auth_secret()
    app.add_middleware(AuthMiddleware, secret=secret)
    app.include_router(sessions.router)
    with recording_files(tmp_path, store):
        get_rights_store().record_grant(
            _CALLER,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=True,
            decision_code="test.granted",
        )
        with closing(TestClient(app)) as caller:
            caller.headers["Authorization"] = f"Bearer {create_token(_CALLER, secret)}"
            yield caller


# ═══════════════════════════════════════════════════════════════
# Schema & table creation
# ═══════════════════════════════════════════════════════════════


class TestSchema:
    def test_recording_table_exists(self, store: SessionStore) -> None:
        row = store._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='session_recordings'"
        ).fetchone()
        assert row is not None

    def test_recording_index_exists(self, store: SessionStore) -> None:
        row = store._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_recording_session_t'"
        ).fetchone()
        assert row is not None

    def test_foreign_key_enforcement(self, store: SessionStore) -> None:
        """Inserting a recording for a non-existent session fails."""
        sample = RecordingSample(t_s=0.0)
        with pytest.raises(sqlite3.IntegrityError):
            store.add_recording_sample("nonexistent_session_id", sample)

    def test_recording_columns(self, store: SessionStore) -> None:
        """All expected columns are present in the recording table."""
        cols = store._conn.execute("PRAGMA table_info(session_recordings)").fetchall()
        col_names = {c["name"] for c in cols}
        expected = {
            "id",
            "session_id",
            "t_s",
            "evs_score",
            "evs_verified",
            "phase_name",
            "target_hz",
            "carrier_hz",
            "intensity",
            "hrv_rmssd",
            "hrv_coherence",
            "heart_rate",
            "eeg_delta",
            "eeg_theta",
            "eeg_alpha",
            "eeg_beta",
            "eeg_gamma",
            "extra_json",
        }
        assert expected.issubset(col_names)


# ═══════════════════════════════════════════════════════════════
# Single sample CRUD
# ═══════════════════════════════════════════════════════════════


class TestSingleSample:
    def test_add_and_retrieve(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        store, sid = store_with_session
        sample = sample_factory(t_s=2.5)
        store.add_recording_sample(sid, sample)
        recording = store.get_recording(sid)
        assert len(recording) == 1
        assert recording[0].t_s == 2.5
        assert recording[0].evs_score == 72.5
        assert recording[0].phase_name == "entraining"

    def test_biometric_fields_roundtrip(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        store, sid = store_with_session
        sample = sample_factory(
            t_s=5.0,
            hrv_rmssd=52.3,
            hrv_coherence=0.712,
            heart_rate=73.0,
            eeg_delta=0.18,
            eeg_theta=0.29,
            eeg_alpha=0.48,
            eeg_beta=0.12,
            eeg_gamma=0.03,
        )
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert abs(must(r.hrv_rmssd) - 52.3) < 1e-9
        assert abs(must(r.hrv_coherence) - 0.712) < 1e-9
        assert abs(must(r.heart_rate) - 73.0) < 1e-9
        assert abs(must(r.eeg_delta) - 0.18) < 1e-9
        assert abs(must(r.eeg_theta) - 0.29) < 1e-9
        assert abs(must(r.eeg_alpha) - 0.48) < 1e-9
        assert abs(must(r.eeg_beta) - 0.12) < 1e-9
        assert abs(must(r.eeg_gamma) - 0.03) < 1e-9

    def test_extra_json_roundtrip(self, store_with_session: tuple[SessionStore, str]) -> None:
        store, sid = store_with_session
        sample = RecordingSample(
            t_s=1.0,
            extra={"custom_metric": 42.0, "tags": ["focus", "binaural"]},
        )
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert r.extra["custom_metric"] == 42.0
        assert r.extra["tags"] == ["focus", "binaural"]

    def test_nullable_biometrics(self, store_with_session: tuple[SessionStore, str]) -> None:
        """All biometric fields are nullable — a recording with only t_s is valid."""
        store, sid = store_with_session
        sample = RecordingSample(t_s=0.0)
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert r.evs_score is None
        assert r.hrv_rmssd is None
        assert r.eeg_alpha is None
        assert r.heart_rate is None

    def test_evs_verified_bool_conversion(
        self, store_with_session: tuple[SessionStore, str]
    ) -> Any:
        """evs_verified is stored as INTEGER but returned as bool."""
        store, sid = store_with_session
        sample = RecordingSample(t_s=0.0, evs_verified=True)
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert r.evs_verified is True
        assert isinstance(r.evs_verified, bool)


# ═══════════════════════════════════════════════════════════════
# Batch insert
# ═══════════════════════════════════════════════════════════════


class TestBatchInsert:
    def test_batch_basic(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        store, sid = store_with_session
        samples = [sample_factory(t_s=i * 2.0) for i in range(10)]
        count = store.add_recording_batch(sid, samples)
        assert count == 10
        assert len(store.get_recording(sid)) == 10

    def test_batch_ordering(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        """Samples returned in ascending t_s order regardless of insert order."""
        store, sid = store_with_session
        # Insert in reverse order
        samples = [sample_factory(t_s=float(i)) for i in reversed(range(5))]
        store.add_recording_batch(sid, samples)
        recording = store.get_recording(sid)
        times = [s.t_s for s in recording]
        assert times == sorted(times)

    def test_batch_empty(self, store_with_session: tuple[SessionStore, str]) -> None:
        store, sid = store_with_session
        count = store.add_recording_batch(sid, [])
        assert count == 0
        assert store.recording_sample_count(sid) == 0

    def test_batch_1000_samples(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        """Performance: 1000 samples in single batch."""
        store, sid = store_with_session
        samples = [sample_factory(t_s=i * 0.5) for i in range(1000)]
        count = store.add_recording_batch(sid, samples)
        assert count == 1000
        assert store.recording_sample_count(sid) == 1000

    def test_incremental_batches(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        """Multiple batch inserts accumulate correctly."""
        store, sid = store_with_session
        store.add_recording_batch(sid, [sample_factory(t_s=i * 2.0) for i in range(5)])
        store.add_recording_batch(sid, [sample_factory(t_s=10.0 + i * 2.0) for i in range(5)])
        assert store.recording_sample_count(sid) == 10
        recording = store.get_recording(sid)
        assert recording[0].t_s == 0.0
        assert recording[-1].t_s == 18.0


# ═══════════════════════════════════════════════════════════════
# Counting and deletion
# ═══════════════════════════════════════════════════════════════


class TestCountAndDelete:
    def test_sample_count(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        store, sid = store_with_session
        assert store.recording_sample_count(sid) == 0
        store.add_recording_batch(sid, [sample_factory(t_s=float(i)) for i in range(7)])
        assert store.recording_sample_count(sid) == 7

    def test_delete_recording(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        store, sid = store_with_session
        store.add_recording_batch(sid, [sample_factory(t_s=float(i)) for i in range(5)])
        deleted = store.delete_recording(sid)
        assert deleted == 5
        assert store.recording_sample_count(sid) == 0

    def test_delete_empty_recording(self, store_with_session: tuple[SessionStore, str]) -> None:
        store, sid = store_with_session
        assert store.delete_recording(sid) == 0

    def test_delete_nonexistent_session_recording(self, store: SessionStore) -> None:
        assert store.delete_recording("nonexistent") == 0


# ═══════════════════════════════════════════════════════════════
# Cascade on session delete
# ═══════════════════════════════════════════════════════════════


class TestCascade:
    def test_session_delete_cascades_to_recordings(
        self,
        store_with_session: tuple[SessionStore, str],
        sample_factory: Callable[..., RecordingSample],
    ) -> Any:
        """Deleting a session should cascade-delete its recording samples."""
        store, sid = store_with_session
        store.add_recording_batch(sid, [sample_factory(t_s=float(i)) for i in range(5)])
        assert store.recording_sample_count(sid) == 5
        store.delete(sid)
        assert store.recording_sample_count(sid) == 0


# ═══════════════════════════════════════════════════════════════
# Multi-session interleaving
# ═══════════════════════════════════════════════════════════════


class TestMultiSession:
    def test_recordings_isolated_between_sessions(
        self, store: SessionStore, sample_factory: Callable[..., RecordingSample]
    ) -> Any:
        s1 = store.create(protocol_id="alpha")
        s2 = store.create(protocol_id="theta")
        store.add_recording_batch(
            s1.id, [sample_factory(t_s=float(i), phase_name="alpha") for i in range(3)]
        )
        store.add_recording_batch(
            s2.id, [sample_factory(t_s=float(i), phase_name="theta") for i in range(5)]
        )
        assert store.recording_sample_count(s1.id) == 3
        assert store.recording_sample_count(s2.id) == 5
        r1 = store.get_recording(s1.id)
        assert all(s.phase_name == "alpha" for s in r1)
        r2 = store.get_recording(s2.id)
        assert all(s.phase_name == "theta" for s in r2)


# ═══════════════════════════════════════════════════════════════
# Serialisation
# ═══════════════════════════════════════════════════════════════


class TestSerialisation:
    def test_recording_sample_to_dict(
        self, store: SessionStore, sample_factory: Callable[..., RecordingSample]
    ) -> Any:
        sample = sample_factory(t_s=3.0)
        d = store.recording_sample_to_dict(sample)
        assert d["t_s"] == 3.0
        assert d["evs_score"] == 72.5
        assert d["phase_name"] == "entraining"
        assert d["hrv_rmssd"] == 45.2
        assert d["extra"] == {"note": "test"}

    def test_dataclass_asdict_roundtrip(
        self, sample_factory: Callable[..., RecordingSample]
    ) -> Any:
        sample = sample_factory(t_s=7.5)
        d = asdict(sample)
        restored = RecordingSample(**d)
        assert restored.t_s == sample.t_s
        assert restored.evs_score == sample.evs_score
        assert restored.extra == sample.extra


# ═══════════════════════════════════════════════════════════════
# Data integrity — edge cases
# ═══════════════════════════════════════════════════════════════


class TestDataIntegrity:
    def test_zero_time_sample(self, store_with_session: tuple[SessionStore, str]) -> None:
        store, sid = store_with_session
        sample = RecordingSample(t_s=0.0, evs_score=50.0)
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert r.t_s == 0.0

    def test_very_long_session(self, store_with_session: tuple[SessionStore, str]) -> None:
        """8-hour session (28800s) with 2s interval = 14400 timestamps."""
        store, sid = store_with_session
        # Just verify large t_s values are stored correctly
        sample = RecordingSample(t_s=28800.0, evs_score=85.0)
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert r.t_s == 28800.0

    def test_floating_point_precision(self, store_with_session: tuple[SessionStore, str]) -> None:
        store, sid = store_with_session
        sample = RecordingSample(
            t_s=0.1 + 0.2,  # classic float issue: 0.30000000000000004
            eeg_alpha=math.pi / 10,
        )
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert abs(must(r.t_s) - 0.3) < 1e-10
        assert abs(must(r.eeg_alpha) - math.pi / 10) < 1e-10

    def test_empty_extra_dict(self, store_with_session: tuple[SessionStore, str]) -> None:
        store, sid = store_with_session
        sample = RecordingSample(t_s=1.0, extra={})
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert r.extra == {}

    def test_phase_name_with_special_chars(
        self, store_with_session: tuple[SessionStore, str]
    ) -> Any:
        store, sid = store_with_session
        sample = RecordingSample(t_s=1.0, phase_name="ramp_down—deepening (α→θ)")
        store.add_recording_sample(sid, sample)
        r = store.get_recording(sid)[0]
        assert r.phase_name == "ramp_down—deepening (α→θ)"


# ═══════════════════════════════════════════════════════════════
# REST API endpoints
# ═══════════════════════════════════════════════════════════════


class TestAPI:
    def test_post_recording_batch(self, client: TestClient, store: SessionStore) -> None:
        s = store.create(user_id=_CALLER, protocol_id="focus")
        resp = client.post(
            f"/api/v1/sessions/{s.id}/recording",
            json={
                "samples": [
                    {"t_s": 0.0, "evs_score": 50.0, "phase_name": "baseline"},
                    {"t_s": 2.0, "evs_score": 65.0, "phase_name": "ramp"},
                    {"t_s": 4.0, "evs_score": 78.0, "phase_name": "entraining"},
                ]
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["samples_added"] == 3
        assert data["session_id"] == s.id

    def test_get_recording(self, client: TestClient, store: SessionStore) -> None:
        s = store.create(protocol_id="theta")
        store.add_recording_batch(
            s.id,
            [
                RecordingSample(t_s=0.0, evs_score=40.0),
                RecordingSample(t_s=2.0, evs_score=55.0),
            ],
        )
        resp = client.get(f"/api/v1/sessions/{s.id}/recording")
        assert resp.status_code == 200
        data = resp.json()
        assert data["sample_count"] == 2
        assert data["duration_s"] == 2.0
        assert len(data["samples"]) == 2
        assert data["samples"][0]["t_s"] == 0.0
        assert data["samples"][1]["evs_score"] == 55.0

    def test_get_recording_empty(self, client: TestClient, store: SessionStore) -> None:
        s = store.create()
        resp = client.get(f"/api/v1/sessions/{s.id}/recording")
        assert resp.status_code == 200
        data = resp.json()
        assert data["sample_count"] == 0
        assert data["duration_s"] == 0.0
        assert data["samples"] == []

    def test_recording_summary(self, client: TestClient, store: SessionStore) -> None:
        s = store.create(protocol_id="delta")
        store.add_recording_batch(
            s.id,
            [RecordingSample(t_s=i * 2.0) for i in range(10)],
        )
        resp = client.get(f"/api/v1/sessions/{s.id}/recording/summary")
        assert resp.status_code == 200
        data = resp.json()
        assert data["sample_count"] == 10
        assert data["has_recording"] is True
        assert data["duration_s"] == 18.0

    def test_recording_summary_empty(self, client: TestClient, store: SessionStore) -> None:
        s = store.create()
        resp = client.get(f"/api/v1/sessions/{s.id}/recording/summary")
        assert resp.status_code == 200
        data = resp.json()
        assert data["has_recording"] is False
        assert data["sample_count"] == 0

    def test_delete_recording(self, client: TestClient, store: SessionStore) -> None:
        s = store.create()
        store.add_recording_batch(s.id, [RecordingSample(t_s=float(i)) for i in range(5)])
        resp = client.delete(f"/api/v1/sessions/{s.id}/recording")
        assert resp.status_code == 200
        assert resp.json()["samples_deleted"] == 5
        assert store.recording_sample_count(s.id) == 0

    def test_post_recording_404(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/sessions/nonexistent/recording",
            json={"samples": [{"t_s": 0.0}]},
        )
        assert resp.status_code == 404

    def test_get_recording_404(self, client: TestClient) -> None:
        resp = client.get("/api/v1/sessions/nonexistent/recording")
        assert resp.status_code == 404

    def test_full_biometric_sample_via_api(self, client: TestClient, store: SessionStore) -> None:
        """Post a sample with all biometric fields and verify round-trip."""
        s = store.create(user_id=_CALLER, protocol_id="clinical")
        resp = client.post(
            f"/api/v1/sessions/{s.id}/recording",
            json={
                "samples": [
                    {
                        "t_s": 5.0,
                        "evs_score": 82.0,
                        "evs_verified": True,
                        "phase_name": "entraining",
                        "target_hz": 10.0,
                        "carrier_hz": 400.0,
                        "intensity": 0.75,
                        "hrv_rmssd": 48.5,
                        "hrv_coherence": 0.72,
                        "heart_rate": 65.0,
                        "eeg_delta": 0.15,
                        "eeg_theta": 0.28,
                        "eeg_alpha": 0.52,
                        "eeg_beta": 0.11,
                        "eeg_gamma": 0.04,
                        "extra": {"source": "muse2"},
                    }
                ]
            },
        )
        assert resp.status_code == 200
        get_resp = client.get(f"/api/v1/sessions/{s.id}/recording")
        sample = get_resp.json()["samples"][0]
        assert sample["evs_score"] == 82.0
        assert sample["evs_verified"] is True
        assert sample["hrv_rmssd"] == 48.5
        assert sample["hrv_coherence"] == 0.72
        assert sample["heart_rate"] == 65.0
        assert sample["eeg_alpha"] == 0.52
        assert sample["extra"]["source"] == "muse2"

    def test_batch_with_partial_biometrics(self, client: TestClient, store: SessionStore) -> None:
        """Some samples have biometrics, others don't — all are valid."""
        s = store.create(user_id=_CALLER)
        resp = client.post(
            f"/api/v1/sessions/{s.id}/recording",
            json={
                "samples": [
                    {"t_s": 0.0, "evs_score": 30.0},
                    {"t_s": 2.0, "hrv_rmssd": 40.0, "heart_rate": 72.0},
                    {"t_s": 4.0, "eeg_alpha": 0.5, "eeg_theta": 0.3},
                    {"t_s": 6.0},  # minimal — only timestamp
                ]
            },
        )
        assert resp.status_code == 200
        assert resp.json()["samples_added"] == 4

    def test_recording_timeline_ordering_via_api(
        self, client: TestClient, store: SessionStore
    ) -> None:
        """Verify samples are returned sorted by t_s even if posted out of order."""
        s = store.create()
        client.post(
            f"/api/v1/sessions/{s.id}/recording",
            json={
                "samples": [
                    {"t_s": 6.0, "phase_name": "third"},
                    {"t_s": 2.0, "phase_name": "first"},
                    {"t_s": 4.0, "phase_name": "second"},
                ]
            },
        )
        resp = client.get(f"/api/v1/sessions/{s.id}/recording")
        samples = resp.json()["samples"]
        assert samples[0]["phase_name"] == "first"
        assert samples[1]["phase_name"] == "second"
        assert samples[2]["phase_name"] == "third"
