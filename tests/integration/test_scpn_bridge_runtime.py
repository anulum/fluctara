# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compiled SCPN bridge runtime tests
"""Exercise the public SCPN bridges through the installed compiled engine."""

from __future__ import annotations

import math
from importlib.util import find_spec
from typing import cast

import pytest

import fluctara.scpn.bridge as bridge_module
from fluctara.scpn.bridge import (
    CompiledKuramotoBridge,
    SCPNBridge,
    StochasticSCPNBridge,
    classify_brainwave_band,
)
from fluctara.scpn.kuramoto_compiler import (
    CompiledKuramotoArtifact,
    CompiledKuramotoRefusalError,
    CustomStructuralPrior,
    KuramotoProtocolCompiler,
)

pytestmark = pytest.mark.skipif(
    find_spec("fluctara_engine") is None,
    reason="compiled Rust engine required",
)


def test_brainwave_classifier_maps_a_delta_frequency() -> None:
    assert classify_brainwave_band(3.999) == "delta"


def test_brainwave_classifier_maps_a_theta_frequency() -> None:
    assert classify_brainwave_band(4.0) == "theta"


def test_brainwave_classifier_maps_an_alpha_frequency() -> None:
    assert classify_brainwave_band(8.0) == "alpha"


def test_brainwave_classifier_maps_a_beta_frequency() -> None:
    assert classify_brainwave_band(13.0) == "beta"


def test_brainwave_classifier_maps_a_gamma_frequency() -> None:
    assert classify_brainwave_band(30.0) == "gamma"


def test_brainwave_classifier_rejects_a_negative_frequency() -> None:
    with pytest.raises(ValueError, match="finite and non-negative"):
        classify_brainwave_band(-0.1)


def test_brainwave_classifier_rejects_a_non_finite_frequency() -> None:
    with pytest.raises(ValueError, match="finite and non-negative"):
        classify_brainwave_band(math.inf)


def test_compiled_bridge_accepts_a_reproducible_phase_state() -> None:
    bridge = SCPNBridge(
        dt=0.01,
        field_pressure=0.0,
        noise_amplitude=0.0,
        initial_theta=[0.0] * 16,
    )

    assert bridge.theta == [0.0] * 16
    assert bridge.r_global == pytest.approx(1.0)
    assert bridge.step_count == 0
    assert bridge.audio_mapping() == {
        "entrainment_intensity": pytest.approx(1.0),
        "beat_hz": 10.0,
        "brainwave_band": "alpha",
        "spatial_angle_deg": 0.0,
        "theurgic_mode": True,
    }


def test_compiled_bridge_preserves_cumulative_time_and_step_count() -> None:
    bridge = SCPNBridge(noise_amplitude=0.0, initial_theta=[0.0] * 16)

    first = bridge.step(2)
    second = bridge.step(3)

    assert first.step_count == 2
    assert first.t == pytest.approx(0.02)
    assert second.step_count == 5
    assert second.t == pytest.approx(0.05)
    assert bridge.step_count == 5


def test_compiled_bridge_evaluates_sec_after_real_phase_evolution() -> None:
    bridge = SCPNBridge(noise_amplitude=0.0, initial_theta=[0.0] * 16)
    bridge.step(2)

    sec = bridge.evaluate_sec(dt=0.02)

    assert sec.v >= 0.0
    assert 0.0 <= sec.v_normalised <= 1.0
    assert 0.0 <= sec.r_global <= 1.0
    assert math.isfinite(sec.dv_dt)
    assert 0.0 <= sec.coherence_score <= 1.0


def test_compiled_bridge_audio_mapping_uses_real_phase_evolution() -> None:
    bridge = SCPNBridge(noise_amplitude=0.0, initial_theta=[0.0] * 16)
    bridge.step(1)

    mapping = bridge.audio_mapping()

    assert 0.5 <= mapping["beat_hz"] <= 40.0
    assert mapping["brainwave_band"] in {"delta", "theta", "alpha", "beta", "gamma"}
    assert 0.0 <= mapping["spatial_angle_deg"] < 360.0


def test_compiled_bridge_beat_follows_the_step_across_the_phase_wrap() -> None:
    """A 0.1 rad step from just below 2π to just above 0 is 0.1 rad, not 6.18."""
    bridge = SCPNBridge(noise_amplitude=0.0, initial_theta=[0.0] * 16)
    bridge.step(1)
    bridge._prev_theta = [math.tau - 0.05] * 16
    bridge._theta = [0.05] * 16
    assert bridge.audio_mapping()["beat_hz"] == pytest.approx(1.0)


def test_compiled_bridge_reset_discards_cumulative_state() -> None:
    bridge = SCPNBridge(noise_amplitude=0.0, initial_theta=[0.0] * 16)
    bridge.step(4)

    bridge.reset()

    assert len(bridge.theta) == 16
    assert bridge.step_count == 0
    assert 0.0 <= bridge.r_global <= 1.0
    assert bridge.audio_mapping()["beat_hz"] == 10.0


def test_compiled_bridge_rejects_a_phase_vector_with_the_wrong_dimension() -> None:
    with pytest.raises(ValueError, match="16 finite phase values"):
        SCPNBridge(initial_theta=[0.0] * 15)


def test_compiled_bridge_rejects_a_non_finite_phase() -> None:
    with pytest.raises(ValueError, match="16 finite phase values"):
        SCPNBridge(initial_theta=[0.0] * 15 + [math.nan])


def test_compiled_bridge_rejects_a_non_positive_integration_interval() -> None:
    with pytest.raises(ValueError, match="dt must be finite and greater than zero"):
        SCPNBridge(dt=0.0)


def test_compiled_bridge_rejects_non_finite_field_pressure() -> None:
    with pytest.raises(ValueError, match="field_pressure must be finite"):
        SCPNBridge(field_pressure=math.inf)


def test_compiled_bridge_rejects_negative_noise_amplitude() -> None:
    with pytest.raises(ValueError, match="noise_amplitude must be finite and non-negative"):
        SCPNBridge(noise_amplitude=-0.1)


def test_compiled_bridge_rejects_a_zero_step_count() -> None:
    bridge = SCPNBridge(initial_theta=[0.0] * 16)
    with pytest.raises(ValueError, match="n_steps must be a positive integer"):
        bridge.step(0)


def test_compiled_bridge_rejects_a_boolean_step_count() -> None:
    bridge = SCPNBridge(initial_theta=[0.0] * 16)
    with pytest.raises(ValueError, match="n_steps must be a positive integer"):
        bridge.step(True)


def test_compiled_bridge_rejects_a_non_integer_step_count() -> None:
    bridge = SCPNBridge(initial_theta=[0.0] * 16)
    with pytest.raises(ValueError, match="n_steps must be a positive integer"):
        bridge.step(cast(int, 1.5))


def test_compiled_bridge_rejects_a_non_positive_sec_interval() -> None:
    bridge = SCPNBridge(initial_theta=[0.0] * 16)
    with pytest.raises(ValueError, match="dt must be finite and greater than zero"):
        bridge.evaluate_sec(0.0)


def test_compiled_stochastic_bridge_advances_the_real_engine() -> None:
    bridge = StochasticSCPNBridge(num_oscillators=4, bit_len=32, dt=0.05)
    initial_phases = bridge.theta

    snapshot = bridge.step(2)

    assert snapshot.step_count == 2
    assert bridge.step_count == 2
    assert snapshot.t == pytest.approx(0.1)
    assert len(snapshot.theta) == 4
    assert snapshot.theta != initial_phases
    assert snapshot.r_global == pytest.approx(bridge.r_global)


def test_compiled_stochastic_bridge_rejects_zero_oscillators() -> None:
    with pytest.raises(ValueError, match="num_oscillators must be a positive integer"):
        StochasticSCPNBridge(num_oscillators=0)


def test_compiled_stochastic_bridge_rejects_zero_bit_length() -> None:
    with pytest.raises(ValueError, match="bit_len must be a positive integer"):
        StochasticSCPNBridge(bit_len=0)


def test_compiled_stochastic_bridge_rejects_a_non_positive_interval() -> None:
    with pytest.raises(ValueError, match="dt must be finite and greater than zero"):
        StochasticSCPNBridge(dt=0.0)


def test_compiled_stochastic_bridge_rejects_a_non_positive_step_count() -> None:
    bridge = StochasticSCPNBridge(num_oscillators=4, bit_len=32)
    with pytest.raises(ValueError, match="n_steps must be a positive integer"):
        bridge.step(0)


def test_compiled_kuramoto_bridge_runtime_and_fallback_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify CompiledKuramotoBridge across native Rust, non-16-node SEC, and Python fallback."""
    art = KuramotoProtocolCompiler.compile(dt_s=0.001, seed=2026, noise_sigma=0.2)
    bridge = CompiledKuramotoBridge(art)
    assert bridge.has_rust is True
    assert bridge.backend_name == "rust-compiled-kuramoto-v1"
    assert bridge.artifact == art
    bridge.set_observations([(0, 0.5, math.tau * 10.0, 0.8, 0.005)])
    rust_snap = bridge.step(20)
    assert bridge.step_count == 20
    assert 0.0 <= bridge.r_global <= 1.0
    assert len(bridge.theta) == 16
    assert 0.5 <= bridge.audio_mapping()["beat_hz"] <= 80.0
    sec = bridge.evaluate_sec(0.01)
    assert 0.0 <= sec.coherence_score <= 1.0
    with pytest.raises(CompiledKuramotoRefusalError, match="obs_idx"):
        bridge.set_observations([(99, 0.0, 1.0, 0.5, 0.0)])
    with pytest.raises(ValueError, match="between 1 and 100000"):
        bridge.step(100_001)
    bridge.reset()
    assert bridge.step_count == 0

    # Non-16-node compiled program omits 16-layer SEC evaluator cleanly.
    small_prior = CustomStructuralPrior(
        node_names=("a0", "a1"),
        band_anchors=("alpha", "alpha"),
        prc_kinds=("type_i", "type_ii"),
        weights=((0.0, 0.5), (0.5, 0.0)),
        delays_s=((0.0, 0.0), (0.0, 0.0)),
    )
    small_bridge = CompiledKuramotoBridge(
        KuramotoProtocolCompiler.compile(custom_prior=small_prior)
    )
    with pytest.raises(RuntimeError, match="16-node Rust engine"):
        small_bridge.evaluate_sec(0.01)

    # Pure-Python reference fallback parity when _HAS_RUST is False.
    monkeypatch.setattr(bridge_module, "_HAS_RUST", False)
    py_bridge = CompiledKuramotoBridge(art)
    assert py_bridge.has_rust is False
    assert py_bridge.backend_name == "python-reference-compiled-kuramoto-v1"
    py_bridge.set_observations([(0, 0.5, math.tau * 10.0, 0.8, 0.005)])
    py_snap = py_bridge.step(20)
    assert py_snap["theta"] == pytest.approx(rust_snap["theta"], abs=1.0e-12)
    py_bridge.reset()
    assert py_bridge.step_count == 0

    # Fail-closed guard when _HAS_RUST is True without RustCompiledKuramoto.
    monkeypatch.setattr(bridge_module, "_HAS_RUST", True)
    monkeypatch.setattr(bridge_module, "_RustCompiledKuramoto", None)
    with pytest.raises(RuntimeError, match="RustCompiledKuramoto unavailable"):
        CompiledKuramotoBridge(art)

    bad_art = CompiledKuramotoArtifact(
        payload=dict(art.payload, seed=1),
        program_sha256=art.program_sha256,
        calibrated=False,
        illustrative=True,
    )
    with pytest.raises(CompiledKuramotoRefusalError, match="program_sha256"):
        CompiledKuramotoBridge(bad_art)
