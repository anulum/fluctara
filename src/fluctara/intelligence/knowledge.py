# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Knowledge
"""Knowledge retrieval: searchable knowledge base for protocols, research, FAQ."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class KnowledgeEntry:
    """One knowledge entry: title, body, category, tags and an optional source."""

    entry_id: str
    title: str
    body: str
    category: str
    tags: list[str] = field(default_factory=list)
    source: str | None = None


class KnowledgeBase:
    """In-memory searchable knowledge base. No external RAG dependency."""

    def __init__(self) -> None:
        """Start with the built-in entries."""
        self._entries: dict[str, KnowledgeEntry] = {}
        self._load_defaults()

    def search(
        self, query: str, category: str | None = None, limit: int = 10
    ) -> list[KnowledgeEntry]:
        """Return up to ``limit`` entries containing ``query`` (any case).

        The title, body and tags are searched; a given ``category`` must match exactly.
        """
        query_lower = query.lower()
        results = []
        for entry in self._entries.values():
            if category and entry.category != category:
                continue
            text = f"{entry.title} {entry.body} {' '.join(entry.tags)}".lower()
            if query_lower in text:
                results.append(entry)
            if len(results) >= limit:
                break
        return results

    def get(self, entry_id: str) -> KnowledgeEntry | None:
        """Return the entry with ``entry_id``, or ``None``."""
        return self._entries.get(entry_id)

    def add(self, entry: KnowledgeEntry) -> None:
        """Add an entry, replacing one with the same id."""
        self._entries[entry.entry_id] = entry

    def list_categories(self) -> list[str]:
        """Return the categories in use, sorted."""
        return sorted({e.category for e in self._entries.values()})

    def _load_defaults(self) -> None:
        defaults = [
            KnowledgeEntry(
                "k_binaural",
                "Binaural Beats",
                "Two slightly different frequencies presented to each ear create a perceived "
                "beat at the difference frequency. Requires headphones.",
                "entrainment",
                ["binaural", "audio", "headphones"],
                "Oster, 1973; Lane et al., 1998",
            ),
            KnowledgeEntry(
                "k_isochronic",
                "Isochronic Tones",
                "Single tone pulsed on and off at the target frequency. Works through speakers. "
                "Stronger entrainment effect than binaural for some individuals (p < 0.001).",
                "entrainment",
                ["isochronic", "audio", "speakers"],
                "Neuroscience 2024",
            ),
            KnowledgeEntry(
                "k_evs",
                "Entrainment Verification Score (EVS)",
                "Composite metric (0-100) measuring entrainment effectiveness per session. "
                "Components: relative band power increase (40%), peak alignment (30%), "
                "band dominance (20%), temporal consistency (10%).",
                "measurement",
                ["evs", "scoring", "verification"],
            ),
            KnowledgeEntry(
                "k_gamma40",
                "40 Hz Gamma Protocol (GENUS)",
                "MIT Picower Institute research: 40 Hz audiovisual stimulation reduces amyloid "
                "plaques and tau tangles in animal models. "
                "Human trials (OVERTURE, Phase 2) ongoing. 5 days/week.",
                "protocols",
                ["gamma", "40hz", "genus", "alzheimers", "MIT"],
                "Iaccarino et al., Nature 2016; Martorell et al., Cell 2019",
            ),
            KnowledgeEntry(
                "k_safety",
                "Contraindications",
                "Absolute: active seizure disorder (all modalities), cardiac pacemaker. "
                "Relative: epilepsy (audio-only may be safe), psychiatric conditions "
                "(medical supervision), pregnancy (limited data), age <12 (parental supervision).",
                "safety",
                ["contraindications", "epilepsy", "safety"],
            ),
        ]
        for entry in defaults:
            self._entries[entry.entry_id] = entry
