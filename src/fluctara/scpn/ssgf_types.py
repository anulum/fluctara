# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF compiled projection types
"""Describe the actual compiled SSGF log and audio projection without a fallback."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from typing_extensions import TypedDict


class NativeStepLog(TypedDict):
    """Fields emitted by PySSGFEngine.run in bindings/physics.rs."""

    step: int
    r_global: float
    fiedler_value: float
    spectral_gap: float
    u_total: float
    u_total_base_weights: float
    c_micro: float
    gate_open: bool
    refusal: bool
    tcbo_p_h1: float
    tcbo_gate_open: bool
    pgbo_u_norm: float
    pgbo_h_frob: float
    h_rec: float
    w_valid: bool
    eigval_ordered: bool
    c7_symbolic: float
    c8_phase: float
    c10_boundary: float
    active_c7: float
    active_c8: float
    active_c10: float
    l16_lambda7: float
    l16_lambda8: float
    l16_lambda10: float


class SSGFL16Weights(TypedDict):
    """Active cost weights and latest L16 PI outputs from the native engine."""

    apply_l16_weights: bool
    c7: float
    c8: float
    c10: float
    lambda7: float
    lambda8: float
    lambda10: float


class SSGFAudioMapping(TypedDict):
    """Native audio intent: frequencies in Hz, spatial angle in degrees.

    Remaining numerical fields are dimensionless simulation observables. Gate
    flags describe prototype model decisions, not measured biological effects.
    """

    r_global: float
    entrainment_intensity: float
    beat_hz: float
    pulse_hz: float
    spatial_angle_deg: float
    brainwave_band: str
    fiedler_stability: float
    spectral_gap: float
    geometry_density: float
    l16_gate_open: bool
    l16_refusal: bool
    tcbo_p_h1: float
    tcbo_gate_open: bool
    pgbo_u_norm: float
    pgbo_h_frob: float
    high_coherence_mode: bool
    coherence_boost_factor: float


@dataclass
class SSGFStepLog:
    """One thirteen-field projection of a native outer-cycle log.

    Attributes
    ----------
    step : int
        Zero-based native outer-cycle index.
    r_global : float
        Dimensionless coherence, spectral and cost observables. ``u_total`` uses the
        active weights for the step while ``u_total_base_weights`` evaluates the exact
        same step at the fixed base cost weights so weight changes cannot mask cost moves.
    fiedler_value : float
        Dimensionless coherence, spectral and cost observables. ``u_total`` uses the
        active weights for the step while ``u_total_base_weights`` evaluates the exact
        same step at the fixed base cost weights so weight changes cannot mask cost moves.
    spectral_gap : float
        Dimensionless coherence, spectral and cost observables. ``u_total`` uses the
        active weights for the step while ``u_total_base_weights`` evaluates the exact
        same step at the fixed base cost weights so weight changes cannot mask cost moves.
    u_total : float
        Dimensionless coherence, spectral and cost observables. ``u_total`` uses the
        active weights for the step while ``u_total_base_weights`` evaluates the exact
        same step at the fixed base cost weights so weight changes cannot mask cost moves.
    u_total_base_weights : float
        Dimensionless coherence, spectral and cost observables. ``u_total`` uses the
        active weights for the step while ``u_total_base_weights`` evaluates the exact
        same step at the fixed base cost weights so weight changes cannot mask cost moves.
    c_micro : float
        Dimensionless coherence, spectral and cost observables. ``u_total`` uses the
        active weights for the step while ``u_total_base_weights`` evaluates the exact
        same step at the fixed base cost weights so weight changes cannot mask cost moves.
    gate_open : bool
        Prototype model decisions, without a physical-effect qualification.
    refusal : bool
        Prototype model decisions, without a physical-effect qualification.
    tcbo_p_h1 : float
        Dimensionless observer and phase-geometry bridge observables.
    tcbo_gate_open : bool
        Prototype model decisions, without a physical-effect qualification.
    pgbo_u_norm : float
        Dimensionless observer and phase-geometry bridge observables.
    pgbo_h_frob : float
        Dimensionless observer and phase-geometry bridge observables.
    """

    step: int
    r_global: float
    fiedler_value: float
    spectral_gap: float
    u_total: float
    u_total_base_weights: float
    c_micro: float
    gate_open: bool
    refusal: bool
    tcbo_p_h1: float
    tcbo_gate_open: bool
    pgbo_u_norm: float
    pgbo_h_frob: float


class SSGFState(TypedDict):
    """An atomic coherence/count snapshot of one native engine."""

    r_global: float
    step_count: int


class SSGFRun(TypedDict):
    """Outer-cycle logs and audio intent from the same completed advancement."""

    logs: list[SSGFStepLog]
    audio_mapping: SSGFAudioMapping


class NativeSSGFEngine(Protocol):
    """Actual RustSSGFEngine methods consumed by the Python bridge."""

    def run(self, n_outer: int) -> list[NativeStepLog]:
        """Describe the native multi-cycle method.

        Parameters
        ----------
        n_outer : int
            Number of native outer cycles.

        Returns
        -------
        list[NativeStepLog]
            Native fifteen-field logs in execution order.
        """
        ...

    def audio_mapping(self) -> SSGFAudioMapping:
        """Describe the current native audio projection.

        Returns
        -------
        SSGFAudioMapping
            Seventeen native audio intent fields.
        """
        ...

    def r_global(self) -> float:
        """Describe the native coherence read.

        Returns
        -------
        float
            Dimensionless native order parameter.
        """
        ...

    def step_count(self) -> int:
        """Describe the native cumulative cycle count.

        Returns
        -------
        int
            Number of completed outer cycles.
        """
        ...

    def active_cost_weights(self) -> SSGFL16Weights:
        """Describe the active cost weights and latest L16 lambda values.

        Returns
        -------
        SSGFL16Weights
            Current adaptation flag, active C7/C8/C10 weights, and latest lambdas.
        """
        ...

    def set_protected_mask(self, mask: list[bool]) -> None:
        """Configure the canonical n-node protected boundary mask.

        Parameters
        ----------
        mask : list[bool]
            Protected-node flags matching the engine's node count.
        """
