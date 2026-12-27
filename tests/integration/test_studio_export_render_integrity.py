# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Failed renderer and codec custody qualification
"""Inject negative boundary faults after genuine native rendering and codec production."""

import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
import soundfile as sf

from fluctara.audio.pcm_stream import BitDepth, PcmWavStream
from fluctara.contracts.studio_project import StudioSettings
from fluctara.studio import export_render
from fluctara.studio.export_generator import generator_wav_stream
from fluctara.studio.export_render import StudioExportRenderError, render_studio_export
from tests.integration.test_studio_export_render import bounded_checkpoint, manifest


def test_changed_native_frame_declaration_refuses_before_master_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject a declaration fault after constructing the genuine native generator stream.

    Parameters
    ----------
    tmp_path : Path
        Private directory for this operation's failed custody.
    monkeypatch : pytest.MonkeyPatch
        Restores the public producer after injecting the negative declaration fault.
    """

    def changed_declaration(settings: StudioSettings, bit_depth: BitDepth) -> PcmWavStream:
        """Keep actual native DSP and change only its declared frame count.

        Parameters
        ----------
        settings : StudioSettings
            Actual normalized saved generator parameters.
        bit_depth : BitDepth
            Actual requested PCM precision.

        Returns
        -------
        PcmWavStream
            Native stream with one extra declared frame and unchanged DSP.
        """
        actual = generator_wav_stream(settings, bit_depth)
        assert len(b"".join(actual.iter_bytes())) == actual.content_length
        return replace(actual, frame_count=actual.frame_count + 1)

    monkeypatch.setattr(export_render, "generator_wav_stream", changed_declaration)
    workspace = tmp_path / "changed-declaration"
    with pytest.raises(StudioExportRenderError, match="frame declaration changed"):
        render_studio_export(
            "a" * 32,
            manifest(),
            workspace,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=2**20,
            codec_seconds=120,
        )
    assert workspace.is_dir() and not (workspace / "master.wav").exists()


@pytest.mark.parametrize("fault", ["extra", "truncated"])
def test_faulted_pcm_serialization_never_returns_a_success_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Retain bounded failed custody when genuine PCM is extended or truncated in transit.

    Parameters
    ----------
    tmp_path : Path
        Private operation directory.
    monkeypatch : pytest.MonkeyPatch
        Restores the public PCM serializer after the negative transport fault.
    fault : str
        Append an undeclared byte or omit the final genuine PCM block.
    """
    original = PcmWavStream.iter_bytes

    def faulted_bytes(stream: PcmWavStream) -> Iterator[bytes]:
        """Fully produce genuine native PCM before faulting its serialized boundary.

        Parameters
        ----------
        stream : PcmWavStream
            Actual native producer with measured sample observation attached.

        Yields
        ------
        bytes
            Genuine encoded blocks with the selected negative transport fault.
        """
        actual = list(original(stream))
        assert len(actual) > 1 and sum(map(len, actual)) == stream.content_length
        yield from actual if fault == "extra" else actual[:-1]
        if fault == "extra":
            yield b"x"

    monkeypatch.setattr(PcmWavStream, "iter_bytes", faulted_bytes)
    frozen = manifest()
    exact_bound = 44 + frozen.frame_count * 2 * (frozen.settings.bit_depth // 8)
    workspace = tmp_path / fault
    message = "declared byte bound" if fault == "extra" else "master is incomplete"
    with pytest.raises(StudioExportRenderError, match=message):
        render_studio_export(
            "a" * 32,
            frozen,
            workspace,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=exact_bound,
            codec_seconds=120,
        )
    partial = (workspace / "master.wav").read_bytes()
    assert partial[:4] == b"RIFF" and 44 <= len(partial) <= exact_bound
    assert len(partial) == (exact_bound if fault == "extra" else 44)


def test_unresponsive_codec_supervisor_has_an_independent_outer_deadline(tmp_path: Path) -> None:
    """Kill a real stopped supervisor and retain its completed native master and diagnostics.

    Parameters
    ----------
    tmp_path : Path
        Private executable, pid record and failed operation custody.
    """
    supervisor = tmp_path / "stalled-timeout"
    supervisor.write_text(
        '#!/bin/sh\nprintf "%s" "$$" > "${0}.pid"\nkill -STOP $$\nexec /usr/bin/timeout "$@"\n'
    )
    supervisor.chmod(0o700)
    pid_record = supervisor.with_suffix(".pid")
    workspace = tmp_path / "stalled"
    with pytest.raises(StudioExportRenderError, match="codec exceeded its deadline"):
        render_studio_export(
            "a" * 32,
            manifest(format_name="flac"),
            workspace,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=2**20,
            codec_seconds=1,
            timeout_command=str(supervisor),
        )
    pid = int(pid_record.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    decoded, rate = sf.read(workspace / "master.wav", always_2d=True)
    assert decoded.shape == (4410, 2) and rate == 44100
    assert (workspace / "encoder.log").is_file()
    assert not (workspace / "encoded.flac").exists()


def test_post_codec_file_growth_cannot_bless_an_oversized_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refuse actual custody growth after FFmpeg has produced an independently decoded FLAC.

    Parameters
    ----------
    tmp_path : Path
        Private operation directory.
    monkeypatch : pytest.MonkeyPatch
        Restores file inspection after injecting actual negative custody mutation.
    """
    original_stat = Path.stat
    workspace = tmp_path / "mutated"
    artifact = workspace / "encoded.flac"
    decoded_frames: list[int] = []

    def changed_stat(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        """Decode the actual completed codec output, then extend only this owned artifact.

        Parameters
        ----------
        path : Path
            Actual path inspected by the renderer or test runner.
        follow_symlinks : bool
            Preserve the caller's original filesystem inspection semantics.

        Returns
        -------
        os.stat_result
            Genuine kernel metadata after the selected custody mutation.
        """
        if path == artifact and not decoded_frames:
            decoded, rate = sf.read(artifact, always_2d=True)
            assert decoded.shape == (4410, 2) and rate == 44100
            decoded_frames.append(len(decoded))
            with artifact.open("ab") as output:
                output.write(b"x" * (32768 + 65537))
        return original_stat(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", changed_stat)
    with pytest.raises(StudioExportRenderError, match="encoded artifact exceeds its byte bound"):
        render_studio_export(
            "a" * 32,
            manifest(format_name="flac"),
            workspace,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=32768,
            codec_seconds=120,
        )
    assert decoded_frames == [4410]
    assert artifact.stat().st_size > 32768 + 65536
    assert (workspace / "master.wav").is_file()
