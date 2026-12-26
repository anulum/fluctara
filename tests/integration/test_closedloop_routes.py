# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Closedloop Routes

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.biometrics.processing import _HAS_RUST
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import reset_coordinators, set_coordinator
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture
def isolated_rights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store, so the biometric choice is exactly what a test records."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _grant_biometric(account: str) -> None:
    get_rights_store().record_grant(
        account,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _fresh_client(account: str = "test") -> TestClient:
    reset_coordinators()
    set_coordinator(account, ClosedLoopCoordinator())
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(account, _AUTH_SECRET)}"
    return c


def test_every_surface_uses_the_accounts_own_coordinator() -> None:
    # One account's loop is one instance across REST, the socket and its orchestrator, and it
    # is never another account's.
    from fluctara.closedloop.provider import get_coordinator
    from fluctara.sessions.registry import orchestrator_for, reset

    reset_coordinators()
    reset()
    mine = get_coordinator("account-a")
    assert get_coordinator("account-a") is mine
    assert get_coordinator("account-b") is not mine
    assert orchestrator_for("account-a")._coordinator is mine


def test_one_accounts_loop_is_invisible_to_another() -> None:
    """Starting and stopping a loop touches only the caller's own state."""
    from fluctara.closedloop.provider import get_coordinator

    reset_coordinators()
    alice = TestClient(create_app())
    alice.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    mallory = TestClient(create_app())
    mallory.headers["Authorization"] = f"Bearer {create_token('mallory', _AUTH_SECRET)}"

    get_coordinator("alice").start()
    assert alice.get("/api/v1/closedloop/status").json()["running"] is True
    assert mallory.get("/api/v1/closedloop/status").json()["running"] is False

    mallory.post("/api/v1/closedloop/stop")
    assert alice.get("/api/v1/closedloop/status").json()["running"] is True


@pytest.mark.skipif(
    not _HAS_RUST,
    reason="closedloop /start wires into the Rust biometrics engine; without a "
    "compiled extension the route returns its by-design 503 (asserted by the "
    "companion test_post_start_returns_503_without_rust), so the 200 success "
    "path only exists in a Rust build.",
)
def test_post_start_succeeds_with_rust() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/start")
    assert r.status_code == 200
    assert r.json()["status"] == "started"


def test_post_start_returns_503_without_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    # A no-Rust deployment: the biometrics engines /start wires into the
    # coordinator cannot construct, so the route surfaces the real 503 its
    # own ``except RuntimeError`` guard raises rather than crashing.
    monkeypatch.setattr("fluctara.biometrics.processing._HAS_RUST", False)
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/start")
    assert r.status_code == 503
    assert r.json()["detail"] == "Rust engine not available"


def test_get_status() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/closedloop/status")
    assert r.status_code == 200
    assert "running" in r.json()


def test_get_history_empty() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/closedloop/history")
    assert r.status_code == 200
    assert r.json()["events"] == []


def test_safety_flight_export_is_stored_for_the_caller_only(isolated_rights: None) -> None:
    """A sealed flight export is stored for the caller and hidden from another account."""
    from fluctara.safety.flight_recorder import canonical_flight_entry_hash

    prev = bytes(32)
    digest = canonical_flight_entry_hash(40.0, 1, 6, 0.0, 1.0, 1.0, prev)
    entry = {
        "ts_ms": 40.0,
        "state": 1,
        "reason": 6,
        "optical_scale": 0.0,
        "audio_scale": 1.0,
        "haptic_scale": 1.0,
        "prev_hash": prev.hex(),
        "entry_hash": digest.hex(),
    }
    bundle = {
        "schema": "fluctara.safety-flight-record.v1",
        "entries": [entry],
        "window_anchor_hash": digest.hex(),
        "head_hash": digest.hex(),
        "chain_anchor_hash": prev.hex(),
    }
    _grant_biometric("flight-owner")
    client = _fresh_client("flight-owner")
    other = TestClient(create_app())
    other.headers["Authorization"] = f"Bearer {create_token('someone-else', _AUTH_SECRET)}"
    assert client.get("/api/v1/closedloop/safety-flight").json() == {"stored": 0}
    stored = client.post("/api/v1/closedloop/safety-flight", json=bundle)
    assert stored.status_code == 200
    assert stored.json() == {"stored": 1}
    assert client.get("/api/v1/closedloop/safety-flight").json() == {"stored": 1}
    assert other.get("/api/v1/closedloop/safety-flight").json() == {"stored": 0}
    refused = client.post(
        "/api/v1/closedloop/safety-flight", json={"schema": "nope", "entries": []}
    )
    assert refused.status_code == 422
    null_stamp = {
        "schema": bundle["schema"],
        "entries": [{**entry, "ts_ms": None}],
        "window_anchor_hash": bundle["window_anchor_hash"],
        "head_hash": bundle["head_hash"],
        "chain_anchor_hash": bundle["chain_anchor_hash"],
    }
    typed = client.post("/api/v1/closedloop/safety-flight", json=null_stamp)
    assert typed.status_code == 400


def test_two_workers_share_a_flight_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_rights: None
) -> None:
    """Two apps on one counter database see one flight export."""
    from fluctara.safety.flight_recorder import (
        canonical_flight_entry_hash,
        forget_safety_flight_records,
    )

    monkeypatch.setenv("FLUCTARA_SHARED_COUNTERS_DB_PATH", str(tmp_path / "counters.sqlite"))
    prev = bytes(32)
    digest = canonical_flight_entry_hash(40.0, 1, 6, 0.0, 1.0, 1.0, prev)
    entry = {
        "ts_ms": 40.0,
        "state": 1,
        "reason": 6,
        "optical_scale": 0.0,
        "audio_scale": 1.0,
        "haptic_scale": 1.0,
        "prev_hash": prev.hex(),
        "entry_hash": digest.hex(),
    }
    bundle = {
        "schema": "fluctara.safety-flight-record.v1",
        "entries": [entry],
        "window_anchor_hash": digest.hex(),
        "head_hash": digest.hex(),
        "chain_anchor_hash": prev.hex(),
    }
    _grant_biometric("flight-owner")
    first = _fresh_client("flight-owner")
    second = _fresh_client("flight-owner")
    stored = first.post("/api/v1/closedloop/safety-flight", json=bundle)
    assert stored.status_code == 200
    assert second.get("/api/v1/closedloop/safety-flight").json() == {"stored": 1}
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    retention = Session(create_engine("sqlite://"))
    assert forget_safety_flight_records("flight-owner", retention) == 1
    assert first.get("/api/v1/closedloop/safety-flight").json() == {"stored": 0}
    assert second.get("/api/v1/closedloop/safety-flight").json() == {"stored": 0}


def test_post_stop() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/stop")
    assert r.status_code == 200
    assert r.json()["status"] == "stopped"


def test_status_reports_frequency_adjustments_from_shared_coordinator() -> None:
    coordinator = ClosedLoopCoordinator(base_frequency=10.0)
    reset_coordinators()
    set_coordinator("test", coordinator)
    client = TestClient(create_app())
    token = create_token("test", _AUTH_SECRET)
    client.headers["Authorization"] = f"Bearer {token}"

    class LoopEngine:
        def evaluate_rules(self, metrics: object, elapsed: object) -> list[dict[str, object]]:
            return [
                {
                    "rule_name": "increase-frequency",
                    "param_index": 0,
                    "adjustment": 2.75,
                    "confidence": 0.91,
                }
            ]

    coordinator.configure(loop_engine=LoopEngine())
    coordinator.start()
    coordinator.on_data({"eeg_channels": [[0.1]]})

    response = client.get("/api/v1/closedloop/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["target_frequency"] == 12.75
    assert payload["frequency_adjustment_count"] == 1


def test_safety_flight_export_needs_the_biometric_choice(isolated_rights: None) -> None:
    """No choice, or a withdrawn one, refuses the export with the shared 403 and stores nothing.

    A client seals its flight ring when its session tears down, which can follow a withdrawal;
    the export is biometric data under ``RET-BIOMETRIC``, so it must not be kept then.
    """
    from fluctara.safety.flight_recorder import canonical_flight_entry_hash

    first_hash = canonical_flight_entry_hash(0.0, 1, 6, 0.0, 1.0, 1.0, bytes(32))
    bundle = {
        "schema": "fluctara.safety-flight-record.v1",
        "entries": [
            {
                "ts_ms": 0.0,
                "state": 1,
                "reason": 6,
                "optical_scale": 0.0,
                "audio_scale": 1.0,
                "haptic_scale": 1.0,
                "prev_hash": bytes(32).hex(),
                "entry_hash": first_hash.hex(),
            }
        ],
        "window_anchor_hash": first_hash.hex(),
        "head_hash": first_hash.hex(),
    }
    client = _fresh_client("flight-consent")

    refused = client.post("/api/v1/closedloop/safety-flight", json=bundle)
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "privacy_choice_required"
    assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert client.get("/api/v1/closedloop/safety-flight").json() == {"stored": 0}

    _grant_biometric("flight-consent")
    assert client.post("/api/v1/closedloop/safety-flight", json=bundle).json() == {"stored": 1}

    get_rights_store().record_grant(
        "flight-consent",
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=False,
        decision_code="user.withdrawal",
    )
    after = client.post("/api/v1/closedloop/safety-flight", json=bundle)
    assert after.status_code == 403
    assert after.json()["detail"]["reason"] == "withdrawn"
    assert client.get("/api/v1/closedloop/safety-flight").json() == {"stored": 1}


def test_withdrawal_then_upload_keeps_no_export(isolated_rights: None) -> None:
    """The real withdrawal deletes the export, and a later upload (a teardown seal) stores none.

    A client seals its flight ring when its session tears down, which can follow the
    withdrawal; that upload must be refused, so the account holds no export afterwards.
    """
    from fluctara.safety.flight_recorder import canonical_flight_entry_hash

    first_hash = canonical_flight_entry_hash(0.0, 1, 6, 0.0, 1.0, 1.0, bytes(32))
    bundle = {
        "schema": "fluctara.safety-flight-record.v1",
        "entries": [
            {
                "ts_ms": 0.0,
                "state": 1,
                "reason": 6,
                "optical_scale": 0.0,
                "audio_scale": 1.0,
                "haptic_scale": 1.0,
                "prev_hash": bytes(32).hex(),
                "entry_hash": first_hash.hex(),
            }
        ],
        "window_anchor_hash": first_hash.hex(),
        "head_hash": first_hash.hex(),
    }
    client = _fresh_client("flight-withdrawal")
    granted = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert granted.status_code == 200
    assert client.post("/api/v1/closedloop/safety-flight", json=bundle).json() == {"stored": 1}

    withdrawn = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
    assert withdrawn.json() == {"withdrawn": True}
    assert client.get("/api/v1/closedloop/safety-flight").json() == {"stored": 0}

    teardown = client.post("/api/v1/closedloop/safety-flight", json=bundle)
    assert teardown.status_code == 403
    assert teardown.json()["detail"]["code"] == "privacy_choice_required"
    assert client.get("/api/v1/closedloop/safety-flight").json() == {"stored": 0}
