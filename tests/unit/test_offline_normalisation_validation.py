# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Offline Normalisation Tool
"""Tests for the normalisation evidence generator's formatting and collection."""

from __future__ import annotations

from pathlib import Path

from tools.offline_normalisation_validation import (
    Entry,
    _collect,
    _row,
    main,
    render_markdown,
)


def _ok(
    name: str, *, source_rate: float, min_weight: float = 0.9, mean_weight: float = 0.95
) -> Entry:
    return Entry(
        name=name,
        source_rate=source_rate,
        n_channels=4,
        target_rate=128.0,
        n_samples=6400,
        min_weight=min_weight,
        mean_weight=mean_weight,
        error=None,
    )


def test_render_markdown_collapses_heterogeneous_rates() -> None:
    entries = [
        _ok("chb01", source_rate=256.0),
        _ok("psg", source_rate=100.0),
        Entry("bad", 0.0, 0, 128.0, 0, 0.0, 0.0, "channel is empty"),
    ]
    out = render_markdown(entries, target_rate=128.0)
    assert "native rates seen: **100 Hz, 256 Hz** → common rate: **128 Hz**" in out
    assert "records normalised: **2/3**" in out
    assert "`chb01` | 256 Hz" in out and "✅" in out
    assert "⚠️ channel is empty" in out


def test_row_marks_bad_weights_as_failure() -> None:
    bad = Entry("weird", 256.0, 2, 128.0, 6400, 1.2, 1.3, None)  # weights out of [0, 1]
    assert _row(bad).endswith("| ❌ |")


def test_collect_finds_edf_and_hea(tmp_path: Path) -> None:
    (tmp_path / "a.edf").write_bytes(b"x")
    (tmp_path / "b.hea").write_bytes(b"x")
    (tmp_path / "c.dat").write_bytes(b"x")
    loose = tmp_path / "d.edf"
    loose.write_bytes(b"x")
    found = _collect([tmp_path, loose])
    names = [p.name for p in found]
    assert names.count("d.edf") == 1
    assert "a.edf" in names and "b.hea" in names
    assert "c.dat" not in names


def test_main_reports_no_records(tmp_path: Path) -> None:
    assert main([str(tmp_path)]) == 1
