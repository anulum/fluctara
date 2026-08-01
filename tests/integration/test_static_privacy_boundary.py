# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Static browser privacy boundary tests
"""Prove public and compatibility clients load no third-party browser resource."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

_ROOT = Path(__file__).resolve().parents[2]
_CLIENT_ROOTS = (_ROOT / "docs" / "site", _ROOT / "src" / "fluctara" / "static")
_RESOURCE_LINK_RELS = frozenset({"dns-prefetch", "modulepreload", "preconnect", "stylesheet"})


class _ResourceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag in {"iframe", "img", "script", "source"} and values.get("src"):
            self.urls.append(str(values["src"]))
        if tag == "link" and values.get("href"):
            rels = set(str(values.get("rel", "")).lower().split())
            if rels & _RESOURCE_LINK_RELS:
                self.urls.append(str(values["href"]))


def test_static_clients_embed_only_first_party_resources() -> None:
    external: list[tuple[str, str]] = []
    for client_root in _CLIENT_ROOTS:
        for page in client_root.rglob("*.html"):
            parser = _ResourceParser()
            parser.feed(page.read_text(encoding="utf-8"))
            for url in parser.urls:
                parsed = urlparse(url)
                if parsed.scheme in {"http", "https"} and parsed.hostname not in {
                    "fluctara.com",
                    "www.fluctara.com",
                }:
                    external.append((str(page.relative_to(_ROOT)), url))
    assert external == []
