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

from fluctara.scpn.bridge import SCPNBridge, SECSnapshot, UPDESnapshot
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
