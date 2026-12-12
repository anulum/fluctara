# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Derived state after closed-loop consent withdrawal
"""Verify local and mirrored withdrawal with actual controller adjustments."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg_frame
from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import get_coordinator, get_demo_coordinator, reset_coordinators
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

BASE = 8.0


def adapt(loop: ClosedLoopCoordinator) -> tuple[int, float]:
    """Produce and acknowledge a real frequency change from synthetic signals."""
    loop.configure(
        bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController(), base_frequency=BASE
    )
    assert loop.status()["has_bio"]
    loop.start()
    event = loop.on_data(
        {"hr_rr_ms": simulated_rr_interval(0.1, 1), "eeg_channels": [synthetic_eeg_frame(1)]}
    )
    assert event is not None
    generation = loop.command_generation
    target = float(event["action"].split(":")[1])
    assert target != BASE
    assert loop.record_command_ack(generation, target) == (True, generation)
    assert loop.status()["frequency_adjustment_count"] == 1
    return generation, target


def assert_cleared(loop: ClosedLoopCoordinator, *, running: bool = False) -> None:
    """Check the observable state without inspecting internal buffers."""
    status = loop.status()
    assert status["running"] is running
    assert status["target_frequency"] == BASE
    assert status["frequency_adjustment_count"] == status["adaptation_count"] == 0
    assert loop.history() == []
    assert loop.last_acknowledged_generation is None
    assert loop.last_acknowledged_target_hz is None


@pytest.mark.parametrize("first", ["status", "target", "generation", "stop", "restart", "ack"])
def test_mirror_withdrawal_clears_commands(tmp_path: Path, first: str) -> None:
    """The first operation after deletion must not reveal or republish a prior adjustment."""
    path = tmp_path / "mirror.db"
    with (
        closing(ClosedLoopStateMirror(path)) as local,
        closing(ClosedLoopStateMirror(path)) as remote,
    ):
        loop = ClosedLoopCoordinator()
        loop.attach_state_mirror(local, "owner")
        generation, target = adapt(loop)
        assert remote.delete("owner")
        if first == "target":
            assert loop.last_acknowledged_target_hz is None
        elif first == "generation":
            assert loop.last_acknowledged_generation is None
        elif first == "stop":
            loop.stop()
        elif first == "restart":
            loop.start()
        elif first == "ack":
            assert not loop.record_command_ack(generation, target)[0]
        assert_cleared(loop, running=first == "restart")
        assert not loop.record_command_ack(generation, target)[0]
        loop.stop()
        assert_cleared(loop)


def test_ordinary_stop_preserves_command_history() -> None:
    """Stopping without withdrawal keeps the adjustment and the acknowledgement."""
    loop = ClosedLoopCoordinator()
    generation, target = adapt(loop)
    loop.stop()
    assert loop.status()["target_frequency"] == target
    assert loop.status()["frequency_adjustment_count"] == 1
    assert len(loop.history()) == 1
    assert loop.last_acknowledged_generation == generation
    assert loop.last_acknowledged_target_hz == target
    assert not loop.record_command_ack(generation, target)[0]


def test_http_withdrawal_clears_held_reference(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Withdrawing through the API clears existing references only for the affected loop."""
    monkeypatch.delenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", raising=False)
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    reset_coordinators()
    try:
        grant = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        )
        assert grant.status_code == 200
        held = get_coordinator("test_user")
        generation, target = adapt(held)
        peer = get_coordinator("separate-account")
        demo = get_demo_coordinator("test_user")
        adapt(peer)
        adapt(demo)
        assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
            "withdrawn": True
        }
        assert_cleared(held)
        assert not held.record_command_ack(generation, target)[0]
        assert get_coordinator("test_user") is not held
        for other in (peer, demo):
            assert other.is_running
            assert other.last_acknowledged_target_hz == target
            assert len(other.history()) == 1
    finally:
        reset_coordinators()
        reset_rights_store()


def test_old_worker_cannot_restore_state_after_another_worker_restarts(tmp_path: Path) -> None:
    """A worker missing both withdrawal and restart cannot serve the old acknowledgement."""
    path = tmp_path / "restart.db"
    with (
        closing(ClosedLoopStateMirror(path)) as local,
        closing(ClosedLoopStateMirror(path)) as remote,
    ):
        old = ClosedLoopCoordinator()
        old.attach_state_mirror(local, "owner")
        generation, target = adapt(old)
        assert remote.delete("owner")
        fresh = ClosedLoopCoordinator(base_frequency=BASE)
        fresh.attach_state_mirror(remote, "owner")
        fresh.start()
        assert old.last_acknowledged_target_hz is None
        assert not old.record_command_ack(generation, target)[0]
        old.start()
        assert_cleared(old, running=True)
        assert fresh.history() == []


def test_fresh_configuration_after_withdrawal_can_adapt_again(tmp_path: Path) -> None:
    """A fresh configuration starts with empty history and a new command generation."""
    with closing(ClosedLoopStateMirror(tmp_path / "configure.db")) as mirror:
        loop = ClosedLoopCoordinator()
        loop.attach_state_mirror(mirror, "owner")
        previous, _ = adapt(loop)
        assert mirror.delete("owner")
        current, target = adapt(loop)
        assert current > previous
        assert not loop.record_command_ack(previous, target)[0]
        assert loop.is_running
        assert len(loop.history()) == 1
        assert loop.last_acknowledged_target_hz == target
        loop.stop()
        assert loop.last_acknowledged_target_hz == target
        assert len(loop.history()) == 1
