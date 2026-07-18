# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Offline Coherence Audit Tool
"""Tests for the coherence-audit tool's stage selection and Markdown formatting."""

from __future__ import annotations

from pathlib import Path

from tools.offline_coherence_audit import _row, _select_windows, main, render_markdown

from fluctara.replay import Annotation, CoherenceValidationReport, CoherenceWindowResult


def _window(label: str, *, r: float, p: float, above: bool) -> CoherenceWindowResult:
    return CoherenceWindowResult(
        label=label,
        onset_s=10.0,
        n_channels=2,
        n_epochs=24,
        coherence_r=r,
        null_r_mean=0.70,
        null_r_std=0.02,
        surrogate_p=p,
        above_chance=above,
    )


def _report(windows: tuple[CoherenceWindowResult, ...]) -> CoherenceValidationReport:
    return CoherenceValidationReport(
        source="SC4001E0",
        n_channels=2,
        epoch_seconds=5.0,
        n_surrogates=200,
        alpha=0.05,
        windows=windows,
        n_above_chance=sum(w.above_chance for w in windows),
        all_finite=True,
        within_bounds=True,
    )


def test_select_windows_picks_longest_per_stage() -> None:
    annotations = [
        Annotation(0.0, 30.0, "Sleep stage W"),
        Annotation(100.0, 300.0, "Sleep stage W"),  # longest W
        Annotation(500.0, 200.0, "Sleep stage 3"),
        Annotation(800.0, 250.0, "Sleep stage 4"),  # N3 also matches "stage 4"
        Annotation(1200.0, 10.0, "Sleep stage R"),  # too short
    ]
    selected = _select_windows(annotations, ("W", "N3", "REM"), min_duration_s=120.0)
    labels = {annotation.text: annotation for annotation in selected}
    assert set(labels) == {"W", "N3"}  # REM dropped: only a 10 s window
    assert labels["W"].onset_s == 100.0  # the 300 s window won
    assert labels["N3"].onset_s == 800.0  # the 250 s stage-4 window won


def test_render_markdown_marks_above_and_at_chance() -> None:
    report = _report(
        (
            _window("W", r=0.77, p=0.005, above=True),
            _window("N2", r=0.44, p=1.0, above=False),
        )
    )
    out = render_markdown(report)
    assert "above chance: **1/2**" in out
    assert "source: **SC4001E0**" in out
    assert "0.7700" in out and "✅ above chance" in out
    assert "at chance" in out


def test_row_handles_missing_window() -> None:
    report = _report((_window("W", r=0.77, p=0.005, above=True),))
    assert _row("N3", report) == "| `N3` | — | — | — | — |"


def test_main_reports_failure_on_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "nope.edf"
    assert main([str(missing), str(missing)]) == 1
