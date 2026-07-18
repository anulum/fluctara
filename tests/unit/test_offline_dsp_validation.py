# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Offline DSP Validation Tool
"""Tests for the evidence generator's formatting and file collection."""

from __future__ import annotations

from pathlib import Path

from tools.offline_dsp_validation import Entry, _collect, _validate_file, render_markdown

from fluctara.replay import DspValidationReport


def _report(*, all_finite: bool = True, within_bounds: bool = True) -> DspValidationReport:
    return DspValidationReport(
        source="rec",
        n_windows=10,
        window_size=256,
        sample_rate=256.0,
        reference_label="FP1-F7",
        phi_labels=("FP1-F7", "F7-T7"),
        band_power_means={"delta": 5.0, "theta": 2.0, "alpha": 1.0, "beta": 0.5, "gamma": 0.3},
        peak_frequency_mean_hz=3.8,
        peak_frequency_min_hz=1.0,
        peak_frequency_max_hz=36.0,
        artifact_rate=0.4,
        phi_mean=0.27,
        phi_min=0.1,
        phi_max=0.55,
        all_finite=all_finite,
        within_bounds=within_bounds,
    )


def test_render_markdown_summarises_pass_and_fail() -> None:
    entries = [
        Entry("a.edf", _report(), None),
        Entry("b.edf", _report(within_bounds=False), None),
        Entry("c.edf", None, "boom"),
    ]
    out = render_markdown(entries, window_size=256, max_windows=200)
    assert "passing sanity: **1/3**" in out
    assert "window size: **256**" in out
    assert "`a.edf`" in out and "delta" in out and "✅" in out
    assert "❌" in out  # b.edf failed sanity
    assert "⚠️ boom" in out  # c.edf error row


def test_render_markdown_all_windows_label() -> None:
    out = render_markdown([Entry("a.edf", _report(), None)], window_size=128, max_windows=None)
    assert "windows per file: **all**" in out


def test_collect_finds_edf_in_dir_and_direct_file(tmp_path: Path) -> None:
    (tmp_path / "one.edf").write_bytes(b"x")
    (tmp_path / "two.edf").write_bytes(b"x")
    (tmp_path / "note.txt").write_bytes(b"x")
    loose = tmp_path / "three.edf"
    loose.write_bytes(b"x")
    found = _collect([tmp_path, loose, tmp_path / "note.txt"])
    names = [p.name for p in found]
    assert names.count("three.edf") == 1  # direct file
    assert "one.edf" in names and "two.edf" in names
    assert "note.txt" not in names


def test_validate_file_reports_error_for_bad_edf(tmp_path: Path) -> None:
    bad = tmp_path / "bad.edf"
    bad.write_bytes(b"too short")
    entry = _validate_file(bad, window_size=256, max_windows=None)
    assert entry.report is None
    assert entry.error is not None
