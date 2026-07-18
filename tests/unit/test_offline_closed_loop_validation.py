# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Offline Closed-Loop Tool
"""Tests for the closed-loop evidence generator's formatting and collection."""

from __future__ import annotations

from pathlib import Path

from tools.offline_closed_loop_validation import Entry, _collect, _row, main, render_markdown

from fluctara.replay.closed_loop import ClosedLoopValidationReport


def _report(
    *, in_band: bool = True, tracks: bool = True, within_budget: bool = True
) -> ClosedLoopValidationReport:
    return ClosedLoopValidationReport(
        source="chb01",
        n_channels=2,
        control_rate_hz=128.0,
        window_size=256,
        n_windows=40,
        n_adjustments=40,
        n_protocol_switches=0,
        coherence_mean=0.765,
        beat_min_hz=5.0,
        beat_max_hz=17.0,
        in_band=in_band,
        coherence_beat_correlation=0.60,
        tracks_coherence=tracks,
        mean_latency_ms=0.5,
        p95_latency_ms=1.06,
        latency_within_budget=within_budget,
        steps=(),
    )


def test_render_markdown_pass_and_fail() -> None:
    entries = [
        Entry("chb01", _report(), None),
        Entry("bad_latency", _report(within_budget=False), None),
        Entry("broken", None, "recording is shorter than one control window"),
    ]
    out = render_markdown(entries, control_rate_hz=128.0, budget_ms=50.0)
    assert "records healthy: **1/3**" in out
    assert "control rate: **128 Hz**" in out
    assert "`chb01` | 40 | 0.765" in out and "+0.60" in out and "✅" in out
    assert "❌" in out
    assert "⚠️ recording is shorter" in out


def test_row_flags_out_of_band() -> None:
    assert _row(Entry("x", _report(in_band=False), None)).endswith("| ❌ |")


def test_collect_finds_edf(tmp_path: Path) -> None:
    (tmp_path / "a.edf").write_bytes(b"x")
    (tmp_path / "b.hea").write_bytes(b"x")
    loose = tmp_path / "c.edf"
    loose.write_bytes(b"x")
    names = [p.name for p in _collect([tmp_path, loose])]
    assert names.count("c.edf") == 1
    assert "a.edf" in names
    assert "b.hea" not in names


def test_main_reports_no_records(tmp_path: Path) -> None:
    assert main([str(tmp_path)]) == 1
