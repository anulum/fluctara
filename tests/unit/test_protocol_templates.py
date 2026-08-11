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
duration, the non-positive-duration guard, the not-found guard, and the
short-buffer edge-fade path. Renders use small buffers for speed.
"""

from __future__ import annotations

import re

import numpy as np
import pytest

import fluctara.protocols.templates as tpl
from fluctara.protocols.templates import (
    PROTOCOL_TEMPLATES,
    _edge_fade,
    advance_protocol_template_session,
    get_protocol_template,
    get_protocol_template_session,
    list_popular_protocol_templates,
    list_protocol_categories,
    list_protocol_templates,
    list_protocol_templates_by_category,
    protocol_template_sha256,
    render_protocol_template_wav,
    search_protocol_templates,
    start_protocol_template_session,
    stop_protocol_template_session,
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
    def test_short_buffer_unchanged(self) -> None:
        short = np.array([1.0, 2.0], dtype=np.float32)
        out = _edge_fade(short, 44100)
        np.testing.assert_array_equal(out, short)

    def test_long_buffer_fades_edges(self) -> None:
        samples = np.ones(2000, dtype=np.float32)
        out = _edge_fade(samples, 44100)
        assert out[0] < 1.0  # leading edge faded
        assert out[-1] < 1.0  # trailing edge faded
        assert out[1000] == pytest.approx(1.0)  # middle untouched
