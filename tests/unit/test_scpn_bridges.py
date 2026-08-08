# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Bridges
"""Unit tests for SCPN and SSGF Python bridges."""

from __future__ import annotations

import pytest

import fluctara.scpn.bridge as bridge_module
from fluctara.scpn.bridge import SCPNBridge, SECSnapshot, StochasticSCPNBridge, UPDESnapshot
from fluctara.scpn.ssgf import SSGFBridge, SSGFStepLog


def test_upde_snapshot_fields() -> None:
    snap = UPDESnapshot(theta=[0.0] * 16, t=1.0, r_global=0.5, step_count=10)
    assert len(snap.theta) == 16
    assert snap.t == 1.0
    assert snap.r_global == 0.5
    assert snap.step_count == 10


def test_sec_snapshot_fields() -> None:
    snap = SECSnapshot(v=1.0, v_normalised=0.5, r_global=0.8, dv_dt=-0.1, coherence_score=0.7)
    assert snap.v == 1.0
    assert snap.coherence_score == 0.7


def test_ssgf_step_log_fields() -> None:
    log = SSGFStepLog(
        step=1,
        r_global=0.5,
        fiedler_value=0.1,
        spectral_gap=0.3,
        u_total=2.0,
        c_micro=0.8,
        gate_open=False,
        refusal=False,
        tcbo_p_h1=0.6,
        tcbo_gate_open=False,
        pgbo_u_norm=0.1,
        pgbo_h_frob=0.05,
    )
    assert log.step == 1
    assert log.fiedler_value == 0.1
    assert not log.gate_open


def test_scpn_bridge_requires_rust() -> None:
    try:
        from fluctara_engine import RustUPDEStepper  # noqa: F401 — Rust availability probe

        pytest.skip("Rust module available")
    except ImportError:
        pass
    with pytest.raises(RuntimeError, match="fluctara_engine not available"):
        SCPNBridge()


def test_ssgf_bridge_requires_rust() -> None:
    try:
        from fluctara_engine import RustSSGFEngine  # noqa: F401 — Rust availability probe

        pytest.skip("Rust module available")
    except ImportError:
        pass
    with pytest.raises(RuntimeError, match="fluctara_engine not available"):
        SSGFBridge()


class _FakeStepper:
    def __init__(self, dt: float, field_pressure: float, noise_amplitude: float) -> None:
        self.dt = dt

    @staticmethod
    def random_state() -> dict[str, object]:
        return {"theta": [0.0] * 16, "t": 0.0, "r_global": 0.25, "step_count": 0}

    def run(self, theta: list[float], n_steps: int) -> dict[str, object]:
        return {
            "theta": [value + 0.1 * n_steps for value in theta],
            "t": self.dt * n_steps,
            "r_global": 0.75,
            "step_count": n_steps,
        }


class _FakeSEC:
    def evaluate(
        self, theta: list[float], previous: list[float] | None, dt: float
    ) -> dict[str, float]:
        assert len(theta) == 16
        assert previous is not None
        return {
            "v": 2.0,
            "v_normalised": 0.2,
            "r_global": 0.75,
            "dv_dt": -0.1 / dt,
            "coherence_score": 0.8,
        }


class _FakeL16:
    pass


class _FakeStochastic:
    def __init__(self, num_oscillators: int, bit_len: int, dt: float) -> None:
        self.phases = [0.0] * num_oscillators

    def step(self) -> None:
        self.phases = [phase + 0.1 for phase in self.phases]


@pytest.fixture
def fake_rust_bridge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge_module, "_HAS_RUST", True)
    monkeypatch.setattr(bridge_module, "RustUPDEStepper", _FakeStepper, raising=False)
    monkeypatch.setattr(bridge_module, "RustSECFunctional", _FakeSEC, raising=False)
    monkeypatch.setattr(bridge_module, "RustL16Controller", _FakeL16, raising=False)
    monkeypatch.setattr(bridge_module, "RustStochasticSCPN", _FakeStochastic, raising=False)


def test_scpn_bridge_lifecycle_and_sec(fake_rust_bridge: None) -> None:
    bridge = SCPNBridge(dt=0.02, field_pressure=0.2, noise_amplitude=0.0)
    assert bridge.theta == [0.0] * 16
    assert bridge.r_global == 0.25
    assert bridge.step_count == 0

    snapshot = bridge.step(3)
    assert snapshot.step_count == 3
    assert snapshot.t == pytest.approx(0.06)
    assert snapshot.r_global == 0.75

    sec = bridge.evaluate_sec(dt=0.02)
    assert sec.coherence_score == 0.8
    assert sec.dv_dt == -5.0

    bridge.reset()
    assert bridge.step_count == 0
    assert bridge.r_global == 0.25


@pytest.mark.parametrize(
    ("phase_delta", "expected_band"),
    [(0.1, "delta"), (0.5, "theta"), (1.0, "alpha"), (2.0, "beta"), (4.0, "gamma")],
)
def test_scpn_audio_mapping_covers_brainwave_bands(
    fake_rust_bridge: None,
    phase_delta: float,
    expected_band: str,
) -> None:
    bridge = SCPNBridge()
    bridge._theta = [0.0, phase_delta, 0.0, 0.0, 0.0, 0.0, 7.0]
    bridge._prev_theta = [0.0] * 7
    bridge._r_global = 0.96
    mapping = bridge.audio_mapping()
    assert mapping["brainwave_band"] == expected_band
    assert mapping["theurgic_mode"] is True
    assert 0.0 <= mapping["spatial_angle_deg"] < 360.0


def test_scpn_audio_mapping_defaults_for_short_state(fake_rust_bridge: None) -> None:
    bridge = SCPNBridge()
    bridge._theta = []
    bridge._prev_theta = None
    mapping = bridge.audio_mapping()
    assert mapping["beat_hz"] == 10.0
    assert mapping["brainwave_band"] == "alpha"
    assert mapping["spatial_angle_deg"] == 0.0


def test_stochastic_scpn_bridge_steps_and_empty_order_parameter(fake_rust_bridge: None) -> None:
    bridge = StochasticSCPNBridge(num_oscillators=4, bit_len=32, dt=0.05)
    assert bridge.step_count == 0
    assert bridge.r_global == pytest.approx(1.0)
    snapshot = bridge.step(2)
    assert snapshot.step_count == 2
    assert snapshot.t == pytest.approx(0.1)
    assert len(snapshot.theta) == 4

    bridge._engine.phases = []
    assert bridge.theta == []
    assert bridge.r_global == 0.0
