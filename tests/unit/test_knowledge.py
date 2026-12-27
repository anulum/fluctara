# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Knowledge
"""Tests for the in-memory knowledge base.

Covers substring search across title, body and tags, the category filter
including the exclusion path, the no-match and limit behaviours, entry
lookup with the not-found return, adding a custom entry, the sorted unique
category listing, and the default entries loaded at construction, plus a
search timing budget. The knowledge base has no external RAG dependency and
no Rust path.
"""

from __future__ import annotations

import time

from fluctara.intelligence.knowledge import KnowledgeBase, KnowledgeEntry
from tests.unit._perf_budget import perf_budget


class TestKnowledgeBase:
    """Behavioural contracts for the offline in-memory knowledge store."""

    def test_search_matches_body(self) -> None:
        """Substring queries match text inside entry bodies."""
        results = KnowledgeBase().search("difference frequency")
        assert any(e.entry_id == "k_binaural" for e in results)

    def test_search_matches_tag(self) -> None:
        """Substring queries match entry tags regardless of case."""
        results = KnowledgeBase().search("alzheimers")
        assert any(e.entry_id == "k_gamma40" for e in results)

    def test_search_by_category(self) -> None:
        """Passing a category restricts search matches to that category."""
        results = KnowledgeBase().search("tones", category="entrainment")
        assert results
        assert all(e.category == "entrainment" for e in results)

    def test_search_category_filter_excludes_other_categories(self) -> None:
        """Entries outside the requested category are excluded even when text matches."""
        # "contraindications" only appears in the safety entry.
        assert KnowledgeBase().search("contraindications", category="entrainment") == []

    def test_search_no_match(self) -> None:
        """Queries absent from every entry return an empty list."""
        assert KnowledgeBase().search("zzxqwertynomatch") == []

    def test_search_respects_limit(self) -> None:
        """Search truncates results to the requested maximum count."""
        # A single common letter matches every entry; the limit caps the result.
        assert len(KnowledgeBase().search("e", limit=2)) == 2

    def test_get_found_and_missing(self) -> None:
        """Direct lookup returns the entry when present and None otherwise."""
        kb = KnowledgeBase()
        assert kb.get("k_binaural") is not None
        assert kb.get("ghost") is None

    def test_add_entry(self) -> None:
        """Adding a custom entry makes it retrievable by its identifier."""
        kb = KnowledgeBase()
        kb.add(KnowledgeEntry("custom", "Custom", "Custom body", "test"))
        added = kb.get("custom")
        assert added is not None
        assert added.title == "Custom"

    def test_list_categories_sorted_unique(self) -> None:
        """Category listing returns sorted unique category names."""
        cats = KnowledgeBase().list_categories()
        assert "entrainment" in cats
        assert "safety" in cats
        assert cats == sorted(cats)
        assert len(cats) == len(set(cats))

    def test_defaults_loaded(self) -> None:
        """Named built-ins have their own identities and usable searchable text."""
        kb = KnowledgeBase()
        for identity in ("k_gamma40", "k_evs"):
            entry = kb.get(identity)
            assert entry is not None
            assert entry.entry_id == identity
            assert entry.title.strip()
            assert entry.body.strip()
            assert entry in kb.search(entry.title)


class TestKnowledgePerformance:
    """Search runs on every knowledge-panel query; keep it cheap."""

    def test_search_budget(self) -> None:
        """Five thousand searches across 200+ entries complete within the processor-time budget."""
        kb = KnowledgeBase()
        for i in range(200):
            kb.add(KnowledgeEntry(f"e{i}", f"Title {i}", f"Body about topic {i}", "extra"))
        start = time.thread_time()
        for _ in range(5_000):
            kb.search("topic", limit=10)
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(6.0), f"knowledge search too slow: {elapsed:.3f}s"
