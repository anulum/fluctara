# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-memory PCM WAV stream
"""Encode block-rendered audio as a stereo or mono WAV with bounded memory.

A renderer supplies a factory that returns a fresh iterator over consecutive blocks of
samples. The stream reads the signal twice: once when it is measured, to find each
channel's peak and to prove the renderer produces exactly the declared number of frames,
and once while it is encoded. Neither pass holds more than one block, so memory does not
grow with duration. Measuring happens before any byte is sent, so a renderer defect is
reported as an error instead of a truncated file.

The sample formats match :func:`fluctara.audio.synthesizer.stereo_to_wav_bytes`. With a
``peak``, each channel is scaled so its largest absolute sample equals it (a silent
channel is left silent), or with ``linked=True`` every channel shares the scale of the
loudest one so interaural level differences survive; without a ``peak`` samples are
written at their rendered level. Samples are converted to 32-bit float, then written as
16-bit PCM (× 32 767, clipped, truncated), 24-bit PCM (× 8 388 607, clipped, truncated)
or 32-bit IEEE float (clipped to ±1). Mono input is written as two identical channels
unless ``output_channels=1`` asks for a mono file. An
optional RIFF ``info_chunk`` (see :func:`fluctara.audio.tagging.riff_info_chunk`) is written
between ``fmt `` and ``data``, as :func:`~fluctara.audio.synthesizer.stereo_to_wav_bytes`
writes it.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

#: Largest block a renderer should yield; about 1.5 s at 44.1 kHz.
BLOCK_FRAMES = 1 << 16

_STEREO = 2
_HEADER_BYTES = 44
_MAX_DATA_BYTES = 0xFFFF_FFFF - (_HEADER_BYTES - 8)

BitDepth = Literal[16, 24, 32]

BlockFactory = Callable[[], Iterator[npt.NDArray[np.float64]]]


def wav_content_length(frame_count: int, output_channels: int, bit_depth: int) -> int:
    """Return the size in bytes of a WAV of ``frame_count`` frames without an info chunk."""
    return _HEADER_BYTES + frame_count * output_channels * (bit_depth // 8)


def fits_wav(frame_count: int, output_channels: int, bit_depth: int) -> bool:
    """Return whether ``frame_count`` frames fit the 4 GiB RIFF size limit."""
    return frame_count * output_channels * (bit_depth // 8) <= _MAX_DATA_BYTES


class RendererContractError(RuntimeError):
    """A block renderer yielded a shape or a frame count other than it declared."""


@dataclass(frozen=True)
class PcmWavStream:
    """A measured WAV ready to be encoded."""

    sample_rate: int
    frame_count: int
    channels: int
    peak: float | None
    scales: tuple[float, ...]
    blocks: BlockFactory
    bit_depth: BitDepth = 16
    info_chunk: bytes = b""
    output_channels: Literal[1, 2] = 2

    @classmethod
    def measure(
        cls,
        *,
        sample_rate: int,
        frame_count: int,
        channels: int,
        peak: float | None,
        blocks: BlockFactory,
        linked: bool = False,
        bit_depth: BitDepth = 16,
        info_chunk: bytes = b"",
        output_channels: Literal[1, 2] = 2,
    ) -> PcmWavStream:
        """Validate the declaration, read the signal once and return the encodable stream.

        ``blocks`` must return a fresh iterator whose blocks have shape
        ``(channels, frames)`` and whose frames sum to ``frame_count``, and it must
        produce the same samples on every call.
        """
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if frame_count < 1:
            raise ValueError("frame_count must be at least 1")
        if channels not in (1, 2):
            raise ValueError("channels must be 1 or 2")
        if peak is not None and not (math.isfinite(peak) and 0.0 < peak <= 1.0):
            raise ValueError("peak must be in (0, 1]")
        if bit_depth not in (16, 24, 32):
            raise ValueError("bit_depth must be 16, 24 or 32")
        if output_channels not in (1, 2) or output_channels < channels:
            raise ValueError("output_channels must be 1 or 2 and hold every input channel")
        if frame_count * output_channels * (bit_depth // 8) + len(info_chunk) > _MAX_DATA_BYTES:
            raise ValueError("frame_count exceeds the 4 GiB RIFF size limit")
        maxima = np.zeros(channels, dtype=np.float64)
        for block in _checked_blocks(blocks, channels, frame_count):
            np.maximum(maxima, np.max(np.abs(block), axis=1), out=maxima)
        if not np.all(np.isfinite(maxima)):
            raise RendererContractError("renderer produced a non-finite sample")
        if peak is None:
            scales = (1.0,) * channels
        else:
            if linked:
                maxima = np.full(channels, float(np.max(maxima)), dtype=np.float64)
            scales = tuple(peak / value if value > 0.0 else 1.0 for value in maxima.tolist())
        return cls(
            sample_rate,
            frame_count,
            channels,
            peak,
            scales,
            blocks,
            bit_depth,
            info_chunk,
            output_channels,
        )

    @property
    def content_length(self) -> int:
        """Return the exact size of the encoded file in bytes."""
        return _HEADER_BYTES + len(self.info_chunk) + self.frame_count * self._block_align

    @property
    def _block_align(self) -> int:
        """Return the bytes of one output frame at this stream's bit depth."""
        return self.output_channels * (self.bit_depth // 8)

    def header(self) -> bytes:
        """Return the RIFF/WAVE header: 44 bytes plus the optional info chunk."""
        data_size = self.frame_count * self._block_align
        block_align = self._block_align
        return (
            b"RIFF"
            + struct.pack("<I", 36 + len(self.info_chunk) + data_size)
            + b"WAVE"
            + b"fmt "
            + struct.pack(
                "<IHHIIHH",
                16,
                3 if self.bit_depth == 32 else 1,
                self.output_channels,
                self.sample_rate,
                self.sample_rate * block_align,
                block_align,
                self.bit_depth,
            )
            + self.info_chunk
            + b"data"
            + struct.pack("<I", data_size)
        )

    def iter_bytes(self) -> Iterator[bytes]:
        """Yield the header, then the encoded samples one block at a time."""
        yield self.header()
        scales = np.asarray(self.scales, dtype=np.float64)[:, np.newaxis]
        for block in _checked_blocks(self.blocks, self.channels, self.frame_count):
            scaled = (block * scales).astype(np.float32)
            if self.output_channels == 1:
                yield _encode(scaled[0], self.bit_depth)
                continue
            interleaved = np.empty(scaled.shape[1] * _STEREO, dtype=np.float32)
            interleaved[0::2] = scaled[0]
            interleaved[1::2] = scaled[-1]
            yield _encode(interleaved, self.bit_depth)


def _encode(interleaved: npt.NDArray[np.float32], bit_depth: BitDepth) -> bytes:
    """Encode interleaved float32 samples at ``bit_depth`` like ``stereo_to_wav_bytes``."""
    if bit_depth == 16:
        return np.clip(interleaved * 32767, -32768, 32767).astype("<i2").tobytes()
    if bit_depth == 24:
        clipped = np.clip(interleaved * 8388607.0, -8388608.0, 8388607.0).astype(np.int32)
        raw = clipped.astype(np.uint32) & 0xFFFFFF
        packed = np.empty((raw.size, 3), dtype=np.uint8)
        packed[:, 0] = raw & 0xFF
        packed[:, 1] = (raw >> 8) & 0xFF
        packed[:, 2] = (raw >> 16) & 0xFF
        return packed.tobytes()
    return np.clip(interleaved, -1.0, 1.0).astype("<f4").tobytes()


def _checked_blocks(
    blocks: BlockFactory, channels: int, frame_count: int
) -> Iterator[npt.NDArray[np.float64]]:
    """Yield the renderer's blocks, enforcing shape and the declared frame total."""
    produced = 0
    for block in blocks():
        if block.ndim != 2 or block.shape[0] != channels or not 0 < block.shape[1] <= BLOCK_FRAMES:
            raise RendererContractError(
                f"renderer block shape {block.shape} does not fit ({channels}, <= {BLOCK_FRAMES})"
            )
        produced += block.shape[1]
        if produced > frame_count:
            raise RendererContractError(
                f"renderer produced more than the declared {frame_count} frames"
            )
        yield block
    if produced != frame_count:
        raise RendererContractError(f"renderer produced {produced} frames, declared {frame_count}")


__all__ = [
    "BLOCK_FRAMES",
    "BitDepth",
    "BlockFactory",
    "PcmWavStream",
    "RendererContractError",
    "fits_wav",
    "wav_content_length",
]
