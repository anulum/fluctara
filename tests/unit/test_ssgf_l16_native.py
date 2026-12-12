# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native SSGF and L16 bounds/stability tests
"""Regression tests for RustSSGFEngine and RustL16Controller bounds and NaN handling."""

from __future__ import annotations

import math

import fluctara_engine
import pytest


def test_ssgf_supports_more_than_16_oscillators_and_rejects_invalid_configs() -> None:
    """RustSSGFEngine handles n > 16 and n == 1 safely, and rejects n == 0 or NaN."""

    n = 20
    engine = fluctara_engine.RustSSGFEngine(
        omega=[1.0] * n,
        k=[0.05] * (n * n),
        n=n,
        n_micro=3,
        seed=42,
    )
    logs = engine.run(3)
    assert len(logs) == 3
    assert all(math.isfinite(row["r_global"]) and math.isfinite(row["h_rec"]) for row in logs)

    # n == 1 must not self-lock PLV to 1.0 and open the gate.
    eng1 = fluctara_engine.RustSSGFEngine(omega=[1.0], k=[0.0], n=1, pgbo_enabled=False)
    step1 = eng1.outer_step()
    assert step1["gate_open"] is False

    with pytest.raises(ValueError, match="n must be >= 1"):
        fluctara_engine.RustSSGFEngine(omega=[], k=[], n=0)
    with pytest.raises(ValueError, match="finite"):
        fluctara_engine.RustSSGFEngine(omega=[float("nan")], k=[0.0], n=1)


def test_l16_controller_rejects_invalid_windows_and_survives_nan_steps() -> None:
    """RustL16Controller validates windows at construction and never poisons on NaN."""

    with pytest.raises(ValueError, match="plv_window"):
        fluctara_engine.RustL16Controller(plv_window=0)
    with pytest.raises(ValueError, match="h_rec_window"):
        fluctara_engine.RustL16Controller(h_rec_window=1)
    with pytest.raises(ValueError, match="plv_threshold"):
        fluctara_engine.RustL16Controller(plv_threshold=float("nan"))

    ctrl = fluctara_engine.RustL16Controller(n=4, plv_threshold=0.6, plv_window=5, h_rec_window=3)
    bad = ctrl.step([0.1, 0.2, 0.3, 0.4], 0.8, float("nan"), float("nan"), 0.1, 0.1, 0.8, 0.0, 0.01)
    assert math.isfinite(bad["lambda7"])
    assert math.isfinite(bad["avg_plv"])
    assert math.isfinite(bad["h_rec"])

    good = ctrl.step([0.1, 0.2, 0.3, 0.4], 0.8, 0.85, 1.0, 0.1, 0.1, 0.8, 0.0, 0.01)
    assert math.isfinite(good["lambda7"]) and good["lambda7"] > 0.0
    assert good["gate_open"] is True

    # Non-finite phase entries must fail closed with a bounded penalty rather than scoring zero.
    clean_ctrl = fluctara_engine.RustL16Controller(
        n=4, plv_threshold=0.6, plv_window=5, h_rec_window=3
    )
    finite_step = clean_ctrl.step([0.1, 0.2, 0.3, 0.4], 1.0, 0.85, 1.0, 0.1, 0.1, 0.72, 0.0, 0.01)
    nan_step = clean_ctrl.step(
        [float("nan"), float("inf"), 0.3, 0.4], 1.0, 0.85, 1.0, 0.1, 0.1, 0.72, 0.0, 0.01
    )
    assert math.isfinite(nan_step["h_rec"])
    assert finite_step["h_rec"] == pytest.approx(0.0)
    assert nan_step["h_rec"] == pytest.approx(2.0)
