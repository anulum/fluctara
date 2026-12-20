# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded audiovisual media process transport
"""Stream real media without blocking cancellation behind a full encoder pipe."""

from __future__ import annotations

import os
import re
import selectors
import signal
import subprocess
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
from pathlib import Path

from fluctara.studio.export_codec import StudioExportRenderError
from fluctara.studio.export_encoder import bounded_encoder_command


def run_audiovisual_media(
    command: list[str],
    *,
    workspace: Path,
    name: str,
    checkpoint: Callable[[], None],
    seconds: int,
    max_file_bytes: int,
    guard_descriptors: tuple[int, ...] = (),
    timeout_command: str = "timeout",
    input_chunks: Iterable[bytes] | None = None,
    consume: Callable[[bytes], None] | None = None,
) -> None:
    """Own one finite codec/decoder group with bounded pipes and inherited leases.

    Parameters
    ----------
    command : list[str]
        Resolved codec or probe executable and its literal arguments; no shell.
    workspace : Path
        Existing private job directory for an exclusively created diagnostic file.
    name : str
        Internal lowercase diagnostic name, unrelated to project title or account.
    checkpoint : Callable[[], None]
        Raises on cancellation or the owning job's shorter execution deadline.
    seconds : int
        Positive independent process budget, no more than six hours.
    max_file_bytes : int
        Positive per-file kernel ceiling, also bounding retained diagnostics.
    guard_descriptors : tuple[int, ...]
        Live worker/export leases inherited until the actual codec has stopped.
    timeout_command : str
        Resolved independent GNU timeout executable.
    input_chunks : Iterable[bytes] | None
        Bounded raw media chunks produced only as the encoder accepts input.
        Optional.
    consume : Callable[[bytes], None] | None
        Incremental decoder/probe consumer; each chunk is at most 65536 bytes.
        Optional.

    Raises
    ------
    BaseException
        Media processing was interrupted or failed.
    StudioExportRenderError
        Execution fails, exits early, exceeds its deadline or cannot finish input.
    ValueError
        Internal process identity, argument or execution bounds are invalid.

    Notes
    -----
    On interruption only this newly created process group is killed. The ledger
    owner still confirms kernel-lease quiescence before recording cancellation.
    Diagnostics contain at most 4096 bytes and remain in private failed custody.

    ``Exception`` — The caller cancels, output validation fails or custody cannot be
    established.
    """
    if (
        not command
        or re.fullmatch(r"[a-z][a-z0-9-]{0,40}", name) is None
        or type(seconds) is not int
        or not 1 <= seconds <= 21600
        or type(max_file_bytes) is not int
        or not 1 <= max_file_bytes <= 2**32 + 65536
    ):
        raise ValueError("Invalid audiovisual media execution bounds")
    checkpoint()
    try:
        arguments = [
            timeout_command,
            "--foreground",
            "--signal=TERM",
            "--kill-after=5",
            str(seconds),
            *bounded_encoder_command(command, max_file_bytes),
        ]
    except OSError:
        raise StudioExportRenderError("Audiovisual media execution is unavailable") from None
    with (workspace / (name + ".log")).open("xb") as diagnostics:
        try:
            child = subprocess.Popen(
                arguments,
                stdin=subprocess.DEVNULL if input_chunks is None else subprocess.PIPE,
                stdout=subprocess.DEVNULL if consume is None else subprocess.PIPE,
                stderr=subprocess.PIPE,
                pass_fds=guard_descriptors,
                start_new_session=True,
                restore_signals=True,
            )
        except OSError as exc:
            raise StudioExportRenderError("Audiovisual media execution is unavailable") from exc
        deadline = time.monotonic() + seconds + 5
        iterator = iter(()) if input_chunks is None else iter(input_chunks)
        pending = memoryview(b"")
        retained = 0
        try:
            with selectors.DefaultSelector() as ready:
                assert child.stderr is not None
                os.set_blocking(child.stderr.fileno(), False)
                ready.register(child.stderr, selectors.EVENT_READ, "diagnostics")
                if child.stdout is not None:
                    os.set_blocking(child.stdout.fileno(), False)
                    ready.register(child.stdout, selectors.EVENT_READ, "output")
                if child.stdin is not None:
                    os.set_blocking(child.stdin.fileno(), False)
                    ready.register(child.stdin, selectors.EVENT_WRITE, "input")
                while ready.get_map():
                    checkpoint()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise StudioExportRenderError("Audiovisual media deadline elapsed")
                    for key, _ in ready.select(timeout=min(remaining, 0.1)):
                        if key.data == "input":
                            if not pending:
                                try:
                                    pending = memoryview(next(iterator))
                                except StopIteration:
                                    ready.unregister(key.fileobj)
                                    assert child.stdin is not None
                                    child.stdin.close()
                                    continue
                            if pending:
                                try:
                                    written = os.write(key.fd, pending[:65536])
                                except BrokenPipeError as exc:
                                    raise StudioExportRenderError(
                                        "Audiovisual codec stopped before accepting its input"
                                    ) from exc
                                pending = pending[written:]
                        else:
                            chunk = os.read(key.fd, 65536)
                            if not chunk:
                                ready.unregister(key.fileobj)
                            elif key.data == "diagnostics":
                                bounded = chunk[: max(0, min(4096, max_file_bytes) - retained)]
                                diagnostics.write(bounded)
                                retained += len(bounded)
                            else:
                                assert consume is not None
                                consume(chunk)
                child.wait(timeout=max(0.001, deadline - time.monotonic()))
                if child.returncode != 0:
                    raise StudioExportRenderError("Audiovisual codec or decoder did not complete")
        except BaseException:
            if child.returncode is None:
                stop_deadline = time.monotonic() + 5
                with suppress(ProcessLookupError):
                    child.terminate()
                try:
                    child.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    with suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=max(0.001, stop_deadline - time.monotonic()))
            raise
        finally:
            for stream in (child.stdin, child.stdout, child.stderr):
                if stream is not None:
                    stream.close()
