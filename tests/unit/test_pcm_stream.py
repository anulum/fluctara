# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-memory PCM WAV stream tests
"""Format, normalisation and renderer-contract tests for :mod:`fluctara.audio.pcm_stream`."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from typing import Literal, cast

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.pcm_stream import (
    BLOCK_FRAMES,
    BlockFactory,
    PcmWavStream,
    RendererContractError,
    fits_wav,
    wav_content_length,
)
from fluctara.audio.synthesizer import stereo_to_wav_bytes

Blocks = list[npt.NDArray[np.float64]]


def _factory(blocks: Blocks) -> BlockFactory:
    """Return a factory that replays ``blocks`` on every call."""

    def replay() -> Iterator[npt.NDArray[np.float64]]:
        """Yield the fixed blocks."""
        yield from blocks

    return replay


def _encode(stream: PcmWavStream) -> bytes:
    """Collect the whole encoded file."""
    return b"".join(stream.iter_bytes())


def _measure(blocks: Blocks, *, channels: int, frames: int, peak: float = 0.85) -> PcmWavStream:
    """Measure a stream at 8 kHz over fixed blocks."""
    return PcmWavStream.measure(
        sample_rate=8000,
        frame_count=frames,
        channels=channels,
        peak=peak,
        blocks=_factory(blocks),
    )


def test_stereo_stream_is_byte_identical_to_the_in_memory_encoder() -> None:
    """Streaming two blocks yields exactly what the in-memory encoder writes for the same data."""
    rng = np.random.default_rng(7)
    signal = rng.normal(0.0, 1.0, (2, 1500))
    stream = _measure([signal[:, :1000], signal[:, 1000:]], channels=2, frames=1500)

    left = (signal[0] / np.max(np.abs(signal[0])) * 0.85).astype(np.float32)
    right = (signal[1] / np.max(np.abs(signal[1])) * 0.85).astype(np.float32)

    assert _encode(stream) == stereo_to_wav_bytes(left, right, 8000, 16)


@pytest.mark.parametrize("bit_depth", [16, 24, 32])
def test_info_chunk_is_written_like_the_in_memory_encoder(bit_depth: Literal[16, 24, 32]) -> None:
    """An info chunk sits between fmt and data, counts in the sizes and matches byte for byte."""
    chunk = b"LIST" + struct.pack("<I", 12) + b"INFOINAM" + struct.pack("<I", 0)
    signal = np.random.default_rng(3).uniform(-0.9, 0.9, (2, 900))
    stream = PcmWavStream.measure(
        sample_rate=8000,
        frame_count=900,
        channels=2,
        peak=None,
        blocks=_factory([signal]),
        bit_depth=bit_depth,
        info_chunk=chunk,
    )
    expected = stereo_to_wav_bytes(
        signal[0].astype(np.float32), signal[1].astype(np.float32), 8000, bit_depth, chunk
    )
    assert _encode(stream) == expected
    assert stream.content_length == len(expected)


def test_info_chunk_counts_towards_the_riff_size_limit() -> None:
    """A declaration that fits alone but not with its info chunk is refused."""
    frames = (0xFFFF_FFFF - 36) // 4
    with pytest.raises(ValueError, match="4 GiB"):
        PcmWavStream.measure(
            sample_rate=8000,
            frame_count=frames,
            channels=2,
            peak=None,
            blocks=_factory([]),
            info_chunk=b"LIST" + bytes(12),
        )


def test_mono_stream_writes_two_identical_channels() -> None:
    """A mono renderer produces a stereo file whose channels match sample for sample."""
    stream = _measure([np.sin(np.arange(400.0))[np.newaxis, :]], channels=1, frames=400)
    samples = np.frombuffer(_encode(stream)[44:], dtype="<i2").reshape(-1, 2)
    assert samples.shape == (400, 2)
    assert np.array_equal(samples[:, 0], samples[:, 1])


@pytest.mark.parametrize("bit_depth", [16, 24, 32])
def test_mono_output_writes_one_channel(bit_depth: Literal[16, 24, 32]) -> None:
    """With one output channel the file declares mono and holds the input samples once."""
    signal = 0.5 * np.sin(np.arange(400.0))[np.newaxis, :]
    mono = PcmWavStream.measure(
        sample_rate=8000,
        frame_count=400,
        channels=1,
        output_channels=1,
        peak=None,
        blocks=_factory([signal]),
        bit_depth=bit_depth,
    )
    stereo = PcmWavStream.measure(
        sample_rate=8000,
        frame_count=400,
        channels=1,
        peak=None,
        blocks=_factory([signal]),
        bit_depth=bit_depth,
    )
    data = b"".join(mono.iter_bytes())
    width = bit_depth // 8
    assert len(data) == mono.content_length == wav_content_length(400, 1, bit_depth)
    assert struct.unpack("<HHIIHH", data[20:36]) == (
        3 if bit_depth == 32 else 1,
        1,
        8000,
        8000 * width,
        width,
        bit_depth,
    )
    stereo_frames = np.frombuffer(b"".join(stereo.iter_bytes())[44:], dtype=np.uint8)
    assert data[44:] == stereo_frames.reshape(-1, 2 * width)[:, :width].tobytes()


def test_mono_output_refuses_more_than_one_input_channel() -> None:
    """A mono file cannot hold a stereo render, and only one or two output channels exist."""
    for channels, output in ((2, 1), (1, 3)):
        with pytest.raises(ValueError, match="output_channels must be 1 or 2"):
            PcmWavStream.measure(
                sample_rate=8000,
                frame_count=4,
                channels=channels,
                output_channels=cast(Literal[1, 2], output),
                peak=None,
                blocks=_factory([np.ones((channels, 4))]),
            )


def test_wav_size_helpers_follow_the_header_and_the_riff_limit() -> None:
    """Sizes add the 44-byte header; the limit counts data bytes of every output channel."""
    assert wav_content_length(10, 2, 24) == 44 + 60
    # 4 GiB less the 36 header bytes the RIFF size field also counts: 4 294 967 259 data bytes.
    assert fits_wav(1_073_741_814, 2, 16)
    assert not fits_wav(1_073_741_815, 2, 16)
    assert fits_wav(1_073_741_814, 1, 32)
    assert not fits_wav(1_073_741_815, 1, 32)


def test_each_channel_is_normalised_to_the_peak_independently() -> None:
    """A quiet channel is raised to the same peak as a loud one."""
    loud = np.linspace(-4.0, 4.0, 200)
    quiet = np.linspace(-0.01, 0.01, 200)
    stream = _measure([np.stack((loud, quiet))], channels=2, frames=200, peak=0.5)
    samples = np.frombuffer(_encode(stream)[44:], dtype="<i2").reshape(-1, 2)
    expected = int(np.float32(0.5) * 32767)
    assert int(np.max(np.abs(samples[:, 0]))) == expected
    assert int(np.max(np.abs(samples[:, 1]))) == expected


def test_linked_normalisation_keeps_the_level_difference_between_channels() -> None:
    """With ``linked`` the loudest channel reaches the peak and the other keeps its ratio."""
    loud = np.linspace(-4.0, 4.0, 200)
    quiet = np.linspace(-1.0, 1.0, 200)
    stream = PcmWavStream.measure(
        sample_rate=8000,
        frame_count=200,
        channels=2,
        peak=0.8,
        blocks=_factory([np.stack((loud, quiet))]),
        linked=True,
    )
    assert stream.scales == (0.2, 0.2)
    samples = np.frombuffer(_encode(stream)[44:], dtype="<i2").reshape(-1, 2)
    assert int(np.max(np.abs(samples[:, 0]))) == int(np.float32(0.8) * 32767)
    assert int(np.max(np.abs(samples[:, 1]))) == int(np.float32(0.2) * 32767)


def test_silent_channel_stays_silent() -> None:
    """A channel without signal is not divided by zero and is written as silence."""
    stream = _measure([np.zeros((1, 64))], channels=1, frames=64)
    assert stream.scales == (1.0,)
    assert set(np.frombuffer(_encode(stream)[44:], dtype="<i2").tolist()) == {0}


def test_header_declares_stereo_sixteen_bit_pcm_and_the_exact_length() -> None:
    """The RIFF header matches the encoded size before any sample is rendered."""
    stream = _measure([np.ones((1, 300))], channels=1, frames=300)
    encoded = _encode(stream)
    assert len(encoded) == stream.content_length == 44 + 300 * 4
    riff, riff_size, wave, fmt, fmt_size = struct.unpack("<4sI4s4sI", encoded[:20])
    audio_format, channels, rate, byte_rate, align, bits = struct.unpack("<HHIIHH", encoded[20:36])
    data, data_size = struct.unpack("<4sI", encoded[36:44])
    assert (riff, wave, fmt, data) == (b"RIFF", b"WAVE", b"fmt ", b"data")
    assert (riff_size, fmt_size, data_size) == (len(encoded) - 8, 16, 1200)
    assert (audio_format, channels, rate, byte_rate, align, bits) == (1, 2, 8000, 32000, 4, 16)


def test_encoding_twice_yields_the_same_bytes() -> None:
    """A measured stream can be encoded again, for example for a retried download."""
    stream = _measure([np.cos(np.arange(128.0))[np.newaxis, :]], channels=1, frames=128)
    assert _encode(stream) == _encode(stream)


def test_measure_rejects_a_non_positive_sample_rate() -> None:
    """A WAV needs a positive sample rate."""
    with pytest.raises(ValueError, match="sample_rate must be positive"):
        PcmWavStream.measure(
            sample_rate=0, frame_count=1, channels=1, peak=0.5, blocks=_factory([])
        )


def test_measure_rejects_an_empty_declaration() -> None:
    """A stream declares at least one frame."""
    with pytest.raises(ValueError, match="frame_count must be at least 1"):
        _measure([], channels=1, frames=0)


def test_measure_rejects_a_channel_count_other_than_mono_or_stereo() -> None:
    """Only mono and stereo renderers are supported."""
    with pytest.raises(ValueError, match="channels must be 1 or 2"):
        _measure([np.ones((3, 4))], channels=3, frames=4)


def test_measure_rejects_a_peak_outside_the_unit_interval() -> None:
    """The target peak is a fraction of full scale."""
    for peak in (0.0, 1.5, float("nan")):
        with pytest.raises(ValueError, match="peak must be in"):
            _measure([np.ones((1, 4))], channels=1, frames=4, peak=peak)


def test_measure_rejects_a_duration_beyond_the_riff_size_limit() -> None:
    """A RIFF data chunk cannot describe more than 4 GiB."""
    with pytest.raises(ValueError, match="4 GiB RIFF size limit"):
        _measure([], channels=1, frames=2**30)


def test_block_with_the_wrong_channel_count_is_a_contract_error() -> None:
    """A stereo block from a renderer declared mono is refused."""
    with pytest.raises(RendererContractError, match="does not fit"):
        _measure([np.ones((2, 4))], channels=1, frames=4)


def test_one_dimensional_block_is_a_contract_error() -> None:
    """Blocks are two-dimensional ``(channels, frames)`` arrays."""
    with pytest.raises(RendererContractError, match="does not fit"):
        _measure([np.ones(4)], channels=1, frames=4)


def test_empty_block_is_a_contract_error() -> None:
    """A renderer never yields a block without frames."""
    with pytest.raises(RendererContractError, match="does not fit"):
        _measure([np.ones((1, 0)), np.ones((1, 4))], channels=1, frames=4)


def test_block_larger_than_the_block_limit_is_a_contract_error() -> None:
    """Blocks are bounded so memory stays bounded."""
    with pytest.raises(RendererContractError, match="does not fit"):
        _measure([np.ones((1, BLOCK_FRAMES + 1))], channels=1, frames=BLOCK_FRAMES + 1)


def test_renderer_that_overruns_its_declaration_is_stopped() -> None:
    """Rendering stops at the first block that passes the declared frame count."""
    with pytest.raises(RendererContractError, match="more than the declared 6 frames"):
        _measure([np.ones((1, 4)), np.ones((1, 4))], channels=1, frames=6)


def test_renderer_that_falls_short_of_its_declaration_is_refused() -> None:
    """A short render would contradict the header, so measuring fails."""
    with pytest.raises(RendererContractError, match="produced 4 frames, declared 6"):
        _measure([np.ones((1, 4))], channels=1, frames=6)


def test_non_finite_sample_is_refused_before_encoding() -> None:
    """NaN or infinity cannot be normalised, so the stream is never produced."""
    with pytest.raises(RendererContractError, match="non-finite sample"):
        _measure([np.array([[0.0, np.inf, 1.0]])], channels=1, frames=3)


def test_renderer_that_changes_between_passes_fails_while_encoding() -> None:
    """A renderer that yields fewer frames the second time is caught, not silently truncated."""
    calls = 0

    def unstable() -> Iterator[npt.NDArray[np.float64]]:
        """Yield two blocks on the first call and one afterwards."""
        nonlocal calls
        calls += 1
        yield np.ones((1, 4))
        if calls == 1:
            yield np.ones((1, 4))

    stream = PcmWavStream.measure(
        sample_rate=8000, frame_count=8, channels=1, peak=0.5, blocks=unstable
    )
    with pytest.raises(RendererContractError, match="produced 4 frames, declared 8"):
        _encode(stream)


def _unnormalised(signal: npt.NDArray[np.float64], bit_depth: Literal[16, 24, 32]) -> PcmWavStream:
    """Measure ``signal`` in two blocks at its rendered level and ``bit_depth``."""
    return PcmWavStream.measure(
        sample_rate=8000,
        frame_count=signal.shape[1],
        channels=2,
        peak=None,
        blocks=_factory([signal[:, :700], signal[:, 700:]]),
        bit_depth=bit_depth,
    )


def test_unnormalised_sixteen_bit_matches_the_in_memory_encoder() -> None:
    """Without a peak, samples keep their level and over-range samples are clipped."""
    signal = np.random.default_rng(3).uniform(-1.2, 1.2, (2, 1500))
    expected = stereo_to_wav_bytes(
        signal[0].astype(np.float32), signal[1].astype(np.float32), 8000, 16
    )
    assert _encode(_unnormalised(signal, 16)) == expected


def test_twenty_four_bit_stream_matches_the_in_memory_encoder() -> None:
    """24-bit PCM is packed exactly as the in-memory encoder packs it."""
    signal = np.random.default_rng(4).uniform(-1.2, 1.2, (2, 1500))
    expected = stereo_to_wav_bytes(
        signal[0].astype(np.float32), signal[1].astype(np.float32), 8000, 24
    )
    stream = _unnormalised(signal, 24)
    assert stream.content_length == 44 + 1500 * 6
    assert _encode(stream) == expected


def test_thirty_two_bit_float_stream_matches_the_in_memory_encoder() -> None:
    """32-bit output is IEEE float (format tag 3), clipped to full scale."""
    signal = np.random.default_rng(5).uniform(-1.2, 1.2, (2, 1500))
    expected = stereo_to_wav_bytes(
        signal[0].astype(np.float32), signal[1].astype(np.float32), 8000, 32
    )
    encoded = _encode(_unnormalised(signal, 32))
    assert struct.unpack("<H", encoded[20:22]) == (3,)
    assert encoded == expected


def test_measure_rejects_an_unsupported_bit_depth() -> None:
    """Only 16-, 24- and 32-bit output exists."""
    with pytest.raises(ValueError, match="bit_depth must be 16, 24 or 32"):
        PcmWavStream.measure(
            sample_rate=8000,
            frame_count=4,
            channels=1,
            peak=0.5,
            blocks=_factory([np.ones((1, 4))]),
            bit_depth=cast(Literal[16, 24, 32], 8),
        )
