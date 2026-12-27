# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Granular render command integration
"""Run the real render command against a real library and a real file.

This is the path an audition actually takes: a library on disk, the bounded
block division the transport uses, and a file a person can listen to. It is
also where the two halves meet — a library that fails its own load checks must
stop the render rather than produce audio nobody can trace back to material.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile
from tools.render_ambient_grains import main

from fluctara.audio.ambient_grains import SAMPLES_NAME, load_library, normalise_clip, write_library
from fluctara.audio.ambient_granular import render_grains, schedule_for

RATE = 48_000
ROOT = Path(__file__).resolve().parents[2]


def built_library(directory: Path) -> Path:
    """Write a two-clip library and return its directory.

    Parameters
    ----------
    directory:
        Where to place the library.

    Returns
    -------
    pathlib.Path
        The library directory.
    """
    rng = np.random.default_rng(4)
    write_library(
        directory,
        library_id="rain",
        library_version="2026.09.07",
        sample_rate_hz=RATE,
        clips=[
            (
                f"Nature/rain {index}.ogg",
                normalise_clip(rng.uniform(-1.0, 1.0, 3 * RATE).astype(np.float32)),
            )
            for index in range(2)
        ],
    )
    return directory


def test_the_command_writes_the_audio_the_module_renders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """What lands in the file is what a direct render produces, sample for sample."""
    library = built_library(tmp_path / "rain")
    output = tmp_path / "rain.wav"
    monkeypatch.setattr(
        "sys.argv",
        [
            "render",
            "--library",
            str(library),
            "--output",
            str(output),
            "--seed",
            "31",
            "--duration-seconds",
            "2.0",
            "--grain-seconds",
            "0.25",
            "--overlap",
            "4",
        ],
    )

    assert main() == 0

    written, rate = soundfile.read(str(output), dtype="float32")
    expected = render_grains(load_library(library), schedule_for(RATE, 0.25, 4), 31, 0, 2 * RATE)
    assert rate == RATE
    np.testing.assert_array_equal(written, expected)
    assert "peak=" in capsys.readouterr().out


def test_the_command_composes_a_long_span_from_bounded_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A span longer than one block joins with no seam, because there is none to hide."""
    library = built_library(tmp_path / "rain")
    output = tmp_path / "long.wav"
    seconds = 21.0
    monkeypatch.setattr(
        "sys.argv",
        [
            "render",
            "--library",
            str(library),
            "--output",
            str(output),
            "--seed",
            "8",
            "--duration-seconds",
            str(seconds),
            "--start-seconds",
            "600.0",
        ],
    )

    assert main() == 0

    written, _ = soundfile.read(str(output), dtype="float32")
    expected = render_grains(
        load_library(library),
        schedule_for(RATE, 0.25, 4),
        8,
        int(600.0 * RATE),
        int(seconds * RATE),
    )
    np.testing.assert_array_equal(written, expected)


def test_the_command_refuses_to_overwrite_a_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing file is evidence of an earlier audition and is left alone."""
    library = built_library(tmp_path / "rain")
    output = tmp_path / "rain.wav"
    output.write_bytes(b"earlier")
    monkeypatch.setattr(
        "sys.argv",
        [
            "render",
            "--library",
            str(library),
            "--output",
            str(output),
            "--seed",
            "1",
            "--duration-seconds",
            "1.0",
        ],
    )

    with pytest.raises(SystemExit) as refusal:
        main()

    assert refusal.value.code == 2
    assert output.read_bytes() == b"earlier"


def test_a_library_that_fails_its_checks_stops_the_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Substituted material refuses at load, so no untraceable audio is produced."""
    library = built_library(tmp_path / "rain")
    payload = np.frombuffer((library / SAMPLES_NAME).read_bytes(), dtype="<f4").copy()
    payload[0] = 0.5
    (library / SAMPLES_NAME).write_bytes(payload.astype(np.float32).tobytes())
    output = tmp_path / "rain.wav"
    monkeypatch.setattr(
        "sys.argv",
        [
            "render",
            "--library",
            str(library),
            "--output",
            str(output),
            "--seed",
            "1",
            "--duration-seconds",
            "1.0",
        ],
    )

    with pytest.raises(SystemExit) as refusal:
        main()

    assert refusal.value.code == 2
    assert "render refused" in capsys.readouterr().err
    assert not output.exists()


def test_an_unrenderable_span_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A span of no frames is refused by the same division the transport uses."""
    library = built_library(tmp_path / "rain")
    monkeypatch.setattr(
        "sys.argv",
        [
            "render",
            "--library",
            str(library),
            "--output",
            str(tmp_path / "empty.wav"),
            "--seed",
            "1",
            "--duration-seconds",
            "0.0",
        ],
    )

    with pytest.raises(SystemExit) as refusal:
        main()

    assert refusal.value.code == 2
    assert "render refused" in capsys.readouterr().err


def test_the_command_runs_as_a_script(tmp_path: Path) -> None:
    """The tool is reachable the way an operator reaches it, not only by import."""
    library = built_library(tmp_path / "rain")
    output = tmp_path / "rain.wav"

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/render_ambient_grains.py"),
            "--library",
            str(library),
            "--output",
            str(output),
            "--seed",
            "5",
            "--duration-seconds",
            "1.0",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "rms=" in result.stdout
    assert soundfile.info(str(output)).frames == RATE


@pytest.mark.parametrize("option", ["--duration-seconds", "--start-seconds", "--grain-seconds"])
@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "-0.000001", "not-a-time"])
def test_invalid_time_is_refused_before_any_file_is_created(
    tmp_path: Path, option: str, value: str
) -> None:
    """The real command reports invalid time as usage error, without a traceback."""
    output = tmp_path / "invalid.wav"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/render_ambient_grains.py"),
            "--library",
            str(tmp_path / "not-opened"),
            "--output",
            str(output),
            "--seed",
            "31",
            "--duration-seconds",
            "1",
            f"{option}={value}",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 2
    assert "finite, non-negative" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("option", ["--duration-seconds", "--start-seconds"])
@pytest.mark.parametrize("value", ["1e200", "1e308"])
def test_unaddressable_time_leaves_no_partial_render(
    tmp_path: Path, option: str, value: str
) -> None:
    """Finite seconds must still fit the native unsigned frame address space."""
    library = built_library(tmp_path / "rain")
    # The absent parent makes even a regressed duration check fail to open its
    # output instead of rendering an astronomical duration during calibration.
    output = tmp_path / "not-created" / "unaddressable.wav"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/render_ambient_grains.py"),
            "--library",
            str(library),
            "--output",
            str(output),
            "--seed",
            "31",
            "--duration-seconds",
            "1",
            f"{option}={value}",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 2
    assert "render refused" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()
