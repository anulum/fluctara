# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Knowledge
"""Ground-truth knowledge store for SCPN coherence scoring.

Provides keyword-based fact retrieval, matching the Rust InMemoryKnowledge.
Pure Python fallback — works without the Rust engine.
"""

from __future__ import annotations

import json
from pathlib import Path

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

    def load_from_catalogue(self) -> int:
        """Load parameters from the bundled SCPN catalogue."""
        p = Path(__file__).parent / "data" / "parameter_catalogue.json"
        if not p.exists():
            return 0
        with open(p) as f:
            data = json.load(f)

        params = data.get("parameters", {})
        count = 0
        for pid, info in params.items():
            name = info.get("name", pid)
            val = info.get("value")
            desc = info.get("description", "")
            fact = f"{val} ({desc})" if val is not None else desc
            if fact:
                self.add_fact(name.lower(), fact)
                count += 1
        return count

    @property
    def fact_count(self) -> int:
        return len(self._facts)
