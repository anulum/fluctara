# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Ground-truth knowledge store for SCPN coherence scoring.

Provides keyword-based fact retrieval, matching the Rust InMemoryKnowledge.
Pure Python fallback — works without the Rust engine.
"""

from __future__ import annotations

_DEFAULT_FACTS: dict[str, str] = {
    "sky color": "blue",
    "scpn layers": "16",
    "layer 1": "quantum biological",
    "layer 16": "director",
    "sec metric": "sustainable ethical coherence",
    "fluctara limit": "entropy threshold",
    "vibrana symmetry": "13-fold",
}


class KnowledgeStore:
    """Keyword-based ground truth store.

    Mirrors Rust InMemoryKnowledge: each fact is a key-value pair.
    Retrieval matches any key word appearing in the query.
    """

    def __init__(self, facts: dict[str, str] | None = None):
        self._facts = dict(facts) if facts is not None else dict(_DEFAULT_FACTS)

    def add_fact(self, key: str, value: str) -> None:
        self._facts[key] = value

    def retrieve(self, query: str) -> str | None:
        query_lower = query.lower()
        matches = []
        for key, value in self._facts.items():
            if any(word in query_lower for word in key.split()):
                matches.append(f"{key} is {value}")
        return "; ".join(matches) if matches else None

    @property
    def fact_count(self) -> int:
        return len(self._facts)
