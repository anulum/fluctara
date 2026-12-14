# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Knowledge
"""Ground-truth knowledge store for SCPN coherence scoring.

Provides case-insensitive keyword-based fact retrieval mirroring Rust
``InMemoryKnowledge`` as a pure-Python fallback, together with validated UTF-8
parameter-catalogue ingestion.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

_DEFAULT_FACTS: dict[str, str] = {
    "sky color": "blue",
    "scpn layers": "16",
    "layer 1": "quantum biological",
    "layer 16": "director",
    "sec metric": "sustainable ethical coherence",
    "fluctara limit": "entropy threshold",
    "vibrana symmetry": "13-fold",
}


def _clean_fact_field(field_name: str, raw: object) -> str:
    """Validate and trim a non-blank, control-character-free fact key or value."""
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a string")
    cleaned = raw.strip()
    if not cleaned or _CONTROL_CHAR_RE.search(cleaned) is not None:
        raise ValueError(f"{field_name} must be non-blank and free of control characters")
    return cleaned


class KnowledgeStore:
    """Keyword-based ground-truth store mirroring Rust ``InMemoryKnowledge``.

    Each fact is stored as a trimmed non-blank key-value pair without ASCII
    control characters. Retrieval compares lowercased whitespace-delimited key
    words against the lowercased query while preserving key display casing.
    """

    def __init__(self, facts: Mapping[str, str] | None = None) -> None:
        """Initialise the store from ``facts`` or a copy of the built-in demonstration set."""
        source = _DEFAULT_FACTS if facts is None else facts
        self._facts: dict[str, str] = {}
        for key, value in source.items():
            self.add_fact(key, value)

    def add_fact(self, key: str, value: str) -> None:
        """Insert or replace one trimmed non-blank fact entry."""
        clean_key = _clean_fact_field("key", key)
        clean_value = _clean_fact_field("value", value)
        self._facts[clean_key] = clean_value

    def retrieve(self, query: str) -> str | None:
        """Return semicolon-joined ``<key> is <value>`` matches for ``query``, or ``None``."""
        if not isinstance(query, str):
            raise ValueError("query must be a string")
        query_lower = query.strip().lower()
        if not query_lower:
            return None
        matches = [
            f"{key} is {value}"
            for key, value in self._facts.items()
            if any(word in query_lower for word in key.lower().split())
        ]
        return "; ".join(matches) if matches else None

    def load_from_catalogue(self, catalogue_path: Path | None = None) -> int:
        """Load parameter facts from ``catalogue_path`` or the bundled UTF-8 JSON catalogue."""
        target = (
            Path(__file__).parent / "data" / "parameter_catalogue.json"
            if catalogue_path is None
            else Path(catalogue_path)
        )
        if not target.is_file():
            return 0
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("parameters", {}), dict):
            raise ValueError("Catalogue JSON must be an object with a 'parameters' mapping")

        params = data.get("parameters", {})
        count = 0
        for pid, info in params.items():
            if not isinstance(info, dict):
                raise ValueError(f"Parameter entry {pid!r} must be a JSON object")
            raw_name = info.get("name")
            name = (
                raw_name.strip()
                if isinstance(raw_name, str) and raw_name.strip()
                else str(pid).strip()
            )
            val = info.get("value")
            raw_desc = info.get("description", "")
            if not isinstance(raw_desc, str):
                raise ValueError(f"Parameter description for {pid!r} must be a string")
            desc = raw_desc.strip()
            if val is not None and desc:
                fact = f"{val} ({desc})"
            elif val is not None:
                fact = str(val).strip()
            else:
                fact = desc
            if name and fact:
                self.add_fact(name.lower(), fact)
                count += 1
        return count

    @property
    def fact_count(self) -> int:
        """Return the number of facts currently held in the store."""
        return len(self._facts)
