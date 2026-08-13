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

from dataclasses import dataclass
from typing import Any

try:
    from fluctara_engine import RustSSGFEngine

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

_SSGF_LAYER_COUNT = 16


def _require_rust() -> None:
    if not _HAS_RUST:
        raise RuntimeError(
            "fluctara_engine not available. Build with: cd fluctara-rs && maturin develop --release"
        )


@dataclass
class SSGFStepLog:
    step: int
    r_global: float
    fiedler_value: float
    spectral_gap: float
    u_total: float
    c_micro: float
    gate_open: bool
    refusal: bool
    tcbo_p_h1: float
    tcbo_gate_open: bool
    pgbo_u_norm: float
    pgbo_h_frob: float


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
    ):
        _require_rust()
        if n != _SSGF_LAYER_COUNT:
            raise ValueError(f"SSGFBridge requires n={_SSGF_LAYER_COUNT}; received n={n}")
        self._engine = RustSSGFEngine(
            n=n,
            lr_z=lr_z,
            n_micro=n_micro,
            noise_amp=noise_amp,
            pgbo_enabled=pgbo_enabled,
            seed=seed,
        )

    def step(self, n_outer: int = 1) -> list[SSGFStepLog]:
        logs = self._engine.run(n_outer)
        return [
            SSGFStepLog(
                step=log["step"],
                r_global=log["r_global"],
                fiedler_value=log["fiedler_value"],
                spectral_gap=log["spectral_gap"],
                u_total=log["u_total"],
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

    def audio_mapping(self) -> dict[str, Any]:
        result: dict[str, Any] = self._engine.audio_mapping()
        return result

    @property
    def r_global(self) -> float:
        val: float = self._engine.r_global()
        return val

    @property
    def step_count(self) -> int:
        val: int = self._engine.step_count()
        return val
