# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Evs Engine

from __future__ import annotations

import math
from importlib.util import find_spec
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(
    find_spec("fluctara_engine") is None,
    reason="Rust engine not built",
)


def _make(**kwargs: object) -> Any:
    from fluctara.evs.scorer import EVSScorer

    return EVSScorer(
        sample_rate=256.0,
        window_seconds=1.0,
        update_interval_ms=100,
        **kwargs,
    )


def _alpha_signal(n: Any, sr: float = 256.0, amplitude: float = 30.0) -> Any:
    return [amplitude * math.sin(2 * math.pi * 10.0 * i / sr) for i in range(n)]


def _noise_signal(n: Any) -> Any:
    state = 0xDEAD_BEEF
    result = []
    for _ in range(n):
        state ^= (state << 13) & 0xFFFFFFFFFFFFFFFF
        state ^= state >> 7
        state ^= (state << 17) & 0xFFFFFFFFFFFFFFFF
        result.append((state / (2**64)) * 20.0 - 10.0)
    return result


def test_initial_state() -> None:
    eng = _make()
    assert eng.target_hz is None
    assert not eng.has_baseline
    assert eng.snapshot_count == 0


def test_set_target() -> None:
    eng = _make()
    eng.set_target(10.0)
    assert eng.target_hz == 10.0


def test_baseline_collection() -> None:
    eng = _make()
    eng.start_baseline()
    for v in _alpha_signal(512):
        eng.add_baseline_sample(v)
    bp = eng.finalize_baseline()
    assert bp is not None
    assert eng.has_baseline
    assert bp["alpha"] > bp["delta"]


def test_short_baseline_is_on_the_session_window_scale() -> None:
    """With the default 2 048-sample window, 640 samples read the full window's alpha power."""
    from fluctara.evs.scorer import EVSScorer

    def alpha_of(n: int) -> float | None:
        eng = EVSScorer()
        eng.start_baseline()
        for v in _alpha_signal(n, amplitude=20.0):
            eng.add_baseline_sample(v)
        bp = eng.finalize_baseline()
        return None if bp is None else float(bp["alpha"])

    full, short = alpha_of(2048), alpha_of(640)
    assert full is not None and short is not None
    assert short == pytest.approx(full, rel=0.05)  # formerly 9.5 % of it
    assert alpha_of(200) is None  # under one second


def test_entrained_signal_produces_snapshots() -> None:
    eng = _make()
    eng.start_baseline()
    for v in _alpha_signal(256, amplitude=5.0):
        eng.add_baseline_sample(v)
    eng.finalize_baseline()
    eng.set_target(10.0)

    for v in _alpha_signal(1024, amplitude=50.0):
        eng.add_sample(v)

    assert eng.snapshot_count > 0
    snap = eng.latest_snapshot()
    assert snap is not None
    assert snap["evs_score"] > 0
    assert snap["target_band"] == "alpha"


def test_sample_batch_returns_every_generated_snapshot() -> None:
    eng = _make()
    eng.set_target(10.0)

    snapshots = eng.add_samples(_alpha_signal(512, amplitude=50.0))

    assert snapshots
    assert len(snapshots) == eng.snapshot_count
    assert all(snapshot["target_band"] == "alpha" for snapshot in snapshots)


def test_noise_produces_low_evs() -> None:
    eng = _make()
    eng.start_baseline()
    for v in _alpha_signal(256, amplitude=30.0):
        eng.add_baseline_sample(v)
    eng.finalize_baseline()
    eng.set_target(10.0)

    for v in _noise_signal(1024):
        eng.add_sample(v)

    snap = eng.latest_snapshot()
    if snap is not None:
        assert snap["evs_score"] < 60.0


def test_session_summary() -> None:
    eng = _make()
    eng.start_baseline()
    for v in _alpha_signal(256, amplitude=5.0):
        eng.add_baseline_sample(v)
    eng.finalize_baseline()
    eng.set_target(10.0)

    for v in _alpha_signal(2048, amplitude=50.0):
        eng.add_sample(v)

    summary = eng.session_summary(8.0)
    assert summary["total_duration_s"] == 8.0
    assert summary["total_snapshots"] > 0
    assert summary["verification_grade"] in ("A", "B", "C", "D", "F")


def test_session_summary_empty() -> None:
    eng = _make()
    summary = eng.session_summary(0.0)
    assert summary["verification_grade"] == "F"
    assert summary["total_snapshots"] == 0


def test_history() -> None:
    eng = _make()
    eng.start_baseline()
    for v in _alpha_signal(256, amplitude=5.0):
        eng.add_baseline_sample(v)
    eng.finalize_baseline()
    eng.set_target(10.0)

    for v in _alpha_signal(4096, amplitude=50.0):
        eng.add_sample(v)

    total = eng.snapshot_count
    if total > 2:
        hist = eng.history(2)
        assert len(hist) == 2


def test_reset() -> None:
    eng = _make()
    eng.set_target(10.0)
    eng.reset()
    assert eng.target_hz is None
    assert not eng.has_baseline
    assert eng.snapshot_count == 0


def test_artifact_count() -> None:
    eng = _make()
    eng.set_target(10.0)
    # Signal with peak-to-peak > 150 uV
    signal = [0.0] * 256
    signal[0] = -200.0
    signal[1] = 200.0
    for v in signal:
        eng.add_sample(v)
    assert eng.artifact_count > 0 or eng.snapshot_count == 0


def test_band_powers_in_snapshot() -> None:
    eng = _make()
    eng.start_baseline()
    for v in _alpha_signal(256, amplitude=5.0):
        eng.add_baseline_sample(v)
    eng.finalize_baseline()
    eng.set_target(10.0)

    for v in _alpha_signal(1024, amplitude=50.0):
        eng.add_sample(v)

    snap = eng.latest_snapshot()
    if snap is not None:
        bp = snap["band_powers"]
        assert "delta" in bp
        assert "alpha" in bp
        total = sum(bp.values())
        assert abs(total - 1.0) < 0.01


def test_baseline_during_add_sample() -> None:
    eng = _make()
    eng.set_target(10.0)
    eng.start_baseline()
    result = eng.add_sample(1.0)
    assert result is None
