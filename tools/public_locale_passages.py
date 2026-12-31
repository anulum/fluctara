# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passage review for public language editions
"""Keep unreviewed safety information, contraindications and consent in English.

A page review covers ordinary copy. A protected passage needs its own source
and translation receipt. Never splice a translated link into an English consent.
The source inventory makes a change in classification visible even if the whole
edition has just received a new receipt.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

type Slot = tuple[Tag | NavigableString, str | None, str]

# A label, paragraph or control can span several strings and inline elements.
_INLINE = frozenset(
    ["a", "abbr", "b", "em", "i", "mark", "s", "small", "span", "strong", "sub", "sup", "time", "u"]
)
_BLOCK = frozenset(
    [
        "button",
        "dd",
        "dt",
        "figcaption",
        "h1",
        "h2",
        "h3",
        "h4",
        "label",
        "li",
        "p",
        "summary",
        "td",
        "th",
    ]
)


def digest(value: object) -> str:
    """Hash ordered UTF-8 fields unambiguously, including embedded delimiters."""
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def receipt(source: str, lang: str, target: list[str]) -> tuple[str, str]:
    """Bind an exact markup or script source to its rendered words in one language."""
    key = digest(source)
    return key, digest([key, lang, target])


def _owner(node: Tag | NavigableString) -> Tag:
    """Find the nearest complete text unit, keeping inline links with their sentence."""
    tag = node if isinstance(node, Tag) else node.parent
    if tag is None:
        raise ValueError("Detached language slot")
    while tag.name in _INLINE and tag.parent and tag.parent.name in _INLINE | _BLOCK:
        tag = tag.parent
    return tag


def passages(slots: Iterable[Slot]) -> Iterator[tuple[str, Tag, list[Slot]]]:
    """Group related text and accessible attributes by identity, never by equal markup."""
    groups: dict[int, tuple[Tag, list[Slot]]] = {}
    for slot in slots:
        if slot[2].strip():
            element = _owner(slot[0])
            groups.setdefault(id(element), (element, []))[1].append(slot)
    for element, group in groups.values():
        # Readable catalogue labels ignore indentation. A receipt still binds
        # every byte of the source element and every translated text node.
        label = " ".join(" ".join(text for _, _, text in group).split())
        yield label, element, group


@dataclass(frozen=True)
class PassagePolicy:
    """Classified English sources and separate per-language passage receipts."""

    html: frozenset[str]
    preview: dict[str, str]
    inventory: dict[str, str]
    approved: dict[str, dict[str, str]]

    @classmethod
    def read(cls, record: dict[str, Any]) -> PassagePolicy:
        """Refuse an incomplete list or an unbound player warning."""
        labels = record["html"]
        preview = record["preview"]
        if not labels or len(set(labels)) != len(labels):
            raise ValueError("Empty or duplicate protected passage")
        if set(preview) != {"warning", "reduced", "entrainment"} or len(set(preview.values())) != 3:
            raise ValueError("Expected three separate preview messages")
        return cls(frozenset(labels), preview, record["inventory"], record["approved"])

    def reviewed(self, source: str, lang: str, target: list[str]) -> bool:
        """A missing or stale passage receipt leaves the full English text in place."""
        key, expected = receipt(source, lang, target)
        return self.approved.get(lang, {}).get(key) == expected

    def check(self, route: str, classification: object) -> None:
        """Stop before publication if a source was added, moved or reclassified."""
        current = digest(classification)
        if self.inventory.get(route) != current:
            raise ValueError(f"Review English passages for {route} before publication ({current})")

    def translate(
        self,
        route: str,
        lang: str,
        slots: Iterable[Slot],
        render: Callable[[str], str],
    ) -> None:
        """Verify all candidate translations and replace only permitted passages."""
        index: list[tuple[str, bool]] = []
        for label, element, group in passages(slots):
            protected = label in self.html
            index.append((label, protected))
            targets = [render(text) for _, _, text in group]
            if protected and not self.reviewed(str(element), lang, targets):
                element["lang"] = "en"
                element["translate"] = "no"
                continue
            for (node, attr, _), value in zip(group, targets, strict=True):
                if attr is None:
                    node.replace_with(value)
                elif isinstance(node, Tag):
                    node[attr] = value
                else:
                    raise ValueError(f"Missing element for translated attribute {attr}")
        self.check(route, index)


def mark_player(doc: BeautifulSoup, english: set[str]) -> None:
    """Record the language of each live player state, including reduced motion."""
    for state in english:
        target = "preview-kind" if state == "entrainment" else "preview-arm-warning"
        node = doc.find(id=target)
        if isinstance(node, Tag):
            node[f"data-english-{state}"] = "1"
            if state != "entrainment":
                node["lang"] = "en"
                node["translate"] = "no"
