# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from typing import Any

try:
    from fluctara_engine import RustEVSEngine

    HAS_RUST = True
except ImportError:
    HAS_RUST = False


def _require_rust(name: str) -> None:
    if not HAS_RUST:
        raise RuntimeError(f"{name} requires the compiled Rust extension")


class EVSEngine:
    def __init__(
        self,
        sample_rate: float = 256.0,
        window_seconds: float = 5.0,
        update_interval_ms: int = 500,
    ):
        _require_rust("EVSEngine")
        self._engine = RustEVSEngine(
            sample_rate=sample_rate,
            window_seconds=window_seconds,
            update_interval_ms=update_interval_ms,
        )

    def set_target(self, hz: float) -> None:
        self._engine.set_target(hz)

    @property
    def target_hz(self) -> float | None:
        return self._engine.target_hz

    def start_baseline(self) -> None:
        self._engine.start_baseline()

    def add_baseline_sample(self, voltage: float) -> None:
        self._engine.add_baseline_sample(voltage)

    def finalize_baseline(self) -> dict[str, Any] | None:
        return self._engine.finalize_baseline()

    @property
    def has_baseline(self) -> bool:
        return self._engine.has_baseline

    def add_sample(self, voltage: float) -> dict[str, Any] | None:
        return self._engine.add_sample(voltage)

    def add_samples(self, voltages: list[float]) -> list[dict[str, Any]]:
        return self._engine.add_samples(voltages)

    def latest_snapshot(self) -> dict[str, Any] | None:
        return self._engine.latest_snapshot()

    def history(self, n: int = 50) -> list[dict[str, Any]]:
        return self._engine.history(n)

    @property
    def snapshot_count(self) -> int:
        return self._engine.snapshot_count

    @property
    def artifact_count(self) -> int:
        return self._engine.artifact_count

    def session_summary(self, duration_s: float) -> dict[str, Any]:
        return self._engine.session_summary(duration_s)

    def reset(self) -> None:
        self._engine.reset()
