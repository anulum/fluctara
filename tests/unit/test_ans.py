# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ANS
"""Tests for the autonomic nervous system targeting module.

Covers the HRV LF/HF ratio and its zero-HF guard, the parasympathetic
dominance flag, HRV-guided protocol selection across the stress-recovery,
parasympathetic, vagal-tone and balanced branches, goal-driven selection
for every keyword plus the unknown/no-argument fallback, the protocol
table completeness, and a selection timing budget.

The module maps HRV metrics and goals to fixed protocol records; there is
no numerical kernel, so it carries no Rust path.
"""

from __future__ import annotations

import time

from fluctara.protocols.ans import (
    ANSMode,
    ANSProtocol,
    HRVMetrics,
    get_protocol,
    select_protocol,
)
from tests.unit._perf_budget import perf_budget


class TestANS:
    def test_hrv_metrics_lf_hf_ratio(self) -> None:
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=1.0, hf_power=2.0)
        assert m.lf_hf_ratio == 0.5

    def test_hrv_metrics_parasympathetic_dominant(self) -> None:
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=0.3, hf_power=2.0)
        assert m.parasympathetic_dominant is True

    def test_hrv_metrics_not_parasympathetic(self) -> None:
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=2.0, hf_power=1.0)
        assert m.parasympathetic_dominant is False

    def test_hrv_metrics_zero_hf(self) -> None:
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=1.0, hf_power=0.0)
        assert m.lf_hf_ratio > 0

    def test_select_protocol_high_stress(self) -> None:
        hrv = HRVMetrics(rmssd_ms=30, sdnn_ms=40, lf_power=5.0, hf_power=2.0)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.STRESS_RECOVERY

    def test_select_protocol_moderate_stress(self) -> None:
        hrv = HRVMetrics(rmssd_ms=30, sdnn_ms=40, lf_power=3.0, hf_power=1.8)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.PARASYMPATHETIC

    def test_select_protocol_low_rmssd(self) -> None:
        hrv = HRVMetrics(rmssd_ms=15, sdnn_ms=40, lf_power=0.5, hf_power=0.5)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.VAGAL_TONE

    def test_select_protocol_balanced(self) -> None:
        hrv = HRVMetrics(rmssd_ms=45, sdnn_ms=50, lf_power=1.0, hf_power=1.0)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.BALANCED

    def test_select_protocol_by_goal_calm(self) -> None:
        p = select_protocol(goal="calm")
        assert p.mode == ANSMode.PARASYMPATHETIC

    def test_select_protocol_by_goal_focus(self) -> None:
        p = select_protocol(goal="focus")
        assert p.mode == ANSMode.SYMPATHETIC

    def test_select_protocol_by_goal_energy(self) -> None:
        p = select_protocol(goal="energy")
        assert p.mode == ANSMode.SYMPATHETIC

    def test_select_protocol_by_goal_balance(self) -> None:
        p = select_protocol(goal="balance")
        assert p.mode == ANSMode.BALANCED

    def test_select_protocol_by_goal_recovery(self) -> None:
        p = select_protocol(goal="recovery")
        assert p.mode == ANSMode.STRESS_RECOVERY

    def test_select_protocol_by_goal_vagal(self) -> None:
        p = select_protocol(goal="vagal")
        assert p.mode == ANSMode.VAGAL_TONE

    def test_select_protocol_by_goal_relax(self) -> None:
        p = select_protocol(goal="relax")
        assert p.mode == ANSMode.PARASYMPATHETIC

    def test_select_protocol_unknown_goal(self) -> None:
        p = select_protocol(goal="unknown")
        assert p.mode == ANSMode.BALANCED

    def test_select_protocol_no_args(self) -> None:
        p = select_protocol()
        assert p.mode == ANSMode.BALANCED

    def test_get_protocol(self) -> None:
        for mode in ANSMode:
            p = get_protocol(mode)
            assert isinstance(p, ANSProtocol)
            assert p.mode == mode


class TestANSProtocolTable:
    """Every mode resolves to a physically sensible protocol record."""

    def test_all_modes_have_complete_protocols(self) -> None:
        for mode in ANSMode:
            p = get_protocol(mode)
            assert p.primary_hz > 0
            assert p.carrier_hz > 0
            assert p.breathing_rate_bpm > 0
            assert p.duration_min > 0
            assert p.description

    def test_hrv_branch_precedence_over_goal(self) -> None:
        # When HRV is supplied the goal is ignored entirely.
        hrv = HRVMetrics(rmssd_ms=15, sdnn_ms=40, lf_power=0.5, hf_power=0.5)
        assert select_protocol(hrv=hrv, goal="focus").mode == ANSMode.VAGAL_TONE


class TestANSPerformance:
    """Protocol selection sits on the session-start path; keep it cheap."""

    def test_select_protocol_budget(self) -> None:
        hrv = HRVMetrics(rmssd_ms=30, sdnn_ms=40, lf_power=3.0, hf_power=1.5)
        start = time.perf_counter()
        for _ in range(50_000):
            select_protocol(hrv=hrv)
            select_protocol(goal="calm")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(3.0), (
            f"select_protocol too slow: {elapsed:.3f}s for 100k calls"
        )
