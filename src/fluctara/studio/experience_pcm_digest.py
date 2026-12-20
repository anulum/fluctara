# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Decoded canonical PCM SHA-256 verification for portable experience media
"""Verify decoded WAV and FLAC PCM digests against signed portable experience receipts.

ZIP member SHA-256 proves only that container bytes match the signed manifest.
When an archive carries lossless PCM media (``audio.wav`` standalone or inside
an audiovisual bundle, or ``audio.flac``), this module reads the stored member
through :class:`zipfile.ZipFile`, parses or decodes the audio stream in bounded
memory chunks, and confirms that the raw quantised master samples hash to
``ExperienceReceipt.canonical_pcm_sha256``.
"""

from __future__ import annotations

import hashlib
import struct
import zipfile
from collections.abc import Callable
from io import BytesIO
from typing import IO, Any, Literal, cast

import numpy as np
import soundfile as sf

from fluctara.studio.experience_archive import ExperienceArchive

_CHUNK_BYTES = 65_536
_FLAC_BLOCK_FRAMES = 16_384


class ExperiencePcmDigestError(ValueError):
    """Decoded audio samples or PCM headers do not match the signed receipt."""


def _read_exact(
    source: IO[bytes],
    size: int,
    checkpoint: Callable[[], None] | None,
) -> bytes:
    """Read ``size`` exact bytes while honouring caller cancellation."""
    if checkpoint is not None:
        checkpoint()
    data = source.read(size)
    if len(data) != size:
        raise ExperiencePcmDigestError("Experience WAV stream is truncated")
    return data


def _skip_bytes(
    source: IO[bytes],
    size: int,
    checkpoint: Callable[[], None] | None,
) -> None:
    """Advance past ``size`` non-audio RIFF chunk bytes in bounded reads."""
    remaining = size
    while remaining > 0:
        chunk = _read_exact(source, min(_CHUNK_BYTES, remaining), checkpoint)
        remaining -= len(chunk)


def verify_wav_pcm_sha256(
    source: IO[bytes],
    *,
    sample_rate_hz: int,
    frame_count: int,
    channels: int,
    master_bit_depth: Literal[16, 24, 32],
    expected_pcm_sha256: str,
    checkpoint: Callable[[], None] | None = None,
) -> str:
    """Verify a RIFF WAVE stream's PCM format and canonical ``data`` SHA-256.

    Parameters
    ----------
    source : IO[bytes]
        Seekable byte stream positioned anywhere in the WAV file.
    sample_rate_hz : int
        Declared sample rate in hertz from ``ExperienceReceipt``.
    frame_count : int
        Declared stereo PCM frame count from ``ExperienceReceipt``.
    channels : int
        Declared channel count (``2`` for portable experiences).
    master_bit_depth : Literal[16, 24, 32]
        Declared master sample precision (16/24-bit integer PCM or 32-bit IEEE float).
    expected_pcm_sha256 : str
        Lowercase hexadecimal SHA-256 recorded in ``receipt.canonical_pcm_sha256``.
    checkpoint : Callable[[], None] | None
        Cooperative deadline/cancellation callback.
        Optional.

    Returns
    -------
    str
        Verified lowercase hexadecimal SHA-256 of the canonical PCM payload.

    Raises
    ------
    ExperiencePcmDigestError
        WAV container, ``fmt `` declaration, ``data`` length or PCM SHA-256 differs.
    """
    source.seek(0, 2)
    total_bytes = source.tell()
    if total_bytes < 44:
        raise ExperiencePcmDigestError("Experience WAV file is shorter than a RIFF header")
    source.seek(0)
    riff_header = _read_exact(source, 12, checkpoint)
    riff_id, riff_size, wave_id = struct.unpack("<4sI4s", riff_header)
    if riff_id != b"RIFF" or wave_id != b"WAVE" or riff_size + 8 != total_bytes:
        raise ExperiencePcmDigestError("Experience WAV RIFF framing is invalid")

    expected_format_tag = 3 if master_bit_depth == 32 else 1
    expected_block_align = channels * (master_bit_depth // 8)
    expected_byte_rate = sample_rate_hz * expected_block_align
    expected_data_bytes = frame_count * expected_block_align

    fmt_verified = False
    pcm_digest: str | None = None

    while source.tell() < total_bytes:
        chunk_header = _read_exact(source, 8, checkpoint)
        chunk_id, chunk_size = struct.unpack("<4sI", chunk_header)
        if source.tell() + chunk_size > total_bytes:
            raise ExperiencePcmDigestError("Experience WAV chunk exceeds file bounds")
        if chunk_id == b"fmt ":
            if fmt_verified or chunk_size < 16:
                raise ExperiencePcmDigestError("Experience WAV fmt chunk is duplicate or short")
            fmt_body = _read_exact(source, 16, checkpoint)
            (
                format_tag,
                wav_channels,
                wav_rate,
                byte_rate,
                block_align,
                bits_per_sample,
            ) = struct.unpack("<HHIIHH", fmt_body)
            if (
                format_tag != expected_format_tag
                or wav_channels != channels
                or wav_rate != sample_rate_hz
                or byte_rate != expected_byte_rate
                or block_align != expected_block_align
                or bits_per_sample != master_bit_depth
            ):
                raise ExperiencePcmDigestError(
                    "Experience WAV format parameters differ from receipt"
                )
            if chunk_size > 16:
                _skip_bytes(source, chunk_size - 16, checkpoint)
            fmt_verified = True
        elif chunk_id == b"data":
            if not fmt_verified or pcm_digest is not None:
                raise ExperiencePcmDigestError("Experience WAV data chunk precedes fmt or repeats")
            if chunk_size != expected_data_bytes:
                raise ExperiencePcmDigestError(
                    "Experience WAV data byte length differs from declared frames"
                )
            hasher = hashlib.sha256()
            remaining = chunk_size
            while remaining > 0:
                block = _read_exact(source, min(_CHUNK_BYTES, remaining), checkpoint)
                hasher.update(block)
                remaining -= len(block)
            pcm_digest = hasher.hexdigest()
        else:
            _skip_bytes(source, chunk_size, checkpoint)

        if chunk_size % 2 == 1 and source.tell() < total_bytes:
            _skip_bytes(source, 1, checkpoint)

    if pcm_digest is None:
        raise ExperiencePcmDigestError("Experience WAV file contains no data chunk")
    if pcm_digest != expected_pcm_sha256:
        raise ExperiencePcmDigestError(
            "Experience WAV decoded PCM digest differs from signed receipt"
        )
    return pcm_digest


def verify_flac_pcm_sha256(
    source: IO[bytes],
    *,
    sample_rate_hz: int,
    frame_count: int,
    channels: int,
    master_bit_depth: Literal[16, 24, 32],
    expected_pcm_sha256: str,
    checkpoint: Callable[[], None] | None = None,
) -> str:
    """Decode a lossless FLAC stream in bounded blocks and verify ``canonical_pcm_sha256``.

    Parameters
    ----------
    source : IO[bytes]
        Seekable FLAC byte stream.
    sample_rate_hz : int
        Declared sample rate in hertz from ``ExperienceReceipt``.
    frame_count : int
        Declared stereo PCM frame count from ``ExperienceReceipt``.
    channels : int
        Declared channel count (``2``).
    master_bit_depth : Literal[16, 24, 32]
        Declared integer master precision (``16`` or ``24`` for FLAC).
    expected_pcm_sha256 : str
        Lowercase hexadecimal SHA-256 recorded in ``receipt.canonical_pcm_sha256``.
    checkpoint : Callable[[], None] | None
        Cooperative deadline/cancellation callback.
        Optional.

    Returns
    -------
    str
        Verified lowercase hexadecimal SHA-256 of the reconstructed canonical PCM bytes.

    Raises
    ------
    ExperiencePcmDigestError
        FLAC stream is malformed, parameters differ, or decoded PCM SHA-256 mismatches.
    """
    if master_bit_depth not in (16, 24):
        raise ExperiencePcmDigestError("Experience FLAC requires a 16-bit or 24-bit integer master")
    source.seek(0)
    expected_subtype = "PCM_16" if master_bit_depth == 16 else "PCM_24"
    try:
        # soundfile reads file objects; its annotation lists only paths and descriptors.
        flac_file = sf.SoundFile(cast(Any, source))
    except Exception as exc:
        raise ExperiencePcmDigestError("Experience FLAC stream could not be opened") from exc

    with flac_file:
        if (
            flac_file.format != "FLAC"
            or flac_file.subtype != expected_subtype
            or flac_file.samplerate != sample_rate_hz
            or flac_file.channels != channels
            or flac_file.frames != frame_count
        ):
            raise ExperiencePcmDigestError(
                "Experience FLAC stream metadata differs from signed receipt"
            )
        hasher = hashlib.sha256()
        decoded_frames = 0
        while decoded_frames < frame_count:
            if checkpoint is not None:
                checkpoint()
            step = min(_FLAC_BLOCK_FRAMES, frame_count - decoded_frames)
            try:
                if master_bit_depth == 16:
                    block16 = flac_file.read(frames=step, dtype="int16", always_2d=True)
                    got = int(block16.shape[0])
                    hasher.update(block16.reshape(-1).astype("<i2").tobytes())
                else:
                    block32 = flac_file.read(frames=step, dtype="int32", always_2d=True)
                    got = int(block32.shape[0])
                    shifted = (block32.reshape(-1).astype(np.uint32) >> 8) & 0xFFFFFF
                    packed = np.empty((shifted.size, 3), dtype=np.uint8)
                    packed[:, 0] = shifted & 0xFF
                    packed[:, 1] = (shifted >> 8) & 0xFF
                    packed[:, 2] = (shifted >> 16) & 0xFF
                    hasher.update(packed.tobytes())
            except Exception as exc:
                raise ExperiencePcmDigestError("Experience FLAC frame decoding failed") from exc
            if got <= 0:
                raise ExperiencePcmDigestError(
                    "Experience FLAC stream ended before declared frames"
                )
            decoded_frames += got

    digest = hasher.hexdigest()
    if digest != expected_pcm_sha256:
        raise ExperiencePcmDigestError(
            "Experience FLAC decoded PCM digest differs from signed receipt"
        )
    return digest


def verify_media_bytes_pcm_sha256(
    media_bytes: bytes,
    *,
    media_format: Literal["wav", "flac"],
    sample_rate_hz: int,
    frame_count: int,
    channels: int,
    master_bit_depth: Literal[16, 24, 32],
    expected_pcm_sha256: str,
    checkpoint: Callable[[], None] | None = None,
) -> str:
    """Verify in-memory WAV or FLAC bytes against ``expected_pcm_sha256``."""
    buf = BytesIO(media_bytes)
    if media_format == "wav":
        return verify_wav_pcm_sha256(
            buf,
            sample_rate_hz=sample_rate_hz,
            frame_count=frame_count,
            channels=channels,
            master_bit_depth=master_bit_depth,
            expected_pcm_sha256=expected_pcm_sha256,
            checkpoint=checkpoint,
        )
    return verify_flac_pcm_sha256(
        buf,
        sample_rate_hz=sample_rate_hz,
        frame_count=frame_count,
        channels=channels,
        master_bit_depth=master_bit_depth,
        expected_pcm_sha256=expected_pcm_sha256,
        checkpoint=checkpoint,
    )


def verify_archive_pcm_sha256(
    source: IO[bytes],
    archive: ExperienceArchive,
    *,
    checkpoint: Callable[[], None] | None = None,
) -> bool:
    """Verify the canonical PCM SHA-256 of ``audio.wav`` or ``audio.flac`` inside ``source``.

    Parameters
    ----------
    source : IO[bytes]
        Seekable verified stored ZIP archive stream.
    archive : ExperienceArchive
        Previously verified archive metadata and manifest.
    checkpoint : Callable[[], None] | None
        Cooperative deadline/cancellation callback.
        Optional.

    Returns
    -------
    bool
        ``True`` when lossless WAV or FLAC PCM was decoded and matched
        ``canonical_pcm_sha256``, or ``False`` for lossy MP3 archives.

    Raises
    ------
    ExperiencePcmDigestError
        ZIP directory is invalid, the audio member is missing or compressed, or
        decoded PCM samples, headers or container magic do not match the receipt.
    """
    fmt = archive.receipt.settings.format
    if fmt == "mp3":
        return False
    target_name = "audio.flac" if fmt == "flac" else "audio.wav"

    source.seek(0)
    try:
        with zipfile.ZipFile(source, "r") as zf:
            try:
                info = zf.getinfo(target_name)
            except KeyError as exc:
                raise ExperiencePcmDigestError(
                    "Experience archive is missing its audio member"
                ) from exc
            if info.compress_type != zipfile.ZIP_STORED:
                raise ExperiencePcmDigestError(
                    "Experience lossless audio member must be stored uncompressed"
                )
            with zf.open(info, "r") as member:
                if target_name == "audio.wav":
                    verify_wav_pcm_sha256(
                        member,
                        sample_rate_hz=archive.receipt.sample_rate_hz,
                        frame_count=archive.receipt.frame_count,
                        channels=archive.receipt.channels,
                        master_bit_depth=archive.receipt.master_bit_depth,
                        expected_pcm_sha256=archive.receipt.canonical_pcm_sha256,
                        checkpoint=checkpoint,
                    )
                    return True
                verify_flac_pcm_sha256(
                    member,
                    sample_rate_hz=archive.receipt.sample_rate_hz,
                    frame_count=archive.receipt.frame_count,
                    channels=archive.receipt.channels,
                    master_bit_depth=archive.receipt.master_bit_depth,
                    expected_pcm_sha256=archive.receipt.canonical_pcm_sha256,
                    checkpoint=checkpoint,
                )
                return True
    except zipfile.BadZipFile as exc:
        raise ExperiencePcmDigestError("Experience archive directory is unavailable") from exc
