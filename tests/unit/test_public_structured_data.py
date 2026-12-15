# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — public structured-data contract tests
"""Graph shape, truthfulness boundary, and HTML-embedding safety."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from typing import Any

import pytest
from tools.public_structured_data import (
    BASE_URL,
    ORGANIZATION_ID,
    WEBSITE_ID,
    organization_node,
    page_graph,
    render_block,
    webpage_node,
    website_node,
)

HOME = f"{BASE_URL}/"
INNER = f"{BASE_URL}/evidence/"
#: Constructs that would assert evidence, an offer, or a capability the product
#: does not have. `public_site_gate.py` already bans the "healthapplication"
#: string from the visible site; the graph must not smuggle it back in either.
FORBIDDEN_TYPES = frozenset(
    {
        "aggregaterating",
        "healthapplication",
        "medicalentity",
        "offer",
        "product",
        "review",
        "searchaction",
        "softwareapplication",
    }
)


class _ScriptCollector(HTMLParser):
    """Collect the text of every ``application/ld+json`` element."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name.lower(): value or "" for name, value in attrs}
        if tag == "script" and values.get("type", "").lower() == "application/ld+json":
            self._parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._parts is not None:
            self.blocks.append("".join(self._parts))
            self._parts = None

    def handle_data(self, data: str) -> None:
        if self._parts is not None:
            self._parts.append(data)


def _types(value: object) -> set[str]:
    """Return every lowercased ``@type`` reachable inside a JSON-LD value."""

    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "@type" and isinstance(item, str):
                found.add(item.lower())
            found |= _types(item)
    elif isinstance(value, list):
        for item in value:
            found |= _types(item)
    return found


def _keys(value: object) -> set[str]:
    """Return every lowercased mapping key reachable inside a JSON-LD value."""

    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(key.lower())
            found |= _keys(item)
    elif isinstance(value, list):
        for item in value:
            found |= _keys(item)
    return found


def test_home_graph_defines_publisher_site_and_page_once() -> None:
    """The root route is the single place the publisher and site are declared."""

    graph = page_graph(HOME, "Fluctara — Home", "A description.", home=True)
    assert graph["@context"] == "https://schema.org"
    nodes: list[dict[str, Any]] = graph["@graph"]
    assert [node["@type"] for node in nodes] == ["Organization", "WebSite", "WebPage"]
    assert [node["@id"] for node in nodes] == [
        ORGANIZATION_ID,
        WEBSITE_ID,
        f"{HOME}#webpage",
    ]


def test_inner_graph_defines_only_its_own_page() -> None:
    """Inner routes reference the site instead of restating it."""

    graph = page_graph(INNER, "Evidence Lens — Fluctara", "A description.", home=False)
    nodes: list[dict[str, Any]] = graph["@graph"]
    assert [node["@type"] for node in nodes] == ["WebPage"]
    assert nodes[0]["isPartOf"] == {"@id": WEBSITE_ID}


def test_page_node_restates_the_visible_title_and_description() -> None:
    """The graph cannot describe a page different from the rendered one."""

    node = webpage_node(INNER, "Evidence Lens — Fluctara", "What is and is not shown.")
    assert node["url"] == INNER
    assert node["name"] == "Evidence Lens — Fluctara"
    assert node["description"] == "What is and is not shown."
    assert node["inLanguage"] == "en-GB"


def test_website_declares_no_search_action() -> None:
    """The site has no search endpoint, so it must not advertise one."""

    assert "potentialAction" not in website_node()


def test_publisher_matches_the_visible_footer_identity() -> None:
    """Every publisher fact restates something the footer already shows."""

    node = organization_node()
    assert node["name"] == "Fluctara"
    assert node["parentOrganization"]["name"] == "Anulum Institute"
    assert node["email"] == "protoscience@anulum.li"
    assert node["founder"]["identifier"].startswith("https://orcid.org/")


@pytest.mark.parametrize("home", [True, False])
def test_graph_asserts_no_offer_rating_or_health_claim(home: bool) -> None:
    """The truthfulness boundary is enforced, not merely documented."""

    graph = page_graph(HOME if home else INNER, "A title", "A description.", home=home)
    assert not _types(graph) & FORBIDDEN_TYPES
    assert not _keys(graph) & {"offers", "aggregaterating", "review", "potentialaction"}


def test_rendered_block_parses_back_to_the_exact_graph() -> None:
    """Embedding must be lossless: what ships equals what the contract built."""

    html = render_block(HOME, "Fluctara — Home", "A description.", home=True)
    collector = _ScriptCollector()
    collector.feed(html)
    assert len(collector.blocks) == 1
    assert json.loads(collector.blocks[0]) == page_graph(
        HOME, "Fluctara — Home", "A description.", home=True
    )


def test_rendered_block_cannot_be_closed_early_by_page_text() -> None:
    """A title carrying markup escapes to `\\u` rather than ending the element."""

    hostile = 'Fluctara </script><script>alert("x")</script>'
    html = render_block(INNER, hostile, "A & B > C < D", home=False)
    body = re.search(r"<script[^>]*>(.*)</script\s*>", html, re.DOTALL | re.IGNORECASE)
    assert body is not None
    assert "<" not in body.group(1)
    assert ">" not in body.group(1)
    assert "&" not in body.group(1)
    collector = _ScriptCollector()
    collector.feed(html)
    assert len(collector.blocks) == 1
    restored = json.loads(collector.blocks[0])
    assert restored["@graph"][0]["name"] == hostile
    assert restored["@graph"][0]["description"] == "A & B > C < D"


def test_rendered_block_keeps_the_head_indentation() -> None:
    """The block matches the two-space head indentation used site-wide."""

    lines = render_block(INNER, "A title", "A description.", home=False).splitlines()
    assert lines[0] == '  <script type="application/ld+json">'
    assert lines[-1] == "  </script>"
    assert all(line.startswith("  ") for line in lines)
