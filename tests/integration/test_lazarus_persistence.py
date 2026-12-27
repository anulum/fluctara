# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus Session Persistence Tests
"""Restart-survival and cross-transport contract for the Lazarus session store.

Pins the Tier 4.2 conversion of ``CoherenceHealingSimulator`` onto the ORM
store (engine ``"coherencehealing"``): a live healing session — its physics
readout, per-layer state, accumulated epigenetic markers and the Kuramoto phase
vector — survives a process restart (simulated by clearing the module-global
engines over the same database); the REST route and the ``/ws/lazarus`` socket
now serve ONE durable row, so a session one surface starts is visible to the
other (the two previously independent in-memory engines were a split brain);
the phase vector round-trips exactly so a hydrated session resumes from its true
integrator state; ``started_at`` is reconstructed from the stored wall clock so
the end-of-session duration stays correct across the boundary; the row is
owner-scoped so one account cannot read or clear another's session; and the row
is deleted on stop.
"""

from __future__ import annotations

import importlib.util
import json
import math
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.lazarus as rest_lazarus
import fluctara.coherencehealing.simulator as simulator_mod
import fluctara.ws.lazarus as ws_lazarus
from fluctara.coherencehealing.persistence import LazarusSessionStore, PersistedHealingSessions
from fluctara.coherencehealing.simulator import (
    CoherenceHealingSimulator,
    HealingTarget,
    UnknownHealingTargetError,
    reset_shared_engine,
)
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/lazarus"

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
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Empty database per test, served to REST and the WS factory alike, with
    both module-global engines cleared so no in-memory session leaks between
    tests (or masks a hydration path)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    reset_shared_engine()
    monkeypatch.setattr(ws_lazarus, "_session_factory", _TestSession)
    yield
    reset_shared_engine()


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return client


def _ws_url(uid: str) -> str:
    return f"/ws/lazarus/anysid?token={create_token(uid, _AUTH_SECRET)}"


def _restart() -> None:
    """Drop the in-memory working set of both transports; the database is the
    only surviving state — exactly a redeploy."""
    reset_shared_engine()


def _rows() -> dict[tuple[str, str], str | None]:
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "coherencehealing")
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


def _store_load(owner: str) -> tuple[Any, list[float]] | None:
    with _TestSession() as db:
        return LazarusSessionStore(db=db).load(owner)


def _run_session(client: TestClient, target: str, updates: int) -> str:
    start = client.post(f"{_BASE}/sessions/start", json={"target": target})
    assert start.status_code == 200, start.text
    sid = str(start.json()["session_id"])
    for _ in range(updates):
        r = client.post(f"{_BASE}/sessions/update", json={"dt": 0.05, "biometric_coherence": 0.9})
        assert r.status_code == 200, r.text
    return sid


class TestStoreRoundTrip:
    def test_save_load_delete(self) -> None:
        engine = CoherenceHealingSimulator()
        session = engine.create_session("longevity", owner="srt_a")
        phases = engine.phases_of("srt_a")
        assert phases is not None
        with _TestSession() as db:
            store = LazarusSessionStore(db=db)
            store.save("srt_a", session, phases)
        restored = _store_load("srt_a")
        assert restored is not None
        got_session, got_phases = restored
        assert got_session.session_id == session.session_id
        assert got_session.target == HealingTarget.LONGEVITY
        assert got_phases == pytest.approx(list(phases))
        with _TestSession() as db:
            assert LazarusSessionStore(db=db).delete("srt_a") is True
        assert _store_load("srt_a") is None

    def test_absent_owner_loads_none(self) -> None:
        assert _store_load("nobody") is None

    def test_started_at_is_reconstructed_from_wall_clock(self) -> None:
        # A session that began 100 s ago (wall clock) must, once reloaded into a
        # fresh process, read a monotonic elapsed of ~100 s — not zero.
        engine = CoherenceHealingSimulator()
        session = engine.create_session("stress_reduction", owner="clk")
        began = time.monotonic()
        session.started_at_wall = time.time() - 100.0
        phases = engine.phases_of("clk")
        assert phases is not None
        with _TestSession() as db:
            LazarusSessionStore(db=db).save("clk", session, phases)
        restored = _store_load("clk")
        assert restored is not None
        reloaded, _ = restored
        elapsed = time.monotonic() - reloaded.started_at
        # The time this test took is added; a second covers a correction of the wall clock.
        assert 99.0 <= elapsed <= 101.0 + time.monotonic() - began


class TestRestartSurvival:
    def test_session_survives_a_restart(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("laz_alice")
        client = _as("laz_alice")
        sid = _run_session(client, "longevity", updates=40)
        pre = _store_load("laz_alice")
        assert pre is not None

        _restart()  # redeploy: only the database remains

        got = _as("laz_alice").get(f"{_BASE}/session").json()
        assert got["active"] is True
        assert got["session_id"] == sid

    def test_phase_vector_round_trips_exactly(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("laz_phase")
        client = _as("laz_phase")
        _run_session(client, "immune_boost", updates=25)
        pre = _store_load("laz_phase")
        assert pre is not None
        _, pre_phases = pre

        _restart()
        # A read hydrates the engine; its live phase vector is the stored one.
        _as("laz_phase").get(f"{_BASE}/session")
        engine = rest_lazarus._get_engine()
        live = engine.phases_of("laz_phase")
        assert live is not None
        assert list(live) == pytest.approx(pre_phases)

    def test_epigenetic_markers_accumulate_and_survive(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("laz_marker")
        client = _as("laz_marker")
        _run_session(client, "cellular_regeneration", updates=60)
        pre = _store_load("laz_marker")
        assert pre is not None
        pre_session, _ = pre
        assert pre_session.epigenetic_markers  # accumulated over the updates

        _restart()
        summary = _as("laz_marker").post(f"{_BASE}/sessions/stop").json()
        assert summary["epigenetic_markers"] == pytest.approx(pre_session.epigenetic_markers)

    def test_update_continues_after_restart(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("laz_cont")
        client = _as("laz_cont")
        _run_session(client, "cognitive_enhancement", updates=10)
        _restart()
        # An update issued against a fresh process still advances the hydrated
        # session rather than reporting "no active session".
        result = (
            _as("laz_cont")
            .post(f"{_BASE}/sessions/update", json={"dt": 0.05, "biometric_coherence": 0.5})
            .json()
        )
        assert "phi" in result
        assert "error" not in result

    def test_stop_deletes_the_row(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("laz_stop")
        client = _as("laz_stop")
        sid = _run_session(client, "emotional_balance", updates=5)
        assert _rows() == {("session", "laz_stop"): "laz_stop"}

        _restart()
        summary = _as("laz_stop").post(f"{_BASE}/sessions/stop").json()
        assert summary["session_id"] == sid
        assert _store_load("laz_stop") is None
        assert _as("laz_stop").get(f"{_BASE}/session").json() == {"active": False}

    def test_update_without_a_session_persists_nothing(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("laz_ghost")
        # No session, nothing stored: update reports no active session and the
        # write-back is skipped rather than persisting an empty row.
        result = (
            _as("laz_ghost")
            .post(f"{_BASE}/sessions/update", json={"dt": 0.05, "biometric_coherence": 0.5})
            .json()
        )
        assert result == {"error": "no active session"}
        assert _rows() == {}


class TestOwnerIsolation:
    def test_one_owner_cannot_see_another_owners_session(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("iso_a")
        _run_session(_as("iso_a"), "longevity", updates=3)
        _restart()
        # B, over a fresh process, has no session of its own and cannot read A's.
        assert _as("iso_b").get(f"{_BASE}/session").json() == {"active": False}

    def test_one_owner_cannot_stop_another_owners_session(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("iso2_a")
        _run_session(_as("iso2_a"), "longevity", updates=3)
        _restart()
        stop = _as("iso2_b").post(f"{_BASE}/sessions/stop").json()
        assert "error" in stop
        # A's row is untouched.
        assert _store_load("iso2_a") is not None

    def test_row_carries_the_owner(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("iso_row")
        _run_session(_as("iso_row"), "wound_healing", updates=2)
        assert _rows() == {("session", "iso_row"): "iso_row"}


class TestCrossTransport:
    def test_refused_updates_leave_the_stored_session_unchanged(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Both transports respect the choice, even on an already connected socket."""
        owner = "xt_choice"
        client = _as(owner)
        sid = _run_session(client, "longevity", updates=0)

        def stored_payload() -> str:
            with _TestSession() as db:
                row = (
                    db.query(GenericStore)
                    .filter_by(engine="coherencehealing", entity_type="session", entity_id=owner)
                    .one()
                )
                return str(row.data_json)

        before = stored_payload()
        reading = {"dt": 0.05, "biometric_coherence": 0.9}
        denied = client.post(f"{_BASE}/sessions/update", json=reading)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        assert stored_payload() == before

        with client.websocket_connect(_ws_url(owner)) as ws:
            ws.send_json({"action": "update", **reading})
            assert ws.receive_json() == {
                "type": "error",
                "code": "privacy_choice_required",
                "purpose": "PUR-BIOMETRIC",
                "reason": "missing_grant",
            }
            assert stored_payload() == before
            grant_biometrics(owner)
            ws.send_json({"action": "update", **reading})
            state = ws.receive_json()
            assert state["type"] == "state"
            assert "phi" in state and "error" not in state

        assert stored_payload() != before
        _restart()
        status = client.get(f"{_BASE}/session").json()
        assert status["session_id"] == sid
        assert status["phi"] == pytest.approx(state["phi"])

    def test_ws_started_session_is_visible_to_rest(self) -> None:
        client = TestClient(_app)
        with client.websocket_connect(_ws_url("xt_ws")) as ws:
            ws.send_json({"action": "start", "target": "immune_boost"})
            started = ws.receive_json()
        assert started["type"] == "started"
        sid = started["session_id"]

        # The session row is durable, so REST finds it even after a restart; in one
        # process both transports also share the same engine.
        got = _as("xt_ws").get(f"{_BASE}/session").json()
        assert got["active"] is True
        assert got["session_id"] == sid

    def test_rest_started_session_is_visible_to_ws(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("xt_rest")
        sid = _run_session(_as("xt_rest"), "longevity", updates=4)
        client = TestClient(_app)
        with client.websocket_connect(_ws_url("xt_rest")) as ws:
            ws.send_json({"action": "status"})
            status = ws.receive_json()
        assert status["type"] == "status"
        assert status["active"] is True
        # And the durable row is still the one REST started.
        loaded = _store_load("xt_rest")
        assert loaded is not None
        assert loaded[0].session_id == sid

    def test_alternating_transports_never_overwrite_each_others_progress(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        """REST and WebSocket updates of one session accumulate instead of overwriting.

        With one engine per transport, REST kept its own live copy after the WebSocket
        hydrated and advanced the session; the next REST update continued from the stale
        copy and its save erased the WebSocket progress.
        """
        grant_biometrics("xt_alt")
        _run_session(_as("xt_alt"), "longevity", updates=1)
        client = TestClient(_app)
        with client.websocket_connect(_ws_url("xt_alt")) as ws:
            for _ in range(30):
                ws.send_json({"action": "update", "dt": 0.05, "biometric_coherence": 0.9})
                assert ws.receive_json()["type"] == "state"
        after_ws = _store_load("xt_alt")
        assert after_ws is not None
        ws_total = sum(after_ws[0].epigenetic_markers.values())
        assert ws_total > 0

        rest = _as("xt_alt").post(
            f"{_BASE}/sessions/update", json={"dt": 0.05, "biometric_coherence": 0.9}
        )
        assert rest.status_code == 200, rest.text
        final = _store_load("xt_alt")
        assert final is not None
        assert sum(final[0].epigenetic_markers.values()) > ws_total


class TestUnknownTarget:
    """An unknown target is refused with the allowed values on both transports."""

    _EXPECTED = "target must be one of: " + ", ".join(member.value for member in HealingTarget)

    def test_simulator_names_the_allowed_targets(self) -> None:
        with pytest.raises(UnknownHealingTargetError) as refused:
            CoherenceHealingSimulator().create_session("bogus", owner="o")
        assert str(refused.value) == self._EXPECTED
        assert isinstance(refused.value, ValueError)

    def test_rest_answers_400_not_500(self) -> None:
        response = _as("bad_target").post(f"{_BASE}/sessions/start", json={"target": "bogus"})
        assert response.status_code == 400
        assert response.json() == {"detail": self._EXPECTED}
        assert _store_load("bad_target") is None

    def test_websocket_reports_the_error_and_stays_open(self) -> None:
        client = TestClient(_app)
        with client.websocket_connect(_ws_url("bad_target_ws")) as ws:
            ws.send_json({"action": "start", "target": "bogus"})
            assert ws.receive_json() == {"type": "error", "msg": self._EXPECTED}
            ws.send_json({"action": "status"})
            assert ws.receive_json() == {"type": "status", "active": False}


class TestConcurrency:
    def test_concurrent_updates_on_one_owner_do_not_corrupt(self, tmp_path: Path) -> None:
        # A file-backed database exercises the real cross-connection upsert path
        # (StaticPool shares one connection; a file does not).
        db_file = tmp_path / "lazarus.db"
        file_engine = create_engine(
            sqlite_url_for_path(db_file), connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(bind=file_engine)
        file_session = sessionmaker(bind=file_engine, autoflush=False, expire_on_commit=False)

        engine = CoherenceHealingSimulator()
        session = engine.create_session("longevity", owner="conc")
        phases = engine.phases_of("conc")
        assert phases is not None

        def _save(_: int) -> None:
            with file_session() as db:
                LazarusSessionStore(db=db).save("conc", session, phases)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_save, range(32)))

        with file_session() as db:
            loaded = LazarusSessionStore(db=db).load("conc")
        assert loaded is not None
        assert loaded[0].session_id == session.session_id
        # Exactly one row despite 32 concurrent writers (upsert, not duplicate insert).
        with file_session() as db:
            count = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "coherencehealing",
                    GenericStore.entity_type == "session",
                    GenericStore.entity_id == "conc",
                )
                .count()
            )
        assert count == 1


class TestHydrationParityAndLegacyFixture:
    """Prove 500-step restart hydration parity and pre-change stored-row compatibility."""

    def test_persisted_session_500_step_parity_across_simulated_restart(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Stepping 250 + restart + 250 via PersistedHealingSessions matches 500 uninterrupted."""
        monkeypatch.setattr(simulator_mod, "_HAS_RUST", False)
        uninterrupted = CoherenceHealingSimulator()
        uninterrupted.create_session("wound_healing", owner="hyd_owner")
        for _ in range(500):
            uninterrupted.update(0.01, 0.8, owner="hyd_owner")
        ref_sess = uninterrupted.session_of("hyd_owner")
        ref_phases = uninterrupted.phases_of("hyd_owner")
        assert ref_sess is not None and ref_phases is not None

        has_set_phases = False
        if importlib.util.find_spec("fluctara_engine") is not None:
            import fluctara_engine

            rust_cls = getattr(fluctara_engine, "RustHealingKuramoto", None)
            has_set_phases = callable(getattr(rust_cls, "set_phases", None))

        modes = [False, True] if has_set_phases else [False]
        for use_rust in modes:
            Base.metadata.drop_all(bind=_test_engine)
            Base.metadata.create_all(bind=_test_engine)
            monkeypatch.setattr(simulator_mod, "_HAS_RUST", use_rust)

            first_proc = CoherenceHealingSimulator()
            with _TestSession() as db:
                PersistedHealingSessions(first_proc, db).start("wound_healing", "hyd_owner")
            for _ in range(250):
                with _TestSession() as db:
                    PersistedHealingSessions(first_proc, db).update(0.01, 0.8, "hyd_owner")

            # Simulate a server restart: discard first_proc and hydrate into second_proc.
            second_proc = CoherenceHealingSimulator()
            for _ in range(250):
                with _TestSession() as db:
                    PersistedHealingSessions(second_proc, db).update(0.01, 0.8, "hyd_owner")

            hyd_sess = second_proc.session_of("hyd_owner")
            hyd_phases = second_proc.phases_of("hyd_owner")
            assert hyd_sess is not None and hyd_phases is not None
            if use_rust:
                assert "hyd_owner" in second_proc._rust_engines
            np.testing.assert_allclose(hyd_phases, ref_phases, rtol=0.0, atol=1e-12)
            assert math.isclose(hyd_sess.phi, ref_sess.phi, rel_tol=0.0, abs_tol=1e-12)
            assert math.isclose(
                hyd_sess.alpha_heal, ref_sess.alpha_heal, rel_tol=0.0, abs_tol=1e-12
            )
            assert hyd_sess.theurgic_mode is ref_sess.theurgic_mode
            assert math.isclose(
                hyd_sess.vibrana_strength, ref_sess.vibrana_strength, rel_tol=0.0, abs_tol=1e-12
            )
            np.testing.assert_allclose(
                [ls.coherence for ls in hyd_sess.layers],
                [ls.coherence for ls in ref_sess.layers],
                rtol=0.0,
                atol=1e-12,
            )

    def test_pre_change_stored_row_fixture_hydrates_and_continues_under_canonical_matrix(
        self,
        grant_biometrics: Callable[[str], None],
    ) -> None:
        """A session row saved under the earlier additive matrix hydrates and steps cleanly."""
        pre_change_phases = [
            0.4123456789012345,
            1.1823456789012345,
            2.054321098765432,
            0.9234567890123456,
            1.7345678901234567,
            2.5123456789012345,
            0.6654321098765432,
            1.443210987654321,
            2.2210987654321097,
            0.8876543210987654,
            1.6654321098765433,
            2.443210987654321,
            0.33210987654321096,
            1.1109876543210987,
            1.8898765432109876,
            2.6687654321098765,
        ]
        legacy_payload = {
            "session_id": "aaaa000000000001",
            "target": "stress_reduction",
            "phi": 0.6412,
            "alpha_heal": 1.51296,
            "theurgic_mode": False,
            "vibrana_strength": 0.74884,
            "adaptation_count": 0,
            "layers": [[0.3206, angle, 0.45648] for angle in pre_change_phases],
            "epigenetic_markers": {
                "telomerase_activation": 0.0128,
                "nf_kb_suppression": 0.0218,
                "bdnf_expression": 0.0102,
                "sirt1_activation": 0.0064,
            },
            "phases": pre_change_phases,
            "started_at_wall": time.time() - 45.0,
        }
        with _TestSession() as db:
            db.add(
                GenericStore(
                    engine="coherencehealing",
                    entity_type="session",
                    entity_id="legacy_owner",
                    user_id="legacy_owner",
                    data_json=json.dumps(legacy_payload),
                )
            )
            db.commit()

        client = _as("legacy_owner")
        status = client.get(f"{_BASE}/session")
        assert status.status_code == 200
        assert status.json()["active"] is True
        assert status.json()["session_id"] == "aaaa000000000001"

        grant_biometrics("legacy_owner")
        step = client.post(
            f"{_BASE}/sessions/update",
            json={"dt": 0.02, "biometric_coherence": 0.7},
        )
        assert step.status_code == 200
        step_body = step.json()
        assert 0.0 <= step_body["phi"] <= 1.0
        assert "error" not in step_body

        stopped = client.post(f"{_BASE}/sessions/stop")
        assert stopped.status_code == 200
        assert stopped.json()["session_id"] == "aaaa000000000001"
        assert stopped.json()["epigenetic_markers"]["telomerase_activation"] > 0.0128
