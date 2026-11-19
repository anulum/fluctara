# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for ReferenceCompiledKuramotoV1
"""Verify pure-Python reference solver dynamics, delay history interpolation, and refusals."""

from __future__ import annotations

import math

import pytest

from fluctara.scpn.kuramoto_compiler import (
    CalibrationInput,
    CompiledKuramotoRefusalError,
    CustomStructuralPrior,
    KuramotoProtocolCompiler,
    compute_program_sha256,
)
from fluctara.scpn.kuramoto_reference import ReferenceCompiledKuramotoV1


def test_reference_solver_delay_interpolation_plasticity_and_metastability_wrap() -> None:
    """Exercise zero, sub-step, integer, and multi-step conduction delays plus STDP."""
    custom = CustomStructuralPrior(
        node_names=("n0", "n1", "n2"),
        band_anchors=("alpha", "alpha", "gamma"),
        prc_kinds=("type_i", "type_ii", "type_i"),
        weights=(
            (0.0, 2.5, 1.5),
            (2.5, 0.0, 1.5),
            (1.5, 1.5, 0.0),
        ),
        # Delays cover: 0.0 (zero), 0.001 (k0=0, frac=0.5 at dt=0.002),
        # 0.004 (k0=2, frac=0.0), and 0.005 (k0=2, frac=0.5).
        delays_s=(
            (0.0, 0.0, 0.001),
            (0.004, 0.0, 0.005),
            (0.001, 0.005, 0.0),
        ),
    )
    art = KuramotoProtocolCompiler.compile(
        objective="phase_synchronisation",
        dt_s=0.002,
        noise_sigma=0.15,
        metastability_window=4,
        plasticity_enabled=True,
        plasticity_eta=0.5,
        plasticity_decay=0.1,
        custom_prior=custom,
    )
    payload = dict(art.payload)
    # Mark only one edge plastic so both plastic and non-plastic branches execute,
    # and include a negative-omega stimulus channel to cover signed carrier clamping.
    edges = [dict(e) for e in payload["edges"]]
    edges[0]["plastic"] = False
    payload["edges"] = edges
    stim_channels = [dict(c) for c in payload["stimulus_channels"]]
    stim_channels[0]["omega_rad_s"] = -abs(float(stim_channels[0]["omega_rad_s"]))
    stim_channels[1]["drive"] = 0.0
    payload["stimulus_channels"] = stim_channels
    payload["cluster_indices"] = []
    payload["program_sha256"] = compute_program_sha256(payload)

    ref = ReferenceCompiledKuramotoV1(payload)
    assert ref.snapshot()["metastability"] == 0.0
    assert ref.snapshot()["r_cluster"] == 0.0

    ref.set_observations(
        [
            (0, -0.75, math.tau * 10.0, 0.9, 0.012),
            (1, 0.25, 0.0, 0.0, 0.0),
        ]
    )
    snap = ref.step(10)
    assert snap["step_count"] == 10
    assert snap["active_observations"] == 1
    assert snap["metastability"] >= 0.0
    assert snap["recommended_carrier_omegas"][0] < 0.0

    ref.reset()
    assert ref.snapshot()["step_count"] == 0


def test_reference_solver_cluster_desynchronisation_and_refusal_guards() -> None:
    """Verify cluster desynchronisation and schema/hash/observation refusals."""
    custom = CustomStructuralPrior(
        node_names=("c0", "c1", "c2", "c3"),
        band_anchors=("cluster", "cluster", "cluster", "cluster"),
        prc_kinds=("type_ii", "type_ii", "type_ii", "type_ii"),
        weights=(
            (0.0, 3.0, 3.0, 3.0),
            (3.0, 0.0, 3.0, 3.0),
            (3.0, 3.0, 0.0, 3.0),
            (3.0, 3.0, 3.0, 0.0),
        ),
        delays_s=((0.0,) * 4,) * 4,
    )
    art = KuramotoProtocolCompiler.compile(
        objective="cluster_desynchronisation",
        dt_s=0.002,
        structural_gain=1.0,
        stimulus_drive=1.0,
        stimulus_gain_rad_s=28.0,
        noise_sigma=0.0,
        plasticity_eta=2.5,
        plasticity_decay=0.4,
        custom_prior=custom,
        target_indices=[0, 1, 2, 3],
        cluster_indices=[0, 1, 2, 3],
        calibration=CalibrationInput(cluster_focus_hz=12.0),
    )
    ref = ReferenceCompiledKuramotoV1(art.payload)
    assert ref.snapshot()["r_cluster"] > 0.99
    after = ref.step(800)
    assert after["r_cluster"] < 0.25
    assert after["mean_coupling_k"] < 0.50

    zero_obs = dict(art.payload, observation_channel_count=0, observation_links=[])
    zero_obs["program_sha256"] = compute_program_sha256(zero_obs)
    ref_no_obs = ReferenceCompiledKuramotoV1(zero_obs)
    with pytest.raises(CompiledKuramotoRefusalError, match="observation_channel_count"):
        ref_no_obs.set_observations([(0, 0.0, 1.0, 0.5, 0.0)])
    with pytest.raises(CompiledKuramotoRefusalError, match="n_steps"):
        ref.step(0)
    with pytest.raises(CompiledKuramotoRefusalError, match="schema"):
        ReferenceCompiledKuramotoV1({"schema": "bad"})
    with pytest.raises(CompiledKuramotoRefusalError, match="program_sha256"):
        ReferenceCompiledKuramotoV1(dict(art.payload, seed=777))
