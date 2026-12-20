# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded Studio codec process supervision
"""Own codec deadlines, inherited leases and bounded diagnostics for one master."""

from __future__ import annotations

import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

from fluctara.contracts.studio_export import (
    StudioExportManifest,
    declares_high_frequency_subcarrier,
    validate_subcarrier_export_container,
)


class StudioExportRenderError(RuntimeError):
    """A renderer or codec failed before a complete export could be published."""


def validate_codec_for_subcarrier(
    export_format: str,
    sample_rate_hz: int,
    *,
    has_high_frequency_subcarrier: bool,
) -> None:
    """Refuse lossy codecs or unsupported clocks before spawning an external encoder.

    Parameters
    ----------
    export_format : str
        Target codec or container for the signal.
    sample_rate_hz : int
        Sampling rate in hertz available to the codec.
    has_high_frequency_subcarrier : bool
        Whether the export must preserve a high-frequency subcarrier.

    Raises
    ------
    StudioExportRenderError
        If a high-frequency subcarrier export requests a lossy codec or a sample
        rate outside ``{48000, 96000}`` Hz.
    """
    try:
        validate_subcarrier_export_container(
            export_format=export_format,
            sample_rate_hz=sample_rate_hz,
            has_high_frequency_subcarrier=has_high_frequency_subcarrier,
        )
    except ValueError as exc:
        raise StudioExportRenderError(str(exc)) from exc


def encode_studio_master(
    master: Path,
    destination: Path,
    manifest: StudioExportManifest,
    *,
    ffmpeg: str,
    timeout_command: str,
    seconds: int,
    guard_descriptors: tuple[int, ...],
    max_file_bytes: int,
) -> None:
    """Encode with finite files/deadlines and bounded diagnostics from every subprocess.

    GNU timeout and launcher diagnostics share the same bounded pipe drain as the
    codec. Their messages cannot append beyond the codec's per-file kernel cap.
    Each read allocates at most 65536 bytes; excess diagnostics are drained without
    retaining them, so stderr flooding cannot fill working storage or deadlock.

    Parameters
    ----------
    master : Path
        Finished private PCM master and a new encoded output in its owned workspace.
    destination : Path
        Finished private PCM master and a new encoded output in its owned workspace.
    manifest : StudioExportManifest
        Frozen codec, precision and sample-rate declarations.
    ffmpeg : str
        Qualified local encoder and independent GNU timeout executables.
    timeout_command : str
        Qualified local encoder and independent GNU timeout executables.
    seconds : int
        Remaining finite codec execution budget supplied by the render owner.
    guard_descriptors : tuple[int, ...]
        Live inherited kernel leases retained throughout encoder execution.
    max_file_bytes : int
        Per-file kernel ceiling and maximum retained diagnostic bytes.

    Raises
    ------
    StudioExportRenderError
        The codec exceeds its deadline or exits without completing the artifact.

    Notes
    -----
    ``OSError, subprocess.SubprocessError`` — An owned file or subprocess cannot be
    acquired or confirmed stopped.
    """
    settings = manifest.settings
    validate_codec_for_subcarrier(
        settings.format,
        manifest.sample_rate_hz,
        has_high_frequency_subcarrier=declares_high_frequency_subcarrier(
            manifest.portable.content()
        ),
    )
    codec = (
        [
            "-c:a",
            "flac",
            "-sample_fmt",
            "s16" if settings.bit_depth == 16 else "s32",
            "-bits_per_raw_sample",
            str(settings.bit_depth),
        ]
        if settings.format == "flac"
        else ["-c:a", "libmp3lame", "-b:a", "320k"]
    )
    command = [
        timeout_command,
        "--foreground",
        "--signal=TERM",
        "--kill-after=5",
        str(seconds),
        sys.executable,
        "-m",
        "fluctara.studio.export_encoder",
        "--max-file-bytes",
        str(max_file_bytes),
        "--",
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        "-i",
        str(master),
        "-map",
        "0:a:0",
        "-map_metadata",
        "-1",
        "-threads",
        "1",
        "-ar",
        str(manifest.sample_rate_hz),
        "-ac",
        "2",
        *codec,
        "-fflags",
        "+bitexact",
        "-flags:a",
        "+bitexact",
        str(destination),
    ]
    with (
        (destination.parent / "encoder.log").open("xb") as errors,
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            pass_fds=guard_descriptors,
        ) as child,
        selectors.DefaultSelector() as ready,
    ):
        assert child.stderr is not None
        ready.register(child.stderr, selectors.EVENT_READ)
        deadline = time.monotonic() + seconds + 10
        retained = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                child.kill()
                raise StudioExportRenderError("Studio export codec exceeded its deadline")
            if not ready.select(timeout=remaining):
                continue
            chunk = os.read(child.stderr.fileno(), 65536)
            if not chunk:
                break
            bounded = chunk[: max(0, max_file_bytes - retained)]
            errors.write(bounded)
            retained += len(bounded)
        child.wait(timeout=max(0.001, deadline - time.monotonic()))
        returncode = child.returncode
    if returncode != 0:
        raise StudioExportRenderError("Studio export codec did not complete")
