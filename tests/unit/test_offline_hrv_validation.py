# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Offline HRV Validation Tool
"""Tests for the HRV evidence generator's formatting and record collection."""

from __future__ import annotations

from pathlib import Path

from tools.offline_hrv_validation import Entry, _collect, _validate_file, render_markdown

from fluctara.replay import HrvValidationReport


def _report(*, all_finite: bool = True, within_bounds: bool = True) -> HrvValidationReport:
    return HrvValidationReport(
        source="04015",
        signal_label="ECG1",
        n_beats=177,
        sample_rate=250.0,
        mean_hr_bpm=88.7,
        rmssd_ms=237.4,
        sdnn_ms=198.6,
        hf_power=1119.08,
        lf_hf_ratio=1.68,
        all_finite=all_finite,
        within_bounds=within_bounds,
    )


def test_render_markdown_pass_and_fail() -> None:
    entries = [
        Entry("04015", _report(), None),
        Entry("04043", _report(within_bounds=False), None),
        Entry("bad", None, "only 3 beats detected; need at least 20"),
    ]
    out = render_markdown(entries, max_samples=30000)
    assert "passing sanity: **1/3**" in out
    assert "samples per record: **30000**" in out
    assert "`04015`" in out and "88.7" in out and "✅" in out
    assert "❌" in out
    assert "⚠️ only 3 beats" in out


def test_render_markdown_all_samples_label() -> None:
    out = render_markdown([Entry("04015", _report(), None)], max_samples=None)
    assert "samples per record: **all**" in out


def test_collect_finds_hea(tmp_path: Path) -> None:
    (tmp_path / "a.hea").write_bytes(b"x")
    (tmp_path / "a.dat").write_bytes(b"x")
    loose = tmp_path / "b.hea"
    loose.write_bytes(b"x")
    found = _collect([tmp_path, loose])
    names = [p.name for p in found]
    assert names.count("b.hea") == 1
    assert "a.hea" in names
    assert "a.dat" not in names


def test_validate_file_reports_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.hea"
    bad.write_text("# only a comment\n")
    entry = _validate_file(bad, max_samples=None)
    assert entry.report is None
    assert entry.error is not None
