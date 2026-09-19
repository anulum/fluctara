# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Protocol Templates
"""Tests for the pre-built protocol template catalogue.

Covers template and category listing, category filtering, popularity ordering,
search across id, name, category and phase fields, single-template lookup with
the not-found return, the session lifecycle (start, get, advance through phases
to completion, advancing a non-active or unknown-template session, stop) with
their not-found guards, and WAV rendering including the default and explicit
duration, the non-positive-duration guard, the not-found guard, the edge fades,
the phase-length rule the delivered files carry, block independence, the info
chunk and the WAV size limit. Renders use small buffers for speed. Byte equality
with the previous in-memory renderer is measured separately
(``docs/internal/reviews/avail01-20260913/evidence/template_parity.json``).
"""

from __future__ import annotations

import re

import numpy as np
import pytest

import fluctara.protocols.templates as tpl
from fluctara.protocols.templates import (
    PROTOCOL_TEMPLATES,
    advance_protocol_template_session,
    get_protocol_template,
    get_protocol_template_session,
    list_popular_protocol_templates,
    list_protocol_categories,
    list_protocol_templates,
    list_protocol_templates_by_category,
    protocol_template_sha256,
    protocol_template_stream,
    protocol_template_wav_bytes,
    render_protocol_template_wav,
    search_protocol_templates,
    start_protocol_template_session,
    stop_protocol_template_session,
    template_segments,
)


class TestListing:
    def test_list_all_templates(self) -> None:
        templates = list_protocol_templates()
        assert len(templates) == len(PROTOCOL_TEMPLATES)
        first = templates[0]
        assert "id" in first
        assert "phases" in first
        assert first["phases"][0]["frequencies"]["carrier_hz"] > 0

    def test_list_categories_sorted_with_counts(self) -> None:
        categories = list_protocol_categories()
        ids = [c["id"] for c in categories]
        assert ids == sorted(ids)
        assert all(c["count"] >= 1 for c in categories)
        sleep = next(c for c in categories if c["id"] == "sleep")
        assert sleep["name"] == "Sleep"

    def test_list_by_category(self) -> None:
        sleep = list_protocol_templates_by_category("sleep")
        assert all(t["category"] == "sleep" for t in sleep)
        assert len(sleep) >= 1

    def test_list_by_unknown_category_is_empty(self) -> None:
        assert list_protocol_templates_by_category("nonexistent") == []

    def test_popular_templates_ordered_and_capped(self) -> None:
        popular = list_popular_protocol_templates(limit=5)
        assert len(popular) == 5
        scores = [t["popularity_score"] for t in popular]
        assert scores == sorted(scores, reverse=True)


class TestSearch:
    def test_search_by_name(self) -> None:
        results = search_protocol_templates("power nap")
        assert any(t["id"] == "power_nap" for t in results)

    def test_search_by_category(self) -> None:
        results = search_protocol_templates("sleep")
        assert len(results) >= 1

    def test_search_by_phase_description(self) -> None:
        # "Schumann" only appears in a zen_meditation phase description.
        results = search_protocol_templates("schumann")
        assert any(t["id"] == "zen_meditation" for t in results)

    def test_search_no_match(self) -> None:
        assert search_protocol_templates("zzzzz_nope") == []


class TestGetTemplate:
    def test_get_existing(self) -> None:
        template = get_protocol_template("instant_calm")
        assert template is not None
        assert template["name"] == "Instant Calm"

    def test_get_missing_returns_none(self) -> None:
        assert get_protocol_template("nonexistent") is None

    def test_template_digest_is_stable_and_missing_fails_closed(self) -> None:
        first = protocol_template_sha256("instant_calm")
        assert first == protocol_template_sha256("instant_calm")
        assert re.fullmatch(r"[0-9a-f]{64}", first)
        with pytest.raises(KeyError):
            protocol_template_sha256("nonexistent")


class TestSessionLifecycle:
    def test_start_returns_active_session(self) -> None:
        session = start_protocol_template_session("instant_calm", user_id="u1")
        assert session["status"] == "active"
        assert session["current_phase_index"] == 0
        assert session["user_id"] == "u1"
        assert session["total_phases"] == 3

    def test_start_unknown_raises(self) -> None:
        with pytest.raises(KeyError):
            start_protocol_template_session("nonexistent")

    def test_get_session(self) -> None:
        started = start_protocol_template_session("instant_calm")
        fetched = get_protocol_template_session(started["session_id"])
        assert fetched["session_id"] == started["session_id"]

    def test_get_unknown_session_raises(self) -> None:
        with pytest.raises(KeyError):
            get_protocol_template_session("no-such-session")

    def test_advance_through_phases_to_completion(self) -> None:
        started = start_protocol_template_session("instant_calm")  # 3 phases
        sid = started["session_id"]
        step1 = advance_protocol_template_session(sid)
        assert step1["current_phase_index"] == 1
        step2 = advance_protocol_template_session(sid)
        assert step2["current_phase_index"] == 2
        done = advance_protocol_template_session(sid)
        assert done["status"] == "completed"
        assert "completed_at" in done

    def test_advance_completed_session_is_noop(self) -> None:
        started = start_protocol_template_session("instant_calm")
        sid = started["session_id"]
        for _ in range(5):
            advance_protocol_template_session(sid)
        result = advance_protocol_template_session(sid)
        assert result["status"] == "completed"

    def test_advance_unknown_session_raises(self) -> None:
        with pytest.raises(KeyError):
            advance_protocol_template_session("no-such-session")

    def test_advance_with_unknown_template_raises(self) -> None:
        started = start_protocol_template_session("instant_calm")
        sid = started["session_id"]
        tpl._ACTIVE_TEMPLATE_SESSIONS[sid]["protocol_id"] = "corrupted"
        try:
            with pytest.raises(KeyError):
                advance_protocol_template_session(sid)
        finally:
            tpl._ACTIVE_TEMPLATE_SESSIONS.pop(sid, None)

    def test_stop_session(self) -> None:
        started = start_protocol_template_session("instant_calm")
        stopped = stop_protocol_template_session(started["session_id"])
        assert stopped["status"] == "stopped"
        assert "stopped_at" in stopped

    def test_stop_unknown_session_raises(self) -> None:
        with pytest.raises(KeyError):
            stop_protocol_template_session("no-such-session")


class TestRendering:
    def test_render_explicit_duration(self) -> None:
        wav = render_protocol_template_wav(
            "instant_calm", duration_s=0.05, sample_rate=4000, bit_depth=16
        )
        assert isinstance(wav, bytes)
        assert wav[:4] == b"RIFF"

    def test_render_default_duration(self) -> None:
        # duration_s=None uses the template length; a low sample rate keeps it fast.
        wav = render_protocol_template_wav("instant_calm", sample_rate=200)
        assert isinstance(wav, bytes)
        assert len(wav) > 44  # WAV header plus data

    def test_render_24bit(self) -> None:
        wav = render_protocol_template_wav(
            "power_nap", duration_s=0.05, sample_rate=4000, bit_depth=24
        )
        assert wav[:4] == b"RIFF"

    def test_render_unknown_raises(self) -> None:
        with pytest.raises(KeyError):
            render_protocol_template_wav("nonexistent")

    def test_render_non_positive_duration_raises(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            render_protocol_template_wav("instant_calm", duration_s=0.0)


class TestPhaseSampleCounts:
    def test_remainder_is_distributed(self) -> None:
        # 101 samples across instant_calm's 3/5/2-minute phases floors to 100;
        # the leftover sample is distributed so the counts sum exactly.
        counts = tpl._phase_sample_counts(PROTOCOL_TEMPLATES["instant_calm"], 101)
        assert sum(counts) == 101
        assert len(counts) == 3


class TestEdgeFade:
    def test_short_phase_has_no_fade(self) -> None:
        """A phase of fewer than four samples is not faded."""
        index = np.arange(2, dtype=np.int64)
        assert tpl._edge_fade_gain(index, 2, 44100) is None

    def test_long_phase_fades_both_edges_only(self) -> None:
        """A 2 000-sample phase starts and ends at zero gain and is untouched in the middle."""
        gain = tpl._edge_fade_gain(np.arange(2000, dtype=np.int64), 2000, 44100)
        assert gain is not None
        assert gain[0] == 0.0 and gain[-1] == 0.0
        assert gain[1000] == pytest.approx(1.0)
        assert gain[219] == 1.0 and gain[218] < 1.0


class TestStreamedRender:
    def test_phase_lengths_follow_the_delivered_rounding_rule(self) -> None:
        """A phase renders int(count / rate * rate) samples, which can be one short."""
        segments = template_segments(
            "instant_calm", duration_s=3.0, sample_rate=44100, amplitude_scale=1.0
        )
        counts = tpl._phase_sample_counts(PROTOCOL_TEMPLATES["instant_calm"], 3 * 44100)
        assert [s.length for s in segments] == [int(c / 44100 * 44100) for c in counts]
        assert all(
            b.start == a.start + a.length for a, b in zip(segments, segments[1:], strict=False)
        )

    def test_amplitude_is_volume_times_depth_times_scale_clamped(self) -> None:
        """Every phase's level is its volume × modulation depth × scale, at most 1."""
        template = PROTOCOL_TEMPLATES["deep_focus"]
        segments = template_segments(
            "deep_focus", duration_s=10.0, sample_rate=8000, amplitude_scale=0.5
        )
        for phase, segment in zip(template.phases, segments, strict=True):
            assert segment.amplitude == pytest.approx(
                min(1.0, phase.volume * phase.modulation_depth * 0.5)
            )

    def test_render_does_not_depend_on_block_size(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Cutting the render into 997-sample blocks yields the same bytes."""
        whole = render_protocol_template_wav("deep_focus", duration_s=20.0, sample_rate=8000)

        def small_blocks(frames: int, size: int) -> object:
            """Yield 997-sample ranges."""
            from fluctara.audio.block_render import block_ranges

            return block_ranges(frames, 997)

        monkeypatch.setattr(tpl, "block_ranges", small_blocks)
        assert (
            render_protocol_template_wav("deep_focus", duration_s=20.0, sample_rate=8000) == whole
        )

    def test_info_chunk_sits_between_fmt_and_data_and_counts_in_sizes(self) -> None:
        """The RIFF size and content length include the info chunk."""
        chunk = b"LIST" + (12).to_bytes(4, "little") + b"INFOINAM" + (0).to_bytes(4, "little")
        plain = protocol_template_stream("power_nap", duration_s=1.0, sample_rate=8000)
        tagged = protocol_template_stream(
            "power_nap", duration_s=1.0, sample_rate=8000, info_chunk=chunk
        )
        body = b"".join(tagged.iter_bytes())
        assert tagged.content_length == plain.content_length + len(chunk) == len(body)
        assert (
            body[36 : 36 + len(chunk)] == chunk
            and body[36 + len(chunk) : 40 + len(chunk)] == b"data"
        )
        assert int.from_bytes(body[4:8], "little") == len(body) - 8

    def test_size_helper_matches_the_render_and_refuses_oversized_files(self) -> None:
        """The exact size equals the file; a file beyond 4 GiB is refused."""
        wav = render_protocol_template_wav(
            "power_nap", duration_s=2.0, sample_rate=8000, bit_depth=24
        )
        assert protocol_template_wav_bytes(
            "power_nap", duration_s=2.0, sample_rate=8000, bit_depth=24
        ) == len(wav)
        with pytest.raises(ValueError, match="4 GiB"):
            protocol_template_wav_bytes(
                "deep_focus", duration_s=3600.0, sample_rate=192000, bit_depth=32
            )

    def test_a_duration_too_short_for_a_phase_is_refused(self) -> None:
        """Every phase needs at least one sample."""
        with pytest.raises(ValueError, match="too short"):
            template_segments(
                "deep_focus", duration_s=0.0003, sample_rate=8000, amplitude_scale=1.0
            )
