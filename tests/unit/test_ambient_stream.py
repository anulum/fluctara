# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded streaming ambient render tests
"""Prove a span of any length is exactly the audio the transport would serve."""

from __future__ import annotations

import hashlib
import tracemalloc
from typing import Any

import numpy as np
import pytest

from fluctara.audio.ambient_stream import (
    DEFAULT_BLOCK_FRAMES,
    AmbientSpan,
    AmbientStreamError,
    plan_blocks,
    span_digest,
    stream_source,
)
from fluctara.audio.soundscape_library import MAX_PACKAGE_SAMPLES
from fluctara.audio.synthesizer import AudioSynthesizer, ProceduralSoundscapeAssetParams

RATE = 48_000
SOURCE = "procedural-gentle-rain"
VERSION = "1.0.0"
#: A ragged start a long way in, so no block boundary lands on a whole second.
START = 25 * 60 * RATE + 7_919


def span(
    frame_count: int, start: int = START, source: str = SOURCE, version: str = VERSION
) -> AmbientSpan:
    """Return a span of the default source unless a test needs another."""
    return AmbientSpan(
        source_id=source,
        source_version=version,
        sample_rate_hz=RATE,
        start_frame=start,
        frame_count=frame_count,
    )


def whole(frame_count: int, start: int = START) -> Any:
    """Render one span in a single call, as the reference to compare against."""
    pcm, _ = AudioSynthesizer(RATE).procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id=SOURCE, source_version=VERSION, start_frame=start, frame_count=frame_count
        )
    )
    return pcm


class TestBlockPlan:
    """The division must tile the span exactly; a gap or overlap is the defect."""

    def test_blocks_tile_the_span_with_no_gap_and_no_overlap(self) -> None:
        """Consecutive blocks must abut, and together cover exactly the request."""
        blocks = list(plan_blocks(1_000, 10_001, 97))
        assert blocks[0][0] == 1_000
        assert sum(count for _, count in blocks) == 10_001
        for (start, count), (next_start, _) in zip(blocks, blocks[1:], strict=False):
            assert start + count == next_start
        assert blocks[-1][0] + blocks[-1][1] == 1_000 + 10_001

    def test_a_span_shorter_than_one_block_is_one_block(self) -> None:
        """The division must not pad a short span up to the block size."""
        assert list(plan_blocks(0, 5, 480_000)) == [(0, 5)]

    def test_a_span_that_divides_exactly_has_no_empty_final_block(self) -> None:
        """An exact multiple must not produce a trailing zero-frame block."""
        assert list(plan_blocks(0, 200, 100)) == [(0, 100), (100, 100)]

    @pytest.mark.parametrize(
        ("start", "count", "block"),
        [(-1, 10, 10), (0, 0, 10), (0, 10, 0), (0, 10, MAX_PACKAGE_SAMPLES + 1)],
    )
    def test_an_unrenderable_division_is_refused(self, start: int, count: int, block: int) -> None:
        """Each bound is stated where it can be checked without rendering."""
        with pytest.raises(AmbientStreamError):
            plan_blocks(start, count, block)

    def test_the_largest_block_is_the_build_seam_s_own_cap(self) -> None:
        """The streamer composes bounded calls; it never raises their bound."""
        assert list(plan_blocks(0, 1, MAX_PACKAGE_SAMPLES)) == [(0, 1)]
        assert DEFAULT_BLOCK_FRAMES <= MAX_PACKAGE_SAMPLES


class TestStreamingIsExact:
    """Blocks are slices of one continuous signal, not fragments to be joined."""

    @pytest.mark.parametrize("block", [97, 4_099, 480_000, MAX_PACKAGE_SAMPLES])
    def test_streaming_matches_a_single_render(self, block: int) -> None:
        """Bit equality at every block size, not similarity within a tolerance.

        Every sample is a pure function of the seed and the absolute frame index,
        so there is no state to carry across a boundary and no seam to hide. A
        difference here would mean the generator is not what this module claims,
        and a crossfade — not a fix — would be needed to cover it up.
        """
        pytest.importorskip("fluctara_engine")
        count = 700_000
        streamed = np.concatenate([pcm for _, pcm in stream_source(span(count), block)])
        assert np.array_equal(streamed, whole(count))

    def test_a_single_frame_block_still_reconstructs_the_signal(self) -> None:
        """The smallest possible division is the sharpest test of statelessness."""
        pytest.importorskip("fluctara_engine")
        streamed = np.concatenate([pcm for _, pcm in stream_source(span(64), 1)])
        assert np.array_equal(streamed, whole(64))

    def test_each_block_reports_the_frame_it_starts_at(self) -> None:
        """A consumer writing to an absolute position needs that position."""
        pytest.importorskip("fluctara_engine")
        starts = [start for start, _ in stream_source(span(300), 97)]
        assert starts == [START, START + 97, START + 194, START + 291]

    def test_one_block_is_held_at_a_time(self) -> None:
        """The point of the exercise: a long span never exists whole in memory."""
        pytest.importorskip("fluctara_engine")
        for _, pcm in stream_source(span(500_000), 4_099):
            assert pcm.size <= 4_099


class TestDigest:
    """A span of any length is identified without materialising it."""

    def test_the_digest_is_over_the_same_bytes_the_transport_hashes(self) -> None:
        """Little-endian float32, so a built asset can be compared to a chunk."""
        pytest.importorskip("fluctara_engine")
        count = 200_000
        expected = hashlib.sha256(whole(count).astype("<f4").tobytes()).hexdigest()
        assert span_digest(span(count)) == expected

    def test_the_digest_does_not_depend_on_how_the_span_was_divided(self) -> None:
        """Otherwise the digest would identify a producer's choices, not the audio."""
        pytest.importorskip("fluctara_engine")
        count = 200_000
        assert span_digest(span(count), 1_021) == span_digest(span(count), 199_999)


class TestRefusals:
    """The streamer renders; it does not decide what may be rendered."""

    def test_an_unknown_source_is_refused(self) -> None:
        """No native detail reaches the caller."""
        with pytest.raises(AmbientStreamError, match="unknown ambient source"):
            list(stream_source(span(10, start=0, source="procedural-nonexistent")))

    def test_a_withdrawn_version_is_refused_rather_than_superseded_silently(self) -> None:
        """Following supersession would serve audio nobody asked for."""
        with pytest.raises(AmbientStreamError, match="not active"):
            list(stream_source(span(10, start=0, version="0.9.0")))

    def test_a_span_beyond_the_approved_use_window_is_refused(self) -> None:
        """A longer span is a property of the source version, not of the caller.

        This is the same refusal the chunk transport gives. Raising it is a new,
        qualified source version; it is deliberately not something a caller can
        obtain by asking for a bigger span or a different block size.
        """
        with pytest.raises(AmbientStreamError, match="approved use window"):
            list(stream_source(span(RATE, start=3 * 60 * 60 * RATE)))

    def test_the_window_is_checked_before_any_audio_is_rendered(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A refusal must cost nothing but the check."""

        def refuse(*_: object, **__: object) -> None:
            raise AssertionError("no block may be rendered for a refused span")

        monkeypatch.setattr(
            "fluctara.audio.ambient_stream.AudioSynthesizer.procedural_soundscape_asset", refuse
        )
        with pytest.raises(AmbientStreamError, match="approved use window"):
            list(stream_source(span(RATE, start=3 * 60 * 60 * RATE)))

    def test_an_unavailable_renderer_is_reported_without_native_detail(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The seam's own message names build commands a caller cannot act on."""

        def unavailable(*_: object, **__: object) -> None:
            raise RuntimeError("fluctara_engine not available; rebuild with maturin")

        monkeypatch.setattr(
            "fluctara.audio.ambient_stream.AudioSynthesizer.procedural_soundscape_asset",
            unavailable,
        )
        with pytest.raises(AmbientStreamError, match="renderer unavailable"):
            list(stream_source(span(10, start=0)))

    def test_a_renderer_returning_another_interval_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The manifest is checked, not trusted: wrong bytes must not stream."""

        def wrong(_self: object, params: ProceduralSoundscapeAssetParams) -> Any:
            return (
                np.zeros(params.frame_count, dtype=np.float32),
                {
                    "sample_rate_hz": RATE,
                    "start_frame": params.start_frame + 1,
                    "frame_count": params.frame_count,
                    "channel_count": 1,
                    "passed": True,
                },
            )

        monkeypatch.setattr(
            "fluctara.audio.ambient_stream.AudioSynthesizer.procedural_soundscape_asset", wrong
        )
        with pytest.raises(AmbientStreamError, match="different interval"):
            list(stream_source(span(10, start=0)))


def test_large_plan_yields_its_first_block_without_allocating_the_whole_schedule() -> None:
    """A million one-frame blocks must consume constant planning memory."""
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        blocks = plan_blocks(0, 1_000_000, 1)
        assert next(iter(blocks)) == (0, 1)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak - before < 1_000_000


def test_rejected_stream_does_not_allocate_a_block_schedule() -> None:
    """An out-of-window span is refused before planning or entering the renderer."""
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        with pytest.raises(AmbientStreamError, match="approved use window"):
            next(stream_source(span(1_000_000, start=3 * 60 * 60 * RATE), 1))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak - before < 1_000_000
