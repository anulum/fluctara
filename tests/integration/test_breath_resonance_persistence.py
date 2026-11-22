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
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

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
def _fresh() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    _restart()
    yield
    _restart()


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
