# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ssgf
"""SSGF Geometry Bridge — stochastic geometry engine wrapper.

Wraps the Rust SSGFEngine (via fluctara_engine PyO3 module) into a
stateful bridge with audio-parameter mapping.
"""

from __future__ import annotations

from threading import RLock
from typing import TYPE_CHECKING

from pydantic import ValidationError

from fluctara.scpn.ssgf_contract import (
    MAX_SESSION_STEPS,
    SSGF_LAYERS,
    SSGFInitParameters,
    SSGFRefusal,
    SSGFStepParameters,
    SSGFUnavailable,
)
from fluctara.scpn.ssgf_types import (
    NativeSSGFEngine,
    NativeStepLog,
    SSGFAudioMapping,
    SSGFL16Weights,
    SSGFRun,
    SSGFState,
)
from fluctara.scpn.ssgf_types import SSGFStepLog as SSGFStepLog

if TYPE_CHECKING:
    from fluctara_engine import RustSSGFEngine
else:
    try:
        from fluctara_engine import RustSSGFEngine
    except ImportError:
        RustSSGFEngine = None

_HAS_RUST = RustSSGFEngine is not None


def _require_rust() -> None:
    """Require the actual extension; report its absence as typed unavailability."""
    if not _HAS_RUST:
        raise SSGFUnavailable()


class SSGFBridge:
    """Stateful bridge for the canonical 16-layer SSGF geometry engine."""

    def __init__(
        self,
        n: int = 16,
        lr_z: float = 0.01,
        n_micro: int = 10,
        noise_amp: float = 0.02,
        pgbo_enabled: bool = True,
        seed: int = 42,
        apply_l16_weights: bool = False,
    ) -> None:
        """Create a canonical native engine after validating the whole configuration.

        Parameters
        ----------
        n : int
            Canonical layer count, exactly 16.
        lr_z : float
            Finite learning rate and noise amplitude, each from 0 to 1.
        n_micro : int
            Euler-Maruyama iterations per outer cycle, from 1 to 100.
        noise_amp : float
            Finite learning rate and noise amplitude, each from 0 to 1.
        pgbo_enabled : bool
            Enable the native phase-geometry bridge operator.
        seed : int
            Unsigned 64-bit deterministic seed.
        apply_l16_weights : bool
            Apply bounded L16 PI outputs ``(lambda7, lambda8, lambda10)`` to active
            ``c7/c8/c10`` cost weights. Defaults to ``False`` for bit-exact fixed weights.

        Raises
        ------
        SSGFRefusal
            Initialisation parameters violate the documented contract.

        Notes
        -----
        ``SSGFUnavailable`` — The compiled engine is not installed.
        """
        try:
            SSGFInitParameters.model_validate(
                {
                    "n": n,
                    "lr_z": lr_z,
                    "n_micro": n_micro,
                    "noise_amp": noise_amp,
                    "pgbo_enabled": pgbo_enabled,
                    "seed": seed,
                    "apply_l16_weights": apply_l16_weights,
                }
            )
        except ValidationError:
            raise SSGFRefusal("invalid_init") from None
        _require_rust()
        self._lock = RLock()
        self._engine: NativeSSGFEngine = RustSSGFEngine(
            n=n,
            lr_z=lr_z,
            n_micro=n_micro,
            noise_amp=noise_amp,
            pgbo_enabled=pgbo_enabled,
            seed=seed,
            apply_l16_weights=apply_l16_weights,
        )

    def step(self, n_outer: int = 1) -> list[SSGFStepLog]:
        """Advance atomically, refusing invalid or excessive work before mutation.

        Parameters
        ----------
        n_outer : int
            Number of outer cycles, from 1 to 100, within 200 cumulative cycles.

        Returns
        -------
        list[SSGFStepLog]
            Thirteen-field projections in native execution order (including
            ``u_total_base_weights`` alongside ``u_total``).

        Raises
        ------
        SSGFRefusal
            Invalid work count or insufficient remaining session allowance.
        """
        try:
            SSGFStepParameters.model_validate({"n_outer": n_outer})
        except ValidationError:
            raise SSGFRefusal("invalid_step") from None
        with self._lock:
            if self._engine.step_count() + n_outer > MAX_SESSION_STEPS:
                raise SSGFRefusal("session_limit")
            return self._project(self._engine.run(n_outer))

    @staticmethod
    def _project(logs: list[NativeStepLog]) -> list[SSGFStepLog]:
        """Project native outer-cycle logs including fixed base-weight objective parity."""
        return [
            SSGFStepLog(
                step=log["step"],
                r_global=log["r_global"],
                fiedler_value=log["fiedler_value"],
                spectral_gap=log["spectral_gap"],
                u_total=log["u_total"],
                u_total_base_weights=log["u_total_base_weights"],
                c_micro=log["c_micro"],
                gate_open=log["gate_open"],
                refusal=log["refusal"],
                tcbo_p_h1=log["tcbo_p_h1"],
                tcbo_gate_open=log["tcbo_gate_open"],
                pgbo_u_norm=log["pgbo_u_norm"],
                pgbo_h_frob=log["pgbo_h_frob"],
            )
            for log in logs
        ]

    def audio_mapping(self) -> SSGFAudioMapping:
        """Return the seventeen-field native audio intent, without unit conversion.

        Returns
        -------
        SSGFAudioMapping
            Native intent with Hz frequencies, degree angle and model observables.
        """
        with self._lock:
            return self._engine.audio_mapping()

    def advance(self, n_outer: int = 1) -> SSGFRun:
        """Return step logs and audio intent from one atomic advancement.

        Parameters
        ----------
        n_outer : int
            Requested outer cycles, subject to the same limits as ``step``.

        Returns
        -------
        SSGFRun
            Logs and audio intent belonging to the same completed step count.

        Notes
        -----
        ``SSGFRefusal`` — The request exceeds the work or cumulative session limits.
        """
        with self._lock:
            return {"logs": self.step(n_outer), "audio_mapping": self.audio_mapping()}

    def state(self) -> SSGFState:
        """Return coherence and count from the same native engine snapshot.

        Returns
        -------
        SSGFState
            Dimensionless coherence and the cumulative number of completed cycles.
        """
        with self._lock:
            return {"r_global": self._engine.r_global(), "step_count": self._engine.step_count()}

    def active_weights(self) -> SSGFL16Weights:
        """Return active bounded C7/C8/C10 cost weights and latest L16 PI lambdas.

        Returns
        -------
        SSGFL16Weights
            Adaptation flag, active weights, and latest ``(lambda7, lambda8, lambda10)``.
        """
        with self._lock:
            return self._engine.active_cost_weights()

    def set_protected_mask(self, mask: list[bool]) -> None:
        """Configure the canonical 16-node protected boundary mask for C10 evaluation.

        Parameters
        ----------
        mask : list[bool]
            Exactly 16 booleans marking protected nodes.

        Raises
        ------
        SSGFRefusal
            If ``mask`` is not a list of 16 booleans.
        """
        if len(mask) != SSGF_LAYERS or not all(isinstance(flag, bool) for flag in mask):
            raise SSGFRefusal("invalid_init")
        with self._lock:
            self._engine.set_protected_mask(list(mask))

    @property
    def r_global(self) -> float:
        """Return dimensionless native coherence in the interval [0, 1]."""
        return self.state()["r_global"]

    @property
    def step_count(self) -> int:
        """Return the cumulative number of completed outer cycles."""
        return self.state()["step_count"]
