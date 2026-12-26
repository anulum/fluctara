# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — read a rendered page as a tree of elements, for tests
"""Read a page as a tree of elements with the standard library.

The unit lane installs no HTML package. A test that has to know which text belongs to which
link, label or form reads the page with :func:`read_page`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser

#: Elements that have no end tag, so nothing can stand inside them.
_VOID = frozenset(
    ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr")
)


@dataclass
class Element:
    """One element with its attributes and everything inside it, in the order of the page."""

    tag: str
    attributes: dict[str, str] = field(default_factory=dict)
    inside: list[Element | str] = field(default_factory=list)

    def __getitem__(self, name: str) -> str:
        """Return the value of an attribute that must be there."""
        return self.attributes[name]

    @property
    def text(self) -> str:
        """The text inside the element, with every run of white space as one space."""
        strings = [part for part in self.parts() if isinstance(part, str)]
        return " ".join("".join(strings).split())

    def parts(self) -> Iterator[Element | str]:
        """Yield every element and every text inside this element, in the order of the page."""
        for part in self.inside:
            yield part
            if isinstance(part, Element):
                yield from part.parts()

    def every(self, tag: str = "", class_: str = "", **attributes: str) -> list[Element]:
        """Return the elements inside this one with this tag, class name and attribute values."""
        return [
            part
            for part in self.parts()
            if isinstance(part, Element)
            and tag in ("", part.tag)
            and (not class_ or class_ in part.attributes.get("class", "").split())
            and attributes.items() <= part.attributes.items()
        ]


class _Reader(HTMLParser):
    """Build the tree while the page is read."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.open = [Element("")]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Put the element where the page is, and go inside it unless it is void."""
        element = Element(tag, {name: value or "" for name, value in attrs})
        self.open[-1].inside.append(element)
        if tag not in _VOID:
            self.open.append(element)

    def handle_endtag(self, tag: str) -> None:
        """Leave the nearest open element with this tag and everything open inside it."""
        for depth in range(len(self.open) - 1, 0, -1):
            if self.open[depth].tag == tag:
                del self.open[depth:]
                return

    def handle_data(self, data: str) -> None:
        """Keep a text at its place."""
        self.open[-1].inside.append(data)


def read_page(markup: str) -> Element:
    """Return the root of the tree of a page or of a part of one."""
    reader = _Reader()
    reader.feed(markup)
    reader.close()
    return reader.open[0]
