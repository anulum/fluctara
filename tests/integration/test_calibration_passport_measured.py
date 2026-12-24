# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measured calibration passport anchors
"""Only the server's own measurements write measured_eeg and measured_hrv_sweep."""

from __future__ import annotations

import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.protocols.breath_pacer_compat import get_breath_pacer_compat_service
from fluctara.server import _AUTH_SECRET, create_app
from tests.overtaking_support import renew_elsewhere, withdraw_beside
from tests.unit._rr_series import rhythm

PASSPORT = "/api/v1/calibration/passport"
RESONANCE = "/api/v2/breath-pacer/resonance/test"

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "passport-measured-key")
    reset_rights_store()
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    service = get_breath_pacer_compat_service()
    service._resonance_tests.clear()
    service._test_owner.clear()
    service._user_resonance_frequencies.clear()
    yield
    reset_rights_store()


def _as(user_id: str, *purposes: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    for purpose in purposes:
        granted = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
        assert granted.status_code == 200, granted.text
    return client


def _alpha_eeg(hz: float = 10.4) -> list[float]:
    """8 s at 256 Hz of 1/f background with an alpha rhythm on top."""
    rng = np.random.default_rng(5)
    spectrum = np.fft.rfft(rng.standard_normal(2048))
    freqs = np.fft.rfftfreq(2048, d=1 / 256.0)
    freqs[0] = freqs[1]
    background = 10.0 * np.fft.irfft(spectrum / freqs**0.5, 2048)
    t = np.arange(2048) / 256.0
    return [float(v) for v in background + 1.5 * np.sin(2 * np.pi * hz * t)]


def _sweep(client: TestClient, frequencies: list[float], measure_all: bool = True) -> str:
    """Run a resonance sweep; every rate gets 40 s of 0.1 Hz breathing unless told otherwise."""
    started = client.post(
        f"{RESONANCE}/start",
        json={
            "test_duration_per_frequency_seconds": 0.01,
            "baseline_duration_seconds": 0.01,
            "frequencies_to_test": frequencies,
        },
    )
    test_id = str(started.json()["test_id"])
    stream = rhythm(40 * (len(frequencies) + 1))
    url = f"{RESONANCE}/{test_id}/hrv"
    time.sleep(0.02)
    assert client.post(url, json={"rr_intervals": stream[:40]}).json()["phase"] == "testing"
    for index in range(len(frequencies)):
        time.sleep(0.02)
        if measure_all or index == 0:
            chunk = stream[40 * (index + 1) : 40 * (index + 2)]
        else:
            chunk = [1000.0] * 40  # no variation: this rate measures nothing
        body = client.post(url, json={"rr_intervals": chunk}).json()
    assert body["phase"] == "complete"
    return test_id


def test_an_eeg_alpha_peak_is_recorded_as_measured_eeg() -> None:
    """The server measures the alpha frequency and records it with the recording's address."""
    alice = _as("alice-eeg", "PUR-BIOMETRIC", "PUR-PERSONALISE")
    measured = alice.post(
        f"{PASSPORT}/iaf-from-eeg", json={"signal": _alpha_eeg(), "sample_rate": 256.0}
    )
    assert measured.status_code == 200, measured.text
    iaf = measured.json()["components"]["iaf"]
    assert iaf["provenance"] == "measured_eeg"
    assert abs(iaf["iaf_hz"] - 10.4) < 0.15
    assert iaf["confidence"] is None
    assert iaf["source_record_id"].startswith("eeg.sha256:")
    assert measured.json()["calibrated_anchors"] is False  # the breathing anchor is missing


def test_eeg_without_an_alpha_peak_writes_nothing() -> None:
    """Background alone has no peak above 1/f: 422 and no passport."""
    alice = _as("alice-eeg", "PUR-BIOMETRIC", "PUR-PERSONALISE")
    rng = np.random.default_rng(3)
    noise = [float(v) for v in rng.standard_normal(2048)]
    refused = alice.post(f"{PASSPORT}/iaf-from-eeg", json={"signal": noise, "sample_rate": 256.0})
    assert refused.status_code == 422
    assert alice.get(PASSPORT).json() == {"passport": None}


def test_eeg_measurement_needs_the_biometric_choice() -> None:
    """The recording is biometric, so PUR-BIOMETRIC is required besides PUR-PERSONALISE."""
    bob = _as("bob-eeg", "PUR-PERSONALISE")
    refused = bob.post(
        f"{PASSPORT}/iaf-from-eeg", json={"signal": _alpha_eeg(), "sample_rate": 256.0}
    )
    assert refused.status_code == 403
    assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"


def test_a_fully_measured_sweep_becomes_the_measured_breathing_anchor() -> None:
    """With both measured anchors the passport counts as calibrated."""
    alice = _as("alice-sweep", "PUR-BIOMETRIC", "PUR-PERSONALISE")
    assert (
        alice.post(
            f"{PASSPORT}/iaf-from-eeg", json={"signal": _alpha_eeg(), "sample_rate": 256.0}
        ).status_code
        == 200
    )
    test_id = _sweep(alice, [0.08, 0.1])
    passport = alice.get(PASSPORT).json()["passport"]
    breath = passport["components"]["breath_resonance"]
    assert breath["provenance"] == "measured_hrv_sweep"
    assert breath["source_record_id"] == f"breath.resonance-test:{test_id}"
    assert breath["frequency_hz"] in (0.08, 0.1)
    assert passport["calibrated_anchors"] is True
    assert passport["components"]["iaf"]["provenance"] == "measured_eeg"


def test_a_partly_measured_sweep_or_no_personalisation_leaves_the_passport_alone() -> None:
    """A sweep with an unmeasured rate, or without PUR-PERSONALISE, writes no measured anchor."""
    alice = _as("alice-partial", "PUR-BIOMETRIC", "PUR-PERSONALISE")
    _sweep(alice, [0.08, 0.1], measure_all=False)
    assert alice.get(PASSPORT).json() == {"passport": None}
    erin = _as("erin-biometric-only", "PUR-BIOMETRIC")
    _sweep(erin, [0.08, 0.1])
    assert erin.get(PASSPORT).json() == {"passport": None}


@pytest.mark.parametrize(
    ("user_id", "purposes"),
    [("carol-nochoice", ()), ("dave-personalise-only", ("PUR-PERSONALISE",))],
)
def test_sweep_beats_need_the_biometric_choice(user_id: str, purposes: tuple[str, ...]) -> None:
    """Heart beats are biometric: without PUR-BIOMETRIC a step is refused and nothing is written."""
    client = _as(user_id, *purposes)
    started = client.post(
        f"{RESONANCE}/start",
        json={"test_duration_per_frequency_seconds": 0.01, "baseline_duration_seconds": 0.01},
    )
    refused = client.post(
        f"{RESONANCE}/{started.json()['test_id']}/hrv", json={"rr_intervals": rhythm(40)}
    )
    assert refused.status_code == 403
    assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert client.get(PASSPORT).json() == {"passport": None}


def test_the_measured_optimum_is_only_reported_to_the_test_owner() -> None:
    """Unknown, foreign and unfinished tests have no measured optimum."""
    service = get_breath_pacer_compat_service()
    alice = _as("alice-owner", "PUR-BIOMETRIC", "PUR-PERSONALISE")
    assert service.fully_measured_optimum("missing", "alice-owner") is None
    test_id = _sweep(alice, [0.08, 0.1])
    assert service.fully_measured_optimum(test_id, "someone-else") is None
    assert service.fully_measured_optimum(test_id, "alice-owner") in (0.08, 0.1)
    unfinished = alice.post(
        f"{RESONANCE}/start",
        json={"test_duration_per_frequency_seconds": 60, "frequencies_to_test": [0.08]},
    ).json()["test_id"]
    assert service.fully_measured_optimum(str(unfinished), "alice-owner") is None


def test_withdrawing_the_biometric_choice_removes_the_measured_anchors() -> None:
    """RET-BIOMETRIC deletes on withdrawal: the passport keeps everything except the anchors."""
    alice = _as("alice-withdraw", "PUR-BIOMETRIC", "PUR-PERSONALISE")
    assert (
        alice.post(
            f"{PASSPORT}/iaf-from-eeg", json={"signal": _alpha_eeg(), "sample_rate": 256.0}
        ).status_code
        == 200
    )
    _sweep(alice, [0.08, 0.1])
    before = alice.get(PASSPORT).json()["passport"]
    assert before["calibrated_anchors"] is True
    hearing = {
        "output_device_label": "earbuds",
        "thresholds": [{"ear": "right", "frequency_hz": 2000.0, "threshold_dbfs": -55.0}],
        "measured_at": before["components"]["iaf"]["measured_at"],
    }
    body = {
        "idempotency_key": "keep-hearing",
        "expected_revision": before["revision"],
        "components": {**before["components"], "hearing": hearing},
    }
    assert alice.post(PASSPORT, json=body).status_code == 200
    withdrawn = alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
    assert withdrawn.json() == {"withdrawn": True}
    after = alice.get(PASSPORT).json()["passport"]
    assert after["components"]["iaf"] is None
    assert after["components"]["breath_resonance"] is None
    assert after["components"]["hearing"]["output_device_label"] == "earbuds"
    assert after["calibrated_anchors"] is False
    refused = alice.post(
        f"{PASSPORT}/iaf-from-eeg", json={"signal": _alpha_eeg(), "sample_rate": 256.0}
    )
    assert refused.status_code == 403


@pytest.mark.parametrize("purpose", ["PUR-BIOMETRIC", "PUR-PERSONALISE"])
@pytest.mark.parametrize("renew", [False, True])
def test_decision_during_eeg_detection_prevents_a_late_anchor(
    monkeypatch: pytest.MonkeyPatch, purpose: str, renew: bool
) -> None:
    """A decision committed while the detector runs supersedes the original upload."""
    from fluctara.protocols import iaf

    user = "iaf-in-flight"
    client = _as(user, "PUR-BIOMETRIC", "PUR-PERSONALISE")
    other = _as(user)
    detect = iaf.detect_iaf_from_eeg
    withdrawals: list[Future[Response]] = []

    def interleave(*args: Any, **kwargs: Any) -> iaf.IAFProfile:
        """Finish the actual calculation and withdraw before handing its result back."""
        profile = detect(*args, **kwargs)
        assert profile.source == "eeg_measured"
        path = f"/api/v1/privacy/consent/withdraw/{purpose}"
        if renew:
            renew_elsewhere(user, purpose)
        else:
            withdrawals.append(withdraw_beside(pool, lambda: other.post(path)))
        return profile

    monkeypatch.setattr(iaf, "detect_iaf_from_eeg", interleave)
    with ThreadPoolExecutor(1) as pool:
        response = client.post(
            f"{PASSPORT}/iaf-from-eeg", json={"signal": _alpha_eeg(), "sample_rate": 256.0}
        )
    answers = [reply.result().json() for reply in withdrawals]
    assert answers == ([] if renew else [{"withdrawn": True}])
    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["code"] == "privacy_choice_required"
    assert detail["purpose"] == purpose
    assert detail["reason"] == ("choice_changed" if renew else "withdrawn")
    assert client.get(PASSPORT).json() == {"passport": None}


def test_carrying_a_measured_breath_anchor_needs_a_current_biometric_grant() -> None:
    """A worker may observe a withdrawal before the erasure worker revises the passport."""
    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.privacy.registry import notice_version_for
    from fluctara.privacy.rights import RightsJobStore

    user = "breath-revision"
    client = _as(user, "PUR-BIOMETRIC", "PUR-PERSONALISE")
    _sweep(client, [0.08, 0.1])
    original = client.get(PASSPORT).json()["passport"]
    assert original["components"]["iaf"] is None
    assert original["components"]["breath_resonance"]["provenance"] == "measured_hrv_sweep"
    writer = RightsJobStore(get_rights_store().path)
    try:
        writer.record_grant(
            user,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=False,
            decision_code="test.withdrawal",
        )
    finally:
        writer.close()
    body = {
        "idempotency_key": "carry",
        "expected_revision": original["revision"],
        "components": original["components"],
    }
    response = client.post(PASSPORT, json=body)
    assert response.status_code == 403
    assert response.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert client.get(PASSPORT).json()["passport"] == original


def test_journal_orders_eeg_creation_and_client_revision_with_withdrawal() -> None:
    """An independent writer cannot change consent between final checks and actual SQL."""
    import sqlite3
    from contextlib import closing

    from sqlalchemy import event

    from fluctara.api.v1.privacy import get_rights_store

    client = _as("iaf-journal", "PUR-BIOMETRIC", "PUR-PERSONALISE")
    path = get_rights_store().path
    writes: list[str] = []

    def reserve() -> None:
        """Probe writer ownership without waiting for the transaction under test."""
        with closing(sqlite3.connect(path, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.rollback()

    def observe(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        """Observe both the first insert and the conditional update without replacing either."""
        operation = statement.lstrip().split()[0].upper()
        if operation in {"INSERT", "UPDATE"} and "generic_store" in statement:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                reserve()
            writes.append(operation)

    event.listen(_engine, "before_cursor_execute", observe)
    try:
        measured = client.post(
            f"{PASSPORT}/iaf-from-eeg", json={"signal": _alpha_eeg(), "sample_rate": 256.0}
        )
        assert measured.status_code == 200
        reserve()
        revision = client.post(
            PASSPORT,
            json={
                "idempotency_key": "client.revision",
                "expected_revision": measured.json()["revision"],
                "components": measured.json()["components"],
            },
        )
        assert revision.status_code == 200
        assert revision.json()["revision"] == 2
        reserve()
    finally:
        event.remove(_engine, "before_cursor_execute", observe)
    assert writes == ["INSERT", "UPDATE"]


def test_manual_breath_rate_without_iaf_needs_only_personalisation() -> None:
    """A user-entered breathing preference stays independent of measured HRV."""
    client = _as("manual-rate", "PUR-PERSONALISE")
    manual = {
        "frequency_hz": 0.08,
        "provenance": "user_entered",
        "measured_at": "2026-01-01T00:00:00Z",
    }
    result = client.post(
        PASSPORT,
        json={
            "idempotency_key": "manual.rate",
            "expected_revision": 0,
            "components": {"breath_resonance": manual},
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["components"]["breath_resonance"]["frequency_hz"] == 0.08
    assert result.json()["calibrated_anchors"] is False
