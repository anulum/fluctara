# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded streaming render of a governed ambient source
"""Render a span of any length in bounded blocks, holding one block at a time.

The authoritative build seam accepts at most two million frames per call — about
forty-one seconds at 48 kHz — and that cap is deliberate: it bounds how much a
single request can make the process allocate. A session lasting hours, and a
pre-generated product of the same length, both need the whole span nonetheless.

This module composes the span from bounded calls rather than raising the cap.
That composition is exact rather than approximate, and the reason is a property
of the generator: every sample is a pure function of the seed and the absolute
frame index, with no filter state, no accumulator and no sequentially advanced
generator to carry across a boundary. Blocks are therefore slices of one
continuous signal, not fragments to be joined — there is no seam to hide, and no
crossfade is needed or wanted. `test_streaming_matches_a_single_render` holds
that claim to bit equality, including at block boundaries no second lands on.

Crossfading between blocks would actively harm the contract this rests on. The
chunk header binds `pcm_sha256` to a request's `(start_frame, frame_count)`; with
overlap the same interval would depend on where a producer happened to cut, so
the digest would stop being a function of the request.

Boundaries. This module renders and streams. It does not decide what may be
rendered: a source's declared use window is enforced here exactly as the chunk
transport enforces it, so a longer span needs a source version that permits it,
never a caller that asks more insistently.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

from fluctara.audio.soundscape_library import (
    APPROVED_USE_WINDOW_SECONDS,
    MAX_PACKAGE_SAMPLES,
    get_soundscape_source,
)
from fluctara.audio.synthesizer import AudioSynthesizer, ProceduralSoundscapeAssetParams

#: Frames per streamed block unless the caller asks for fewer.
#:
#: Ten seconds at 48 kHz. Well inside the two-million cap, large enough that the
#: per-call overhead is negligible against the render itself, and small enough
#: that a consumer holding one block holds under two megabytes.
DEFAULT_BLOCK_FRAMES = 480_000


class AmbientStreamError(Exception):
    """A span that may not be rendered, stated without native detail."""


@dataclass(frozen=True)
class AmbientSpan:
    """Exactly which frames of which source version to render.

    A record rather than five positional arguments, following
    `ProceduralSoundscapeAssetParams` in the synthesizer. Two of the fields are
    adjacent integers with no natural order — transposing `start_frame` and
    `frame_count` type-checks perfectly and renders different audio — and naming
    them at the call site is what stops that being possible.
    """

    source_id: str
    source_version: str
    sample_rate_hz: int
    start_frame: int
    frame_count: int


def _window_frames(source: dict[str, Any], sample_rate_hz: int) -> int:
    """Return the last frame this source version may be rendered up to."""
    window = source.get("approved_use_window_seconds", APPROVED_USE_WINDOW_SECONDS)
    return int(window) * sample_rate_hz


def plan_blocks(
    start_frame: int, frame_count: int, block_frames: int = DEFAULT_BLOCK_FRAMES
) -> Iterator[tuple[int, int]]:
    """Iterate bounded blocks without allocating a schedule for the whole span.

    Written as its own function so the division can be checked without rendering
    anything: the blocks must tile the span exactly, leaving no gap and no
    overlap, and a gap or an overlap is precisely the defect that would make a
    long render differ from the audio the transport serves.

    Parameters
    ----------
    start_frame : int
        First frame of the span, absolute within the source.
    frame_count : int
        Number of frames to cover.
    block_frames : int
        Largest block to emit; bounded by the build seam's own cap.

    Returns
    -------
    Iterator[tuple[int, int]]
        Consecutive (start, count) pairs covering exactly the requested span,
        produced on demand with constant planning memory.

    Raises
    ------
    AmbientStreamError
        If the span or the block size is not renderable.
    """
    if start_frame < 0:
        raise AmbientStreamError("start_frame must be non-negative")
    if frame_count < 1:
        raise AmbientStreamError("frame_count must be at least one frame")
    if not 1 <= block_frames <= MAX_PACKAGE_SAMPLES:
        raise AmbientStreamError(f"block_frames must be in 1..={MAX_PACKAGE_SAMPLES}")
    return (
        (start_frame + offset, min(block_frames, frame_count - offset))
        for offset in range(0, frame_count, block_frames)
    )


def stream_source(
    span: AmbientSpan, block_frames: int = DEFAULT_BLOCK_FRAMES
) -> Iterator[tuple[int, npt.NDArray[np.float32]]]:
    """Yield the span one bounded block at a time.

    Each block is rendered through the same authoritative seam the chunk
    transport uses and is verified against the manifest that seam returns, so a
    block streamed here and a chunk served over HTTP for the same interval are
    the same bytes.

    Parameters
    ----------
    span : AmbientSpan
        Which frames of which source version to render.
    block_frames : int
        Largest block to hold in memory at once.

    Yields
    ------
    tuple[int, npt.NDArray[np.float32]]
        The block's absolute start frame and its mono float32 samples.

    Raises
    ------
    AmbientStreamError
        If the source is unknown or inactive, the span leaves its approved use
        window, or the authoritative build seam is unavailable or disagrees with
        what it was asked for.
    """
    try:
        source = get_soundscape_source(span.source_id, span.source_version)
    except KeyError:
        raise AmbientStreamError("unknown ambient source or version") from None
    if source["lifecycle"] != "active":
        raise AmbientStreamError("ambient source version is not active")
    if span.start_frame + span.frame_count > _window_frames(source, span.sample_rate_hz):
        # The same refusal the transport gives, for the same reason: a longer
        # span is a property of the source version, not of who is asking.
        raise AmbientStreamError("span exceeds the source's approved use window")
    blocks = plan_blocks(span.start_frame, span.frame_count, block_frames)
    synthesizer = AudioSynthesizer(span.sample_rate_hz)
    for block_start, block_count in blocks:
        try:
            pcm, manifest = synthesizer.procedural_soundscape_asset(
                ProceduralSoundscapeAssetParams(
                    source_id=span.source_id,
                    source_version=span.source_version,
                    start_frame=block_start,
                    frame_count=block_count,
                )
            )
        except ImportError, RuntimeError, ValueError:
            raise AmbientStreamError("ambient renderer unavailable") from None
        expected = {
            "sample_rate_hz": span.sample_rate_hz,
            "start_frame": block_start,
            "frame_count": block_count,
            "channel_count": 1,
            "passed": True,
        }
        if any(manifest.get(key) != value for key, value in expected.items()):
            raise AmbientStreamError("ambient renderer returned a different interval")
        yield block_start, pcm


def span_digest(span: AmbientSpan, block_frames: int = DEFAULT_BLOCK_FRAMES) -> str:
    """Return the SHA-256 of a span's little-endian float32 bytes.

    Computed while streaming, so a span of any length is identified without ever
    existing whole in memory. The digest is over the same byte layout the chunk
    transport hashes, which is what lets a pre-generated asset be compared
    against what the application would have streamed.

    Parameters
    ----------
    span : AmbientSpan
        Which frames of which source version to cover.
    block_frames : int
        Largest block to hold at once.

    Returns
    -------
    str
        Lowercase hexadecimal SHA-256 digest.
    """
    digest = hashlib.sha256()
    for _, pcm in stream_source(span, block_frames):
        digest.update(pcm.astype("<f4").tobytes())
    return digest.hexdigest()
