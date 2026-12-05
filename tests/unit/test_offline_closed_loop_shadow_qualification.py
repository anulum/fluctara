# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline shadow qualification generator tests
"""Exercise the shadow qualification generator through its real command line."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from tools.offline_closed_loop_shadow_qualification import (
    Entry,
    _collect,
    _row,
    main,
    render_markdown,
)

from fluctara.replay.shadow_qualification import LIMITATIONS, InjectedFault, ShadowExpectation
from tests.unit._edf_fixture import write_edf

_FS = 256


def _edf(path: Path, *, seconds: float = 8.0) -> Path:
    """Write a two-channel recording whose phase relation drifts."""
    n_records = int(seconds)
    time = np.arange(_FS * n_records) / _FS
    channels = [30.0 * np.sin(2 * np.pi * f * time + 0.2 * i) for i, f in enumerate((10.0, 10.5))]
    return write_edf(path, channels, [_FS, _FS], n_records)


def test_a_failed_record_is_reported_rather_than_dropped() -> None:
    """A record that cannot be qualified still appears, with its reason."""
    row = _row(Entry("broken", None, "recording is shorter than one control window"))
    assert row.startswith("| `broken` |")
    assert "⚠️ recording is shorter than one control window" in row


def test_the_report_states_its_bounds_and_its_limitations() -> None:
    """A reader cannot see the verdict without the bounds and the caveats."""
    expectation = ShadowExpectation(max_delta_hz=1.5, latency_budget_ms=80.0, max_jitter_ms=20.0)
    markdown = render_markdown([], expectation=expectation)

    assert "≤ 1.5 Hz" in markdown
    assert "≤ 80 ms" in markdown
    assert "≤ 20 ms" in markdown
    assert "records qualified: **0/0**" in markdown
    assert "## Limitations" in markdown
    for limitation in LIMITATIONS:
        assert limitation in markdown


def test_collect_finds_recordings_in_files_and_directories(tmp_path: Path) -> None:
    """Directories expand, non-recordings are ignored, duplicates collapse."""
    first = _edf(tmp_path / "a.edf")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")

    assert _collect([tmp_path]) == [first]
    assert _collect([first, first]) == [first]
    assert _collect([tmp_path / "notes.txt"]) == []


def test_the_command_line_qualifies_a_recording_and_writes_the_report(tmp_path: Path) -> None:
    """The generator runs end to end and produces a qualified verdict."""
    _edf(tmp_path / "clean.edf")
    output = tmp_path / "report.md"

    assert main([str(tmp_path), "--output", str(output)]) == 0

    markdown = output.read_text(encoding="utf-8")
    assert "records qualified: **1/1**" in markdown
    assert "| `clean` |" in markdown
    assert "✅" in markdown


def test_an_injected_fault_shows_up_as_a_held_admission(tmp_path: Path) -> None:
    """The injection flag reaches the run, and the held frame is reported."""
    _edf(tmp_path / "faulty.edf")
    output = tmp_path / "faulty.md"

    assert (
        main(
            [
                str(tmp_path),
                "--inject",
                InjectedFault.ARTEFACT.value,
                "--output",
                str(output),
            ]
        )
        == 0
    )

    markdown = output.read_text(encoding="utf-8")
    # admit/hold/off column carries a non-zero hold count.
    assert "/1/0" in markdown


def test_no_recordings_is_an_error_not_an_empty_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty input set must not look like a passing run."""
    assert main([str(tmp_path)]) == 1
    assert "no .edf records found" in capsys.readouterr().err


def test_without_an_output_path_the_report_goes_to_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The default sink is stdout, so the tool composes with a pipeline."""
    _edf(tmp_path / "stdout.edf")

    assert main([str(tmp_path)]) == 0
    assert "Closed-loop shadow qualification" in capsys.readouterr().out


def test_a_latched_refusal_is_stated_beside_the_verdict(tmp_path: Path) -> None:
    """A tick for correct control behaviour must not read as a usable recording."""
    _edf(tmp_path / "lost.edf")
    output = tmp_path / "lost.md"

    assert main([str(tmp_path), "--inject", "device_loss", "--output", str(output)]) == 0

    markdown = output.read_text(encoding="utf-8")
    assert "| latched |" in markdown
    assert "path ok" in markdown
