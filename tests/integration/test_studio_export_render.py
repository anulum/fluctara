# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual generator, codec and mastering export qualification
"""Decode every supported generator/precision/container and preserve failed file custody."""

import hashlib
import json
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from fluctara.api.v1.audio_catalogue import generator_request_models
from fluctara.audio.generator_streams import (
    binaural_chaos_stream,
    binaural_stream,
    chaos_stream,
    isochronic_chaos_stream,
    isochronic_stream,
    noise_stream,
)
from fluctara.audio.pcm_stream import BitDepth, PcmWavStream
from fluctara.contracts.studio_export import (
    ExportFormat,
    ExportSettings,
    StudioExportManifest,
)
from fluctara.contracts.studio_project import (
    Generator,
    StudioProjectContent,
    portable_studio_document,
)
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_render import StudioExportRenderError, render_studio_export
from fluctara.studio.validation import normalize_studio_settings

GENERATORS: tuple[Generator, ...] = (
    "binaural",
    "isochronic",
    "noise",
    "chaos",
    "binaural/chaos",
    "isochronic/chaos",
)
FORMATS: tuple[tuple[ExportFormat, BitDepth], ...] = (
    ("wav", 16),
    ("wav", 24),
    ("wav", 32),
    ("flac", 16),
    ("flac", 24),
    ("mp3", 16),
    ("mp3", 24),
    ("mp3", 32),
)
ORIGINAL_STREAMS: dict[Generator, Callable[..., PcmWavStream]] = {
    "binaural": binaural_stream,
    "isochronic": isochronic_stream,
    "noise": noise_stream,
    "chaos": chaos_stream,
    "binaural/chaos": binaural_chaos_stream,
    "isochronic/chaos": isochronic_chaos_stream,
}


def manifest(
    generator: Generator = "binaural",
    rate: int = 44100,
    format_name: ExportFormat = "wav",
    bits: BitDepth = 24,
) -> StudioExportManifest:
    """Freeze actual normalized generator input, including original default seed/attractor."""
    content = StudioProjectContent.model_validate(
        {
            "title": "Actual format qualification",
            "settings": {
                "generator": generator,
                "parameters": {
                    "sample_rate": rate,
                    "duration_s": 0.1,
                },
            },
        }
    )
    content = content.model_copy(update={"settings": normalize_studio_settings(content.settings)})
    encoder = shutil.which("ffmpeg")
    assert encoder is not None
    return StudioExportManifest(
        project_id="studio-" + "a" * 32,
        revision=1,
        portable=portable_studio_document(content),
        settings=ExportSettings(format=format_name, bit_depth=bits),
        renderer=studio_renderer_identity(ffmpeg=encoder if format_name != "wav" else None),
        sample_rate_hz=rate,
        frame_count=rate // 10,
    )


def bounded_checkpoint() -> Callable[[], None]:
    """Give each real local render an independently checked two-minute execution budget."""
    deadline = time.monotonic() + 120

    def check() -> None:
        """Refuse further computation after the test's actual monotonic deadline."""
        if time.monotonic() >= deadline:
            raise TimeoutError("Actual render exceeded its qualification budget")

    return check


@pytest.mark.parametrize("rate", [32000, 44100, 48000])
def test_mp3_preserves_declared_320_kbps_at_each_supported_saved_rate(
    tmp_path: Path, rate: int
) -> None:
    """The actual MPEG stream declares the selected bitrate, original rate and stereo channels."""
    frozen = manifest(rate=rate, format_name="mp3", bits=24)
    rendered = render_studio_export(
        "a" * 32,
        frozen,
        tmp_path / "owned",
        checkpoint=bounded_checkpoint(),
        max_master_bytes=2**20,
        codec_seconds=120,
    )
    decoded = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=sample_rate,channels,bit_rate",
            "-of",
            "json",
            str(rendered.path),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    stream = json.loads(decoded.stdout)["streams"][0]
    assert stream == {"sample_rate": str(rate), "channels": 2, "bit_rate": "320000"}
    assert rendered.receipt.codec == "libmp3lame-320k"


@pytest.mark.parametrize("rate", [8000, 11025, 12000, 16000, 22050, 24000])
def test_mp3_cannot_bless_encoder_bitrate_reduction_as_selected_quality(rate: int) -> None:
    """A master rate that silently reduces the bitrate refuses frozen job construction."""
    with pytest.raises(ValueError, match="320 kbps"):
        manifest(rate=rate, format_name="mp3", bits=24)


@pytest.mark.parametrize("destination", ["artifact", "diagnostic"])
def test_kernel_encoder_file_bound_preserves_finite_failed_partials(
    tmp_path: Path, destination: str
) -> None:
    """An actual runaway encoder child cannot exceed declared per-file working custody.

    This executable is a negative I/O stressor; successful encoding above uses
    the installed FFmpeg and independently observed MPEG metadata.
    """
    encoder = tmp_path / "oversized-encoder"
    encoder.write_text(
        "#!/bin/sh\n"
        'for destination in "$@"; do :; done\n'
        + (
            'exec /usr/bin/head -c 2097152 /dev/zero > "$destination"\n'
            if destination == "artifact"
            else "/usr/bin/head -c 2097152 /dev/zero >&2\nexit 1\n"
        )
    )
    encoder.chmod(0o700)
    workspace = tmp_path / "failed"
    with pytest.raises(StudioExportRenderError, match="codec did not complete"):
        render_studio_export(
            "a" * 32,
            manifest(format_name="flac"),
            workspace,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=32768,
            codec_seconds=120,
            ffmpeg=str(encoder),
        )
    assert (workspace / "master.wav").is_file()
    partial = workspace / ("encoded.flac" if destination == "artifact" else "encoder.log")
    assert 0 < partial.stat().st_size <= 32768 + 65536


@pytest.mark.parametrize("generator", GENERATORS)
@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("format_name,bits", FORMATS)
def test_all_generator_container_precision_combinations_decode_exact_frame_metadata(
    tmp_path: Path,
    generator: Generator,
    rate: int,
    format_name: ExportFormat,
    bits: BitDepth,
) -> None:
    """Real FFmpeg and independent libsndfile agree with the frozen input and PCM receipt."""
    frozen = manifest(generator, rate, format_name, bits)
    workspace = tmp_path / "owned"
    rendered = render_studio_export(
        "a" * 32,
        frozen,
        workspace,
        checkpoint=bounded_checkpoint(),
        max_master_bytes=2**20,
        codec_seconds=120,
    )
    receipt = rendered.receipt
    encoded = rendered.path.read_bytes()
    master = (workspace / "master.wav").read_bytes()
    assert receipt.artifact.artifact_sha256 == hashlib.sha256(encoded).hexdigest()
    assert receipt.canonical_pcm_sha256 == hashlib.sha256(master[44:]).hexdigest()
    assert receipt.artifact.byte_length == len(encoded)
    assert receipt.frame_count == rate // 10 and receipt.master_bit_depth == bits
    decoded, decoded_rate = sf.read(rendered.path, dtype="float64", always_2d=True)
    assert decoded_rate == rate and decoded.shape == (rate // 10, 2)
    assert np.isfinite(decoded).all() and np.max(np.abs(decoded)) > 0.01
    content = frozen.portable.content()
    assert isinstance(content, StudioProjectContent)
    arguments = (
        generator_request_models()[generator]
        .model_validate({**content.settings.parameters, "bit_depth": bits}, strict=True)
        .model_dump()
    )
    original = ORIGINAL_STREAMS[generator](**arguments)
    assert master == b"".join(original.iter_bytes())
    raw = np.concatenate(list(original.blocks()), axis=1)
    scaled = (raw * np.asarray(original.scales)[:, None]).astype(np.float32)
    assert receipt.mastering.normalization == "none"
    assert receipt.mastering.sample_peak == float(np.max(np.abs(scaled)))
    assert receipt.mastering.clipped_samples == int(np.count_nonzero(np.abs(scaled) > 1))
    if format_name != "mp3":
        assert sf.info(rendered.path).subtype == {16: "PCM_16", 24: "PCM_24", 32: "FLOAT"}[bits]
    ffprobe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(rendered.path)],
        capture_output=True,
        check=True,
        timeout=120,
    )
    metadata = json.loads(ffprobe.stdout)["streams"][0]
    assert int(metadata["sample_rate"]) == rate and metadata["channels"] == 2
    assert metadata["codec_name"] == (
        f"pcm_s{bits}le"
        if format_name == "wav" and bits != 32
        else "pcm_f32le"
        if format_name == "wav"
        else format_name
    )


@pytest.mark.parametrize("fault", ["identity", "relative", "symlink", "codec", "bytes"])
def test_renderer_refuses_invalid_declaration_before_creating_new_custody(
    tmp_path: Path,
    fault: str,
) -> None:
    """Invalid admission parameters cannot overwrite an existing owner's file."""
    previous = tmp_path / "previous.wav"
    previous.write_bytes(b"existing owner file")
    workspace = tmp_path / "new"
    operation = "a" * 32
    seconds, bound = 10, 2**20
    if fault == "identity":
        operation = "bad-operation"
    elif fault == "relative":
        workspace = Path("unapproved-relative-output")
    elif fault == "symlink":
        workspace.symlink_to(previous)
    elif fault == "codec":
        seconds = 0
    else:
        bound = 44
    with pytest.raises(ValueError):
        render_studio_export(
            operation,
            manifest(),
            workspace,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=bound,
            codec_seconds=seconds,
        )
    assert previous.read_bytes() == b"existing owner file"
    assert not (tmp_path / "new/master.wav").exists()


def test_existing_workspace_and_failed_encoder_preserve_named_partial_custody(
    tmp_path: Path,
) -> None:
    """A real refused codec leaves its master/log and never replaces existing workspace files."""
    workspace = tmp_path / "existing"
    workspace.mkdir()
    old = workspace / "master.wav"
    old.write_bytes(b"original partial")
    with pytest.raises(FileExistsError):
        render_studio_export(
            "a" * 32,
            manifest(),
            workspace,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=2**20,
            codec_seconds=120,
        )
    assert old.read_bytes() == b"original partial"
    failed = tmp_path / "codec-refused"
    with pytest.raises(StudioExportRenderError):
        render_studio_export(
            "b" * 32,
            manifest(format_name="flac"),
            failed,
            checkpoint=bounded_checkpoint(),
            max_master_bytes=2**20,
            codec_seconds=120,
            ffmpeg="/usr/bin/false",
        )
    assert (failed / "master.wav").is_file() and (failed / "encoder.log").is_file()
    assert not (failed / "encoded.flac").exists()
    assert old.read_bytes() == b"original partial"
