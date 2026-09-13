# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-memory PCM WAV stream
"""Encode block-rendered audio as a peak-normalised 16-bit PCM WAV with bounded memory.

A renderer supplies a factory that returns a fresh iterator over consecutive blocks of
samples. The stream reads the signal twice: once when it is measured, to find each
channel's peak and to prove the renderer produces exactly the declared number of frames,
and once while it is encoded. Neither pass holds more than one block, so memory does not
grow with duration. Measuring happens before any byte is sent, so a renderer defect is
reported as an error instead of a truncated file.

The sample format matches :func:`fluctara.audio.synthesizer.stereo_to_wav_bytes`: each
channel is scaled so its largest absolute sample equals ``peak`` (a silent channel is
left silent), or with ``linked=True`` every channel shares the scale of the loudest one
so interaural level differences survive. Samples are converted to 32-bit float,
multiplied by 32 767, clipped and truncated to signed 16-bit. Mono input is written as
two identical channels.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

#: Largest block a renderer should yield; about 1.5 s at 44.1 kHz.
BLOCK_FRAMES = 1 << 16

_OUTPUT_CHANNELS = 2
_BYTES_PER_SAMPLE = 2
_HEADER_BYTES = 44
_MAX_DATA_BYTES = 0xFFFF_FFFF - (_HEADER_BYTES - 8)

BlockFactory = Callable[[], Iterator[npt.NDArray[np.float64]]]


class RendererContractError(RuntimeError):
    """A block renderer yielded a shape or a frame count other than it declared."""


@dataclass(frozen=True)
class PcmWavStream:
    """A measured, peak-normalised stereo 16-bit PCM WAV ready to be encoded."""

    sample_rate: int
    frame_count: int
    channels: int
    peak: float
    scales: tuple[float, ...]
    blocks: BlockFactory

    @classmethod
    def measure(
        cls,
        *,
        sample_rate: int,
        frame_count: int,
        channels: int,
        peak: float,
        blocks: BlockFactory,
        linked: bool = False,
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
        if not (math.isfinite(peak) and 0.0 < peak <= 1.0):
            raise ValueError("peak must be in (0, 1]")
        if frame_count * _OUTPUT_CHANNELS * _BYTES_PER_SAMPLE > _MAX_DATA_BYTES:
            raise ValueError("frame_count exceeds the 4 GiB RIFF size limit")
        maxima = np.zeros(channels, dtype=np.float64)
        for block in _checked_blocks(blocks, channels, frame_count):
            np.maximum(maxima, np.max(np.abs(block), axis=1), out=maxima)
        if not np.all(np.isfinite(maxima)):
            raise RendererContractError("renderer produced a non-finite sample")
        if linked:
            loudest = float(np.max(maxima))
            maxima = np.full(channels, loudest, dtype=np.float64)
        scales = tuple(peak / value if value > 0.0 else 1.0 for value in maxima.tolist())
        return cls(sample_rate, frame_count, channels, peak, scales, blocks)

    @property
    def content_length(self) -> int:
        """Return the exact size of the encoded file in bytes."""
        return _HEADER_BYTES + self.frame_count * _OUTPUT_CHANNELS * _BYTES_PER_SAMPLE

    def header(self) -> bytes:
        """Return the 44-byte RIFF/WAVE header for this stream."""
        data_size = self.frame_count * _OUTPUT_CHANNELS * _BYTES_PER_SAMPLE
        block_align = _OUTPUT_CHANNELS * _BYTES_PER_SAMPLE
        return (
            b"RIFF"
            + struct.pack("<I", 36 + data_size)
            + b"WAVE"
            + b"fmt "
            + struct.pack(
                "<IHHIIHH",
                16,
                1,
                _OUTPUT_CHANNELS,
                self.sample_rate,
                self.sample_rate * block_align,
                block_align,
                _BYTES_PER_SAMPLE * 8,
            )
            + b"data"
            + struct.pack("<I", data_size)
        )

    def iter_bytes(self) -> Iterator[bytes]:
        """Yield the header, then the encoded samples one block at a time."""
        yield self.header()
        scales = np.asarray(self.scales, dtype=np.float64)[:, np.newaxis]
        for block in _checked_blocks(self.blocks, self.channels, self.frame_count):
            scaled = (block * scales).astype(np.float32)
            interleaved = np.empty(scaled.shape[1] * _OUTPUT_CHANNELS, dtype=np.float32)
            interleaved[0::2] = scaled[0]
            interleaved[1::2] = scaled[-1]
            yield np.clip(interleaved * 32767, -32768, 32767).astype("<i2").tobytes()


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


__all__ = ["BLOCK_FRAMES", "BlockFactory", "PcmWavStream", "RendererContractError"]
