# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual bounded audiovisual process qualification
"""Exercise real pipe pressure, kernel limits, deadlines and owned cancellation."""

import os
import sys
import time
from pathlib import Path

import pytest

from fluctara.studio.export_audiovisual_process import run_audiovisual_media
from fluctara.studio.export_codec import StudioExportRenderError


def test_actual_duplex_stream_preserves_bytes_and_inherited_guard(tmp_path: Path) -> None:
    """An actual guarded child drains large input/output without buffering diagnostics forever."""
    payload = bytes(range(256)) * 4096
    output = bytearray()
    with (tmp_path / "guard").open("wb") as guard:
        source = (
            "import os,sys; "
            "assert os.fstat(int(sys.argv[1])).st_ino==int(sys.argv[2]); "
            "os.write(2,b'd'*16384); "
            "data=sys.stdin.buffer.read(); sys.stdout.buffer.write(data)"
        )
        run_audiovisual_media(
            [
                sys.executable,
                "-c",
                source,
                str(guard.fileno()),
                str(os.fstat(guard.fileno()).st_ino),
            ],
            workspace=tmp_path,
            name="duplex",
            checkpoint=lambda: None,
            seconds=120,
            max_file_bytes=8192,
            guard_descriptors=(guard.fileno(),),
            input_chunks=[b"", payload[:70001], payload[70001:]],
            consume=output.extend,
        )
    assert output == payload
    assert (tmp_path / "duplex.log").read_bytes() == b"d" * 4096


@pytest.mark.parametrize("mode", ["checkpoint", "decoder"])
def test_actual_cancellation_reaps_only_the_owned_child(tmp_path: Path, mode: str) -> None:
    """Cancellation from either owner boundary returns only after its real process has exited."""
    pid_file = tmp_path / "child.pid"
    source = (
        "import os,pathlib,time; "
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid())); "
        "os.write(1,b'x'); time.sleep(600)"
    )

    def checkpoint() -> None:
        """Cancel only after the actual encoder has acquired execution custody."""
        if mode == "checkpoint" and pid_file.exists():
            raise InterruptedError("Owned cancellation")

    def consume(chunk: bytes) -> None:
        """Reject deliberately invalid decoded bytes at the production callback boundary."""
        assert chunk == b"x"
        if mode == "decoder":
            raise InterruptedError("Owned cancellation")

    with pytest.raises(InterruptedError, match="Owned cancellation"):
        run_audiovisual_media(
            [sys.executable, "-c", source],
            workspace=tmp_path,
            name="cancel",
            checkpoint=checkpoint,
            seconds=120,
            max_file_bytes=8192,
            consume=consume,
        )
    pid = int(pid_file.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_independent_actual_timeout_does_not_wait_for_a_silent_codec(tmp_path: Path) -> None:
    """The real GNU supervisor stops a child that produces no pipe events."""
    started = time.monotonic()
    with pytest.raises(StudioExportRenderError, match="did not complete"):
        run_audiovisual_media(
            [sys.executable, "-c", "import time; time.sleep(600)"],
            workspace=tmp_path,
            name="deadline",
            checkpoint=lambda: None,
            seconds=1,
            max_file_bytes=8192,
        )
    assert time.monotonic() - started < 120


def test_actual_kernel_file_limit_prevents_oversized_media(tmp_path: Path) -> None:
    """The encoder inherits the real per-file kernel ceiling before writing an artifact.

    The writer closes its file explicitly, as an encoder does: from CPython 3.14 a buffered
    file that is only dropped reports the failed flush as an ignored exception and exits 0.
    """
    target = tmp_path / "oversized.bin"
    writer = f"with open({str(target)!r},'wb') as f: f.write(b'x'*65536)"
    with pytest.raises(StudioExportRenderError, match="did not complete"):
        run_audiovisual_media(
            [sys.executable, "-c", writer],
            workspace=tmp_path,
            name="file-limit",
            checkpoint=lambda: None,
            seconds=120,
            max_file_bytes=4096,
        )
    assert target.stat().st_size == 4096
    assert (tmp_path / "file-limit.log").stat().st_size <= 4096


@pytest.mark.parametrize("ignore_termination", [False, True])
def test_owner_deadline_reaps_an_unresponsive_supervisor(
    tmp_path: Path, ignore_termination: bool
) -> None:
    """A deliberately stalled supervisor cannot outlive the independent owner watchdog."""
    supervisor = tmp_path / "stalled-supervisor"
    refusal = "signal.signal(signal.SIGTERM,signal.SIG_IGN)\n" if ignore_termination else ""
    supervisor.write_text(f"#!{sys.executable}\nimport signal,time\n{refusal}time.sleep(600)\n")
    supervisor.chmod(0o700)
    started = time.monotonic()
    with pytest.raises(StudioExportRenderError, match="deadline elapsed"):
        run_audiovisual_media(
            [sys.executable, "-c", "pass"],
            workspace=tmp_path,
            name="owner-deadline",
            checkpoint=lambda: None,
            seconds=1,
            max_file_bytes=8192,
            timeout_command=str(supervisor),
        )
    assert 6 <= time.monotonic() - started < 120


def test_early_actual_exit_refuses_unconsumed_media(tmp_path: Path) -> None:
    """A successful process exit cannot conceal that it did not accept the planned input."""
    with pytest.raises(StudioExportRenderError, match="before accepting its input"):
        run_audiovisual_media(
            [sys.executable, "-c", "pass"],
            workspace=tmp_path,
            name="early-exit",
            checkpoint=lambda: None,
            seconds=120,
            max_file_bytes=4096,
            input_chunks=[b"x" * 2**20],
        )


def test_missing_actual_supervisor_refuses_before_codec_execution(tmp_path: Path) -> None:
    """An unavailable supervisor never falls back to unbounded execution."""
    with pytest.raises(StudioExportRenderError, match="execution is unavailable"):
        run_audiovisual_media(
            [sys.executable, "-c", "raise AssertionError('must not run')"],
            workspace=tmp_path,
            name="missing",
            checkpoint=lambda: None,
            seconds=120,
            max_file_bytes=4096,
            timeout_command=str(tmp_path / "absent-timeout"),
        )


def test_missing_native_kernel_limiter_refuses_before_any_codec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A genuinely empty executable search path cannot fall back to an unbounded child."""
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(StudioExportRenderError, match="execution is unavailable"):
        run_audiovisual_media(
            [sys.executable, "-c", "raise AssertionError('must not run')"],
            workspace=tmp_path,
            name="missing-limiter",
            checkpoint=lambda: None,
            seconds=120,
            max_file_bytes=4096,
        )


@pytest.mark.parametrize(
    ("command", "name", "seconds", "bound"),
    [
        ([], "valid", 1, 1),
        (["unused"], "../escape", 1, 1),
        (["unused"], "valid", True, 1),
        (["unused"], "valid", 0, 1),
        (["unused"], "valid", 21601, 1),
        (["unused"], "valid", 1, True),
        (["unused"], "valid", 1, 0),
        (["unused"], "valid", 1, 2**32 + 65537),
    ],
)
def test_invalid_process_bounds_leave_no_output(
    tmp_path: Path, command: list[str], name: str, seconds: int, bound: int
) -> None:
    """Bad internal execution declarations fail before creating a log or subprocess."""
    with pytest.raises(ValueError, match="execution bounds"):
        run_audiovisual_media(
            command,
            workspace=tmp_path,
            name=name,
            checkpoint=lambda: None,
            seconds=seconds,
            max_file_bytes=bound,
        )
    assert not list(tmp_path.iterdir())
