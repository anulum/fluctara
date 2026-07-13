# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS Scorer
"""Entrainment Verification Score (EVS) scorer — thin wrapper around the Rust EVSScorer.

Baseline capture, per-sample streaming scoring, snapshots/history and the
session summary all run in Rust; this class only marshals types.
"""

from __future__ import annotations

from typing import Any

try:
    from fluctara_engine import RustEVSScorer  # noqa: F401 — Rust-backend availability probe

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


def _require_rust(name: str) -> None:
    if not _HAS_RUST:
        raise RuntimeError(f"{name} requires the compiled Rust extension")


class EVSScorer:
    def __init__(
        self,
        sample_rate: float = 256.0,
        window_seconds: float = 5.0,
        update_interval_ms: int = 500,
    ):
        _require_rust("EVSScorer")
        self._engine = RustEVSScorer(
            sample_rate=sample_rate,
            window_seconds=window_seconds,
            update_interval_ms=update_interval_ms,
        )

    def set_target(self, hz: float) -> None:
        self._engine.set_target(hz)

    @property
    def target_hz(self) -> float | None:
        result: float | None = self._engine.target_hz
        return result

    def start_baseline(self) -> None:
        self._engine.start_baseline()

    def add_baseline_sample(self, voltage: float) -> None:
        self._engine.add_baseline_sample(voltage)

    def finalize_baseline(self) -> dict[str, Any] | None:
        result: dict[str, Any] | None = self._engine.finalize_baseline()
        return result

    @property
    def has_baseline(self) -> bool:
        result: bool = self._engine.has_baseline
        return result

    def add_sample(self, voltage: float) -> dict[str, Any] | None:
        result: dict[str, Any] | None = self._engine.add_sample(voltage)
        return result

    def add_samples(self, voltages: list[float]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = self._engine.add_samples(voltages)
        return result

    def latest_snapshot(self) -> dict[str, Any] | None:
        result: dict[str, Any] | None = self._engine.latest_snapshot()
        return result

    def history(self, n: int = 50) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = self._engine.history(n)
        return result

    @property
    def snapshot_count(self) -> int:
        result: int = self._engine.snapshot_count
        return result

    @property
    def artifact_count(self) -> int:
        result: int = self._engine.artifact_count
        return result

    def session_summary(self, duration_s: float) -> dict[str, Any]:
        result: dict[str, Any] = self._engine.session_summary(duration_s)
        return result

    def reset(self) -> None:
        self._engine.reset()
