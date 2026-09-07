# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Grain library build command integration
"""Run the real build command against real files on disk.

The unit tests exercise the builder through its Python surface; this runs the
command an operator actually types, so the argument names, the refusal to write
over an existing library, and the digest printed for the build record are all
covered by the path that produces them.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile
from tools.build_ambient_grain_library import main

from fluctara.audio.ambient_grain_build import GRAIN_CURATION_SCHEMA
from fluctara.audio.ambient_grains import load_library

RATE = 48_000
ROOT = Path(__file__).resolve().parents[2]


def curation(tmp_path: Path, seconds: float = 2.0) -> Path:
    """Write a recording and a curation document naming it.

    Parameters
    ----------
    tmp_path:
        Directory to write into.
    seconds:
        Length of the recording.

    Returns
    -------
    pathlib.Path
        The curation document.
    """
    rng = np.random.default_rng(11)
    source = tmp_path / "creek.wav"
    soundfile.write(str(source), rng.uniform(-0.3, 0.3, (int(seconds * RATE), 2)), RATE)
    document = tmp_path / "curation.json"
    document.write_text(
        json.dumps(
            {
                "schema_version": GRAIN_CURATION_SCHEMA,
                "library_id": "stream",
                "library_version": "2026.09.07",
                "sample_rate_hz": RATE,
                "clips": [{"path": str(source)}],
            }
        )
    )
    return document


def test_the_command_builds_a_loadable_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A build writes a library the loader accepts and prints its digest."""
    document = curation(tmp_path)
    output = tmp_path / "stream"
    monkeypatch.setattr(
        "sys.argv",
        ["build", "--curation", str(document), "--output", str(output)],
    )

    assert main() == 0

    library = load_library(output)
    assert library.library_id == "stream"
    assert library.sample_rate_hz == RATE
    assert library.samples_sha256 in capsys.readouterr().out


def test_the_command_refuses_to_write_over_a_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing directory is refused, because a digest already names it."""
    document = curation(tmp_path)
    output = tmp_path / "stream"
    output.mkdir()
    monkeypatch.setattr(
        "sys.argv",
        ["build", "--curation", str(document), "--output", str(output)],
    )

    with pytest.raises(SystemExit) as refusal:
        main()

    assert refusal.value.code == 2


def test_the_command_reports_a_curation_it_cannot_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A recording that cannot be decoded stops the build with a stated reason."""
    document = tmp_path / "curation.json"
    document.write_text(
        json.dumps(
            {
                "schema_version": GRAIN_CURATION_SCHEMA,
                "library_id": "stream",
                "library_version": "2026.09.07",
                "sample_rate_hz": RATE,
                "clips": [{"path": str(tmp_path / "absent.wav")}],
            }
        )
    )
    monkeypatch.setattr(
        "sys.argv",
        ["build", "--curation", str(document), "--output", str(tmp_path / "stream")],
    )

    with pytest.raises(SystemExit) as refusal:
        main()

    assert refusal.value.code == 2
    assert "library not built" in capsys.readouterr().err
    assert not (tmp_path / "stream").exists()


def test_the_command_runs_as_a_script(tmp_path: Path) -> None:
    """The tool is reachable the way an operator reaches it, not only by import."""
    document = curation(tmp_path)
    output = tmp_path / "stream"

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/build_ambient_grain_library.py"),
            "--curation",
            str(document),
            "--output",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert load_library(output).samples_sha256 in result.stdout
