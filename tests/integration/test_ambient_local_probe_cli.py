# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-interval observation through the real engine and command
"""Run the native engine and the real command over an actual captured interval."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from fluctara.audio.ambient_local_probe import observe_interval
from fluctara.contracts.ambient_local_observation import (
    MIN_OBSERVED_CYCLES,
    ObservationInterval,
)

ROOT = Path(__file__).resolve().parents[2]
RATE = 48_000
FRAMES = 96_000
PROBE = {
    "probe_id": "alpha-binaural",
    "kind": "binaural",
    "channels": [0, 1],
    "carrier_hz": 400.0,
    "secondary_carrier_hz": 410.0,
    "modulation_hz": None,
    "spectral_half_width_hz": 1.0,
    "min_spectral_margin_db": 6.0,
    "min_temporal_margin_db": None,
}


def tone(frequency: float, amplitude: float, frames: int) -> list[float]:
    """Return one channel of a steady sine."""
    return [amplitude * math.sin(2 * math.pi * frequency * frame / RATE) for frame in range(frames)]


@pytest.fixture(scope="module")
def capture() -> tuple[list[list[float]], list[list[float]]]:
    """Return a carrier and a silent bed the probe can be observed against."""
    pytest.importorskip("fluctara_engine")
    carrier = [tone(400.0, 0.3, FRAMES), tone(410.0, 0.3, FRAMES)]
    bed = [tone(1_000.0, 0.001, FRAMES), tone(1_000.0, 0.001, FRAMES)]
    return carrier, bed


def test_a_long_interval_observes_and_a_short_one_withholds(
    capture: tuple[list[list[float]], list[list[float]]],
) -> None:
    """The engine's refusal reaches the contract intact, through the real call."""
    carrier, bed = capture
    long_observation = observe_interval(
        PROBE,
        carrier,
        carrier,
        bed,
        RATE,
        ObservationInterval(label="steady", start_frame=24_000, frame_count=48_000),
    )
    assert long_observation.carries_spectral_evidence
    assert long_observation.spectral is not None
    assert long_observation.spectral.passed

    short_observation = observe_interval(
        PROBE,
        carrier,
        carrier,
        bed,
        RATE,
        ObservationInterval(label="transition", start_frame=47_000, frame_count=4_800),
    )
    assert not short_observation.carries_spectral_evidence
    assert short_observation.required_frames == 48_000
    # The sample-wise comparison needs no cycles, so it survives the refusal.
    assert short_observation.reconstruction_max_abs_error == 0.0


def test_the_cycle_requirement_matches_the_native_constant(
    capture: tuple[list[list[float]], list[list[float]]],
) -> None:
    """Hold the Python constant to what the engine actually enforces.

    A wide band and a slow beat put the cycle in charge of the requirement, so
    the frames the engine asks for divided by the frames one cycle takes is the
    number of cycles it insists on seeing. If the two constants drift apart this
    fails rather than quietly disagreeing.
    """
    carrier, bed = capture
    slow = {**PROBE, "secondary_carrier_hz": 400.5, "spectral_half_width_hz": 10.0}
    observed = observe_interval(
        slow,
        carrier,
        carrier,
        bed,
        RATE,
        ObservationInterval(label="slow", start_frame=0, frame_count=1_000),
    )
    assert observed.cycle_hz == pytest.approx(0.5)
    assert observed.required_frames / (RATE / 0.5) == pytest.approx(MIN_OBSERVED_CYCLES)


def write_capture(path: Path, channels: list[list[float]]) -> None:
    """Write channel-major float32 little-endian samples."""
    path.write_bytes(np.asarray(channels, dtype="<f4").tobytes())


def run_cli(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    """Run the observation command from the repository root."""
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/observe_transition_intervals.py"), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )


@pytest.fixture
def command(tmp_path: Path, capture: tuple[list[list[float]], list[list[float]]]) -> list[str]:
    """Write the inputs and return a complete argument list for the command."""
    carrier, bed = capture
    write_capture(tmp_path / "carrier.f32", carrier)
    write_capture(tmp_path / "reconstructed.f32", carrier)
    write_capture(tmp_path / "bed.f32", bed)
    (tmp_path / "probe.json").write_text(json.dumps(PROBE))
    return [
        "--carrier",
        str(tmp_path / "carrier.f32"),
        "--reconstructed",
        str(tmp_path / "reconstructed.f32"),
        "--bed",
        str(tmp_path / "bed.f32"),
        "--frames",
        str(FRAMES),
        "--rate",
        str(RATE),
        "--probe",
        str(tmp_path / "probe.json"),
        "--interval",
        "steady:24000:48000",
        "--interval",
        "transition:47000:4800",
        "--output",
        str(tmp_path / "evidence.json"),
    ]


def test_the_command_writes_evidence_and_names_what_it_withheld(
    tmp_path: Path, command: list[str]
) -> None:
    """The withheld interval must be visible in the output, not buried."""
    result = run_cli(command)
    assert result.returncode == 0, result.stderr
    assert "spectral evidence withheld from: transition" in result.stdout
    document = json.loads((tmp_path / "evidence.json").read_text())
    assert document["schema_version"] == "fluctara.ambient-local-observations.v1"
    assert document["bed_present"] is True
    labels = {item["label"]: item for item in document["observations"]}
    assert labels["steady"]["spectral"] is not None
    assert labels["transition"]["spectral"] is None


def test_the_command_runs_without_a_bed_and_says_so(tmp_path: Path, command: list[str]) -> None:
    """A capture with no bed is a real case; the evidence must record it."""
    without_bed = [value for value in command if value not in {"--bed", str(tmp_path / "bed.f32")}]
    result = run_cli(without_bed)
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "evidence.json").read_text())["bed_present"] is False


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (["--interval", "not-three-fields"], "label:start_frame:frame_count"),
        (["--frames", "0"], "between one and forty seconds"),
    ],
)
def test_the_command_refuses_before_writing_anything(
    tmp_path: Path, command: list[str], mutate: list[str], message: str
) -> None:
    """A refusal must leave no evidence file behind."""
    result = run_cli(command + mutate)
    assert result.returncode == 2
    assert message in result.stderr
    assert not (tmp_path / "evidence.json").exists()


def test_the_command_refuses_a_capture_of_the_wrong_length(
    tmp_path: Path, command: list[str]
) -> None:
    """A short file would otherwise be reshaped into a different signal."""
    (tmp_path / "carrier.f32").write_bytes(b"\x00" * 16)
    result = run_cli(command)
    assert result.returncode == 2
    assert "is not" in result.stderr
    assert not (tmp_path / "evidence.json").exists()


def test_the_command_refuses_to_overwrite_existing_evidence(
    tmp_path: Path, command: list[str]
) -> None:
    """Evidence is written once; a rerun must not silently replace it."""
    assert run_cli(command).returncode == 0
    before = (tmp_path / "evidence.json").read_bytes()
    again = run_cli(command)
    assert again.returncode == 2
    assert "must not be overwritten" in again.stderr
    assert (tmp_path / "evidence.json").read_bytes() == before


def test_the_command_refuses_an_oversized_probe(tmp_path: Path, command: list[str]) -> None:
    """Bounded input, like every other file this command reads."""
    (tmp_path / "probe.json").write_text(" " * 65_537)
    result = run_cli(command)
    assert result.returncode == 2
    assert "probe exceeds" in result.stderr


def test_the_command_refuses_an_interval_the_engine_will_not_honour(
    tmp_path: Path, command: list[str]
) -> None:
    """An interval past the capture is refused by the engine and reported as such."""
    result = run_cli(
        [value if value != "steady:24000:48000" else "past:95000:4800" for value in command]
    )
    assert result.returncode == 2
    assert "observation refused" in result.stderr
    assert not (tmp_path / "evidence.json").exists()


def test_the_command_in_process_matches_the_subprocess_result(
    tmp_path: Path, command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drive `main` directly as well, so the command's own lines are measured.

    The subprocess runs above prove the installed entry point; this proves the
    same code path in a process coverage can see, which is why both exist.
    """
    from tools.observe_transition_intervals import main

    direct = tmp_path / "direct-evidence.json"
    arguments = [
        value if value != str(tmp_path / "evidence.json") else str(direct) for value in command
    ]
    monkeypatch.setattr(sys, "argv", ["observe_transition_intervals.py", *arguments])
    assert main() == 0
    document = json.loads(direct.read_text())
    assert [item["label"] for item in document["observations"]] == ["steady", "transition"]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (["--interval", "bad"], "label:start_frame:frame_count"),
        (["--frames", "0"], "between one and forty seconds"),
        (["--interval", "past:95000:4800"], "observation refused"),
    ],
)
def test_the_command_exits_two_in_process_for_every_refusal(
    tmp_path: Path,
    command: list[str],
    monkeypatch: pytest.MonkeyPatch,
    mutate: list[str],
    message: str,
) -> None:
    """Each refusal path is a real exit, not an exception that escapes."""
    from tools.observe_transition_intervals import main

    direct = tmp_path / "refused-evidence.json"
    arguments = [
        value if value != str(tmp_path / "evidence.json") else str(direct) for value in command
    ]
    monkeypatch.setattr(sys, "argv", ["observe_transition_intervals.py", *arguments, *mutate])
    with pytest.raises(SystemExit) as exit_code:
        main()
    assert exit_code.value.code == 2
    assert not direct.exists()


def test_the_command_reports_a_fully_observed_run_without_a_withheld_list(
    tmp_path: Path,
    command: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When every interval earned its evidence, there is nothing to withhold."""
    from tools.observe_transition_intervals import main

    direct = tmp_path / "observed-evidence.json"
    # Drop only the short interval and the flag that introduces it; filtering by
    # value alone removes both `--interval` flags and leaves none.
    position = command.index("transition:47000:4800")
    arguments = command[: position - 1] + command[position + 1 :]
    arguments = [
        value if value != str(tmp_path / "evidence.json") else str(direct) for value in arguments
    ]
    monkeypatch.setattr(sys, "argv", ["observe_transition_intervals.py", *arguments])
    assert main() == 0
    assert capsys.readouterr().out.strip() == "observed"


def test_the_command_refuses_in_process_before_reading_a_short_capture(
    tmp_path: Path, command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The length check and the oversized-probe check are exits, not exceptions."""
    from tools.observe_transition_intervals import main

    direct = tmp_path / "short-evidence.json"
    arguments = [
        value if value != str(tmp_path / "evidence.json") else str(direct) for value in command
    ]
    (tmp_path / "carrier.f32").write_bytes(b"\x00" * 16)
    monkeypatch.setattr(sys, "argv", ["observe_transition_intervals.py", *arguments])
    with pytest.raises(SystemExit) as short:
        main()
    assert short.value.code == 2

    (tmp_path / "probe.json").write_text(" " * 65_537)
    with pytest.raises(SystemExit) as oversized:
        main()
    assert oversized.value.code == 2
    assert not direct.exists()


def test_the_command_writes_nothing_when_the_engine_is_absent(
    tmp_path: Path, command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An absent engine must never be reported as an observation."""
    import tools.observe_transition_intervals as tool

    from fluctara.audio.ambient_local_probe import NativeProbeUnavailableError

    def unavailable(*_: object, **__: object) -> None:
        raise NativeProbeUnavailableError("absent")

    direct = tmp_path / "absent-evidence.json"
    arguments = [
        value if value != str(tmp_path / "evidence.json") else str(direct) for value in command
    ]
    monkeypatch.setattr(tool, "observe_interval", unavailable)
    monkeypatch.setattr(sys, "argv", ["observe_transition_intervals.py", *arguments])
    with pytest.raises(SystemExit) as absent:
        tool.main()
    assert absent.value.code == 2
    assert not direct.exists()


def test_the_command_refuses_in_process_to_overwrite_existing_evidence(
    tmp_path: Path, command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The overwrite guard runs before anything is read or measured."""
    from tools.observe_transition_intervals import main

    direct = tmp_path / "twice-evidence.json"
    arguments = [
        value if value != str(tmp_path / "evidence.json") else str(direct) for value in command
    ]
    monkeypatch.setattr(sys, "argv", ["observe_transition_intervals.py", *arguments])
    assert main() == 0
    before = direct.read_bytes()
    with pytest.raises(SystemExit) as again:
        main()
    assert again.value.code == 2
    assert direct.read_bytes() == before


def test_the_command_refuses_two_intervals_under_one_name(
    tmp_path: Path, command: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine has no opinion on labels; the report does.

    Two intervals filed under one name make the evidence unreadable, and this is
    the only refusal the envelope can raise that the engine does not: an interval
    past the capture is already refused natively, before a report is assembled.
    """
    from tools.observe_transition_intervals import main

    direct = tmp_path / "duplicate-evidence.json"
    arguments = [
        value if value != str(tmp_path / "evidence.json") else str(direct) for value in command
    ]
    position = arguments.index("transition:47000:4800")
    arguments[position] = "steady:47000:4800"
    monkeypatch.setattr(sys, "argv", ["observe_transition_intervals.py", *arguments])
    with pytest.raises(SystemExit) as refused:
        main()
    assert refused.value.code == 2
    assert not direct.exists()
