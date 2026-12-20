# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Resonance-frequency Persistence Tests
"""Restart-survival contract for the learned HRV resonance frequency.

Pins the Tier 4.2 conversion of the breath-pacer resonance frequency onto the
ORM store (engine ``"breath_resonance"``): a user's learned resonance frequency
survives a process restart (simulated by clearing the service's in-memory cache
over the same database), whether it was set explicitly or settled on by a
resonance test; a hydrated frequency retunes a session and a recommendation after
a restart; the row is owner-scoped; and the stored row shape is pinned. Only the
frequency is durable — an in-flight session/test (``time.monotonic`` timing) is
deliberately not stored.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.protocols.breath_pacer_compat import get_breath_pacer_compat_service
from fluctara.protocols.breath_persistence import BreathResonanceStore
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit._rr_series import rhythm

_BASE = "/api/v2/breath-pacer"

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


def _service() -> Any:
    return get_breath_pacer_compat_service()


@pytest.fixture(autouse=True)
def _fresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give each case an isolated journal shared by all worker connections."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    _restart()
    yield
    _restart()
    reset_rights_store()


def _restart() -> None:
    """Drop the service's in-memory caches; the database is the only surviving
    state — a redeploy of the process-global singleton."""
    svc = _service()
    svc._sessions.clear()
    svc._resonance_tests.clear()
    svc._user_resonance_frequencies.clear()
    svc._session_owner.clear()
    svc._test_owner.clear()


def _as(uid: str, *purposes: str) -> TestClient:
    """A client for ``uid`` that first grants each of ``purposes``."""
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    for purpose in purposes:
        granted = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
        assert granted.status_code == 200, granted.text
    return client


_CHOICES = ("PUR-BIOMETRIC", "PUR-PERSONALISE")


def _complete_sweep(client: TestClient, uid: str) -> float:
    """Run a fast sweep for ``uid`` until it completes and return its optimum."""
    test_id = client.post(
        f"{_BASE}/resonance/test/start?user_id={uid}",
        json={"test_duration_per_frequency_seconds": 0.01, "baseline_duration_seconds": 0.01},
    ).json()["test_id"]
    rr = rhythm(60)
    for _ in range(12):
        body = client.post(
            f"{_BASE}/resonance/test/{test_id}/hrv", json={"rr_intervals": rr}
        ).json()
        if body.get("phase") == "complete":
            optimal = body["optimal_frequency"]
            assert optimal is not None
            return float(optimal)
    raise AssertionError("the sweep did not complete")


def _rows() -> dict[tuple[str, str], str | None]:
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "breath_resonance")
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


class TestStoreRoundTrip:
    def test_set_and_get(self) -> None:
        with _TestSession() as db:
            BreathResonanceStore(db=db).set("srt_a", 0.083, "user_entered")
        with _TestSession() as db:
            assert BreathResonanceStore(db=db).get("srt_a") == pytest.approx(0.083)

    def test_absent_owner_gets_none(self) -> None:
        with _TestSession() as db:
            assert BreathResonanceStore(db=db).get("nobody") is None

    def test_foreign_owner_gets_none(self) -> None:
        with _TestSession() as db:
            BreathResonanceStore(db=db).set("owner_a", 0.1, "measured_hrv_sweep")
        with _TestSession() as db:
            assert BreathResonanceStore(db=db).get("owner_b") is None


class TestRestartSurvival:
    def test_explicit_frequency_survives_a_restart(self) -> None:
        client = _as("res_alice")
        r = client.post(f"{_BASE}/resonance/user/res_alice?frequency_hz=0.075")
        assert r.status_code == 200

        _restart()

        got = _as("res_alice").get(f"{_BASE}/resonance/user/res_alice").json()
        assert got["resonance_frequency_hz"] == pytest.approx(0.075)
        assert got["is_default"] is False

    def test_row_carries_the_owner(self) -> None:
        _as("res_row").post(f"{_BASE}/resonance/user/res_row?frequency_hz=0.09")
        assert _rows() == {("resonance", "res_row"): "res_row"}

    def test_resonance_test_result_survives_a_restart(self) -> None:
        client = _as("res_test", *_CHOICES)
        # A test with negligible per-interval durations completes in a handful of
        # HRV updates; each sends a minute of beats, so every tested frequency is
        # measured and the sweep settles on and persists an optimal frequency.
        start = client.post(
            f"{_BASE}/resonance/test/start?user_id=res_test",
            json={
                "test_duration_per_frequency_seconds": 0.01,
                "baseline_duration_seconds": 0.01,
            },
        )
        assert start.status_code == 200
        test_id = start.json()["test_id"]

        rr = rhythm(60)
        optimal: float | None = None
        for _ in range(12):
            body = client.post(
                f"{_BASE}/resonance/test/{test_id}/hrv", json={"rr_intervals": rr}
            ).json()
            if body.get("phase") == "complete":
                optimal = body["optimal_frequency"]
                break
        assert optimal is not None

        _restart()

        got = _as("res_test").get(f"{_BASE}/resonance/user/res_test").json()
        assert got["resonance_frequency_hz"] == pytest.approx(optimal)
        assert got["is_default"] is False

    def test_unmeasured_test_keeps_the_stored_frequency(self) -> None:
        """A sweep whose windows never reach 25 s has no optimum and overwrites nothing."""
        client = _as("res_keep", *_CHOICES)
        client.post(f"{_BASE}/resonance/user/res_keep?frequency_hz=0.075")
        test_id = client.post(
            f"{_BASE}/resonance/test/start?user_id=res_keep",
            json={
                "test_duration_per_frequency_seconds": 0.01,
                "baseline_duration_seconds": 0.01,
            },
        ).json()["test_id"]

        body: dict[str, Any] = {}
        for _ in range(12):
            body = client.post(
                f"{_BASE}/resonance/test/{test_id}/hrv",
                json={"rr_intervals": [800.0, 810.0, 790.0, 805.0, 795.0]},
            ).json()
            if body.get("phase") == "complete":
                break
        assert body["phase"] == "complete"
        assert body["optimal_frequency"] is None

        _restart()

        got = _as("res_keep").get(f"{_BASE}/resonance/user/res_keep").json()
        assert got["resonance_frequency_hz"] == pytest.approx(0.075)

    def test_stored_frequency_retunes_a_recommendation_after_restart(self) -> None:
        client = _as("res_rec")
        client.post(f"{_BASE}/resonance/user/res_rec?frequency_hz=0.06")

        _restart()

        rec = _as("res_rec").get(f"{_BASE}/recommend?goal=calm&user_id=res_rec").json()
        assert rec["user_resonance_applied"] is True


class TestBiometricChoices:
    """A sweep's optimum is derived from heart beats.

    Beats are refused without the biometric choice; the optimum is kept only with both choices
    and dropped when the biometric choice is withdrawn.
    """

    def test_beats_without_the_biometric_choice_are_refused(self) -> None:
        """Without ``PUR-BIOMETRIC`` a step answers 403, is not scored and stores nothing."""
        client = _as("res_refused", "PUR-PERSONALISE")
        test_id = client.post(
            f"{_BASE}/resonance/test/start?user_id=res_refused",
            json={"test_duration_per_frequency_seconds": 0.01, "baseline_duration_seconds": 0.01},
        ).json()["test_id"]
        state_url = f"{_BASE}/resonance/test/{test_id}"
        before = client.get(state_url).json()
        refused = client.post(f"{state_url}/hrv", json={"rr_intervals": rhythm(60)})
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "privacy_choice_required"
        assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
        after = client.get(state_url).json()
        before.pop("elapsed_seconds")
        after.pop("elapsed_seconds")
        assert after == before  # the refused beats were not scored
        assert _rows() == {}

    def test_sweep_without_the_personalisation_choice_keeps_nothing(self) -> None:
        """With only ``PUR-BIOMETRIC`` the sweep runs and its optimum is forgotten."""
        client = _as("res_nochoice", "PUR-BIOMETRIC")
        _complete_sweep(client, "res_nochoice")
        _restart()
        got = _as("res_nochoice").get(f"{_BASE}/resonance/user/res_nochoice").json()
        assert got["is_default"] is True
        assert _rows() == {}

    def test_withdrawing_the_biometric_choice_drops_a_measured_rate(self) -> None:
        client = _as("res_withdraw", *_CHOICES)
        optimal = _complete_sweep(client, "res_withdraw")
        assert client.get(f"{_BASE}/resonance/user/res_withdraw").json()[
            "resonance_frequency_hz"
        ] == pytest.approx(optimal)
        withdrawn = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawn.json() == {"withdrawn": True}
        got = client.get(f"{_BASE}/resonance/user/res_withdraw").json()
        assert got["is_default"] is True
        assert _rows() == {}

    def test_withdrawal_keeps_a_rate_the_user_entered(self) -> None:
        client = _as("res_entered", *_CHOICES)
        client.post(f"{_BASE}/resonance/user/res_entered?frequency_hz=0.075")
        client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        got = client.get(f"{_BASE}/resonance/user/res_entered").json()
        assert got["resonance_frequency_hz"] == pytest.approx(0.075)
        assert got["is_default"] is False

    def test_forget_measured_reads_the_recorded_source(self) -> None:
        with _TestSession() as db:
            store = BreathResonanceStore(db=db)
            store.set("src_measured", 0.1, "measured_hrv_sweep")
            store.set("src_entered", 0.09, "user_entered")
            store._store("resonance", "src_legacy", {"frequency_hz": 0.083}, user_id="src_legacy")
        with _TestSession() as db:
            store = BreathResonanceStore(db=db)
            assert store.forget_measured("src_measured") is True
            assert store.forget_measured("src_entered") is False
            assert store.forget_measured("src_legacy") is True
            assert store.forget_measured("src_absent") is False
            assert store.get("src_entered") == pytest.approx(0.09)
            assert store.get("src_measured") is None


class TestUnstoredWhenNoUser:
    def test_default_read_persists_nothing(self) -> None:
        # A user who never set or learned a frequency reads the default and no row
        # is written for them.
        got = _as("res_none").get(f"{_BASE}/resonance/user/res_none").json()
        assert got["is_default"] is True
        assert _rows() == {}


class TestUnscopedPath:
    """The store defaults to ``None`` — the direct in-process path stays a pure
    in-memory operation, persisting nothing."""

    def test_set_and_get_without_a_store_stay_in_memory(self) -> None:
        svc = _service()
        svc.set_user_resonance_frequency("unscoped", 0.083)
        assert svc.get_user_resonance_frequency("unscoped") == pytest.approx(0.083)
        assert _rows() == {}

    def test_unknown_user_without_a_store_reads_the_default(self) -> None:
        svc = _service()
        assert svc.get_user_resonance_frequency("never-seen") == pytest.approx(0.1)


def _scored_sweep(client: TestClient, user: str | None, *, finish: bool) -> str:
    """Return the public URL of a sweep with at least one measured frequency."""
    url = f"{_BASE}/resonance/test"
    start = client.post(
        f"{url}/start",
        params={"user_id": user} if user else {},
        json={
            "test_duration_per_frequency_seconds": 0.01,
            "baseline_duration_seconds": 0.01,
            "frequencies_to_test": [0.08, 0.1],
        },
    )
    state = f"{url}/{start.json()['test_id']}"
    for _ in range(3 if finish else 2):
        assert client.post(f"{state}/hrv", json={"rr_intervals": rhythm(60)}).status_code == 200
    measured = client.get(state).json()
    assert measured["results_so_far"]["0.08"] > 0
    assert (measured["optimal_frequency"] is not None) is finish
    return state


@pytest.mark.parametrize("finish", [True, False])
@pytest.mark.parametrize("linked", [True, False])
def test_withdrawal_clears_owned_sweep_results_but_keeps_progress(
    finish: bool, linked: bool
) -> None:
    """Withdrawal clears derived readings even for a sweep without a storage target."""
    owner = "sweep-owner"
    alice = _as(owner, *_CHOICES)
    bob = _as("sweep-peer", *_CHOICES)
    state = _scored_sweep(alice, owner if linked else None, finish=finish)
    other = _scored_sweep(bob, None, finish=True)
    before = alice.get(state).json()
    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").status_code == 200
    local = get_breath_pacer_compat_service().get_resonance_test_state(state.split("/")[-1], owner)
    assert local is not None and local["optimal_frequency"] is None
    assert local["results_so_far"] == {"0.08": 0.0, "0.1": 0.0}
    after = alice.get(state).json()
    assert after["results_so_far"] == {"0.08": 0.0, "0.1": 0.0}
    assert after["optimal_frequency"] is None
    for key in ("test_id", "phase", "current_frequency_idx", "current_pattern"):
        assert after[key] == before[key]
    assert bob.get(other).json()["results_so_far"]["0.08"] > 0
    assert alice.get(other).status_code == 404
    assert alice.post(f"{state}/hrv", json={"rr_intervals": rhythm(60)}).status_code == 403
    alice = _as(owner, "PUR-BIOMETRIC")
    assert alice.get(state).json()["optimal_frequency"] is None
    if not finish:
        result = alice.post(f"{state}/hrv", json={"rr_intervals": [1000.0] * 60})
        assert result.json()["phase"] == "complete"
        assert result.json()["optimal_frequency"] is None
    assert alice.get(f"{_BASE}/resonance/user/{owner}").json()["is_default"] is True


@pytest.mark.parametrize("purpose", _CHOICES)
@pytest.mark.parametrize("renew", [True, False])
def test_another_writer_overtakes_sweep_completion(
    monkeypatch: pytest.MonkeyPatch, renew: bool, purpose: str
) -> None:
    """A real decision committed during the final score cannot authorize its publication."""
    from fluctara.privacy.registry import notice_version_for
    from fluctara.privacy.rights import RightsJobStore

    user = "sweep-late"
    client = _as(user, *_CHOICES)
    state = _scored_sweep(client, user, finish=False)
    service = get_breath_pacer_compat_service()
    score = service.update_resonance_test_hrv
    writer = RightsJobStore(get_rights_store().path)

    def interleave(*args: Any, **kwargs: Any) -> dict[str, Any]:
        """Run the real scorer and commit via a second connection before returning."""
        result = score(*args, **kwargs)
        assert result["phase"] == "complete"
        for granted in [False, True] if renew else [False]:
            writer.record_grant(
                user,
                purpose,
                notice_version_for(purpose),
                granted=granted,
                decision_code="test.change",
            )
        return result

    try:
        monkeypatch.setattr(service, "update_resonance_test_hrv", interleave)
        response = client.post(f"{state}/hrv", json={"rr_intervals": rhythm(60)})
    finally:
        writer.close()
    if purpose == "PUR-BIOMETRIC":
        assert response.status_code == 403
        assert response.json()["detail"]["reason"] == ("choice_changed" if renew else "withdrawn")
        assert client.get(state).json()["optimal_frequency"] is None
    else:
        assert response.status_code == 200
        assert response.json()["optimal_frequency"] is not None
    assert client.get("/api/v1/calibration/passport").json() == {"passport": None}
    assert _rows() == {}


def test_a_second_worker_drops_cached_resonance_after_durable_cleanup() -> None:
    """A worker that did not process withdrawal must stop retuning from a stale rate."""
    from fluctara.protocols.breath_pacer_compat import BreathPacerCompatibilityService

    owner = "sweep-cache"
    client = _as(owner, *_CHOICES)
    state = _scored_sweep(client, owner, finish=True)
    other = BreathPacerCompatibilityService()
    with _TestSession() as db:
        stored = BreathResonanceStore(db)
        assert (
            other.get_user_resonance_frequency(owner, stored)
            == client.get(state).json()["optimal_frequency"]
        )
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").status_code == 200
    with _TestSession() as db:
        assert not other.recommend_pattern("focus", owner, BreathResonanceStore(db))[
            "user_resonance_applied"
        ]


@pytest.mark.parametrize("renew", [False, True])
@pytest.mark.parametrize("finish", [False, True])
def test_first_read_after_remote_withdrawal_clears_sweep_scores(renew: bool, finish: bool) -> None:
    """The first GET must discard earlier scores without a local callback or another HRV post."""
    from fluctara.privacy.registry import notice_version_for
    from fluctara.privacy.rights import RightsJobStore

    user = "remote-sweep-reader"
    client = _as(user, *_CHOICES)
    state = _scored_sweep(client, user, finish=finish)
    before = client.get(state).json()
    writer = RightsJobStore(get_rights_store().path)
    try:
        for granted in (False, True) if renew else (False,):
            writer.record_grant(
                user,
                "PUR-BIOMETRIC",
                notice_version_for("PUR-BIOMETRIC"),
                granted=granted,
                decision_code="test.change",
            )
    finally:
        writer.close()

    response = client.get(state)
    assert response.status_code == 200
    after = response.json()
    assert after["results_so_far"] == {"0.08": 0.0, "0.1": 0.0}
    assert after["optimal_frequency"] is None
    for key in ("test_id", "phase", "current_frequency_idx", "current_pattern"):
        assert after[key] == before[key]


def test_remote_regrant_drops_an_open_beat_window() -> None:
    """Two new beats cannot reuse an earlier grant's rhythm, even without a local callback."""
    from fluctara.privacy.registry import notice_version_for
    from fluctara.privacy.rights import RightsJobStore

    user = "remote-renewal"
    client = _as(user, *_CHOICES)
    url = f"{_BASE}/resonance/test"
    start = client.post(
        f"{url}/start",
        json={"baseline_duration_seconds": 0.01, "test_duration_per_frequency_seconds": 3600},
    )
    state = f"{url}/{start.json()['test_id']}"
    for _ in range(2):
        scored = client.post(f"{state}/hrv", json={"rr_intervals": rhythm(60)})
        assert scored.json()["current_coherence"] > 0
    writer = RightsJobStore(get_rights_store().path)
    try:
        for granted in (False, True):
            writer.record_grant(
                user,
                "PUR-BIOMETRIC",
                notice_version_for("PUR-BIOMETRIC"),
                granted=granted,
                decision_code="test.change",
            )
    finally:
        writer.close()
    new = client.post(f"{state}/hrv", json={"rr_intervals": [900, 910]})
    assert new.json()["current_coherence"] == 0
    assert not any(client.get(state).json()["results_so_far"].values())


def test_final_persistence_excludes_a_competing_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    """The decision journal must exclude writers during storage and release them afterward."""
    import sqlite3
    from contextlib import closing

    user = "guarded-sweep"
    client = _as(user, *_CHOICES)
    state = _scored_sweep(client, user, finish=False)
    service = get_breath_pacer_compat_service()
    remember = service.remember_sweep_rate
    path = get_rights_store().path

    def competing_write() -> None:
        """Try to acquire a real independent journal writer without waiting."""
        with closing(sqlite3.connect(path, timeout=0)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.rollback()

    def guarded(*args: Any, **kwargs: Any) -> None:
        """Probe the journal at the point where the measured rate is published."""
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            competing_write()
        remember(*args, **kwargs)

    monkeypatch.setattr(service, "remember_sweep_rate", guarded)
    response = client.post(f"{state}/hrv", json={"rr_intervals": rhythm(60)})
    assert response.status_code == 200
    assert _rows() == {("resonance", user): user}
    competing_write()
