# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Links and fragments in the assembled public website
"""Resolve same-origin references in the exact tree uploaded to Pages."""

import argparse
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from tools.public_atlas_addresses import view_addresses
from tools.public_seo_site import BASE_URL, VERIFICATION_FILE

# The releases publish the versioned manual here, beside the site, and the address leads to the
# latest one. The build must not contain it (publish_site_branch.sh), so it cannot be looked up.
RELEASED_MANUAL = "/manual/"


def check_links(site: Path) -> tuple[int, int]:
    """Resolve local references and require a navigation path to every canonical page."""
    site = site.resolve(strict=True)
    anchors = {}
    references = []
    navigation: dict[Path, set[Path]] = defaultdict(set)
    indexable = set()
    for path in sorted(site.rglob("*.html")):
        relative = path.relative_to(site).as_posix()
        if VERIFICATION_FILE.fullmatch(relative):
            continue
        route = "/" + relative
        if path.name == "index.html":
            route = route.removesuffix("index.html")
        doc = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        anchors[path] = {str(tag["id"]) for tag in doc.select("[id]")}
        if doc.select_one('link[rel~="canonical"]'):
            indexable.add(path)
        for element in doc.select("[href], [src], [data-preview-src], form[action]"):
            for attribute in ("href", "src", "data-preview-src", "action"):
                value = element.get(attribute)
                if value:
                    url = urlsplit(urljoin(BASE_URL + route, str(value)))
                    if (
                        url.scheme in {"https", "http"}
                        and url.hostname == urlsplit(BASE_URL).hostname
                    ):
                        references.append((path, url, element.name == "a"))
    for page, views in view_addresses(site).items():
        anchors[page] |= views
    errors = set()
    for source, url, link in references:
        if url.path == RELEASED_MANUAL:
            continue
        dest = (site / unquote(url.path).lstrip("/")).resolve()
        if dest.is_dir():
            dest = dest / "index.html"
        if not dest.is_relative_to(site) or not dest.is_file():
            errors.add(f"{source.relative_to(site)}: missing {url.path}")
        elif dest in anchors:
            if link:
                navigation[source].add(dest)
            fragment = unquote(url.fragment)
            if fragment and fragment not in anchors[dest]:
                errors.add(f"{source.relative_to(site)}: missing {url.path}#{fragment}")
    reached = set()
    pending = [site / "index.html"]
    while pending:
        page = pending.pop()
        if page not in reached:
            reached.add(page)
            pending.extend(navigation[page] - reached)
    for page in indexable - reached:
        errors.add(f"{page.relative_to(site)}: no navigation path from the homepage")
    if errors:
        raise ValueError("\n".join(sorted(errors)))
    return len(anchors), len(references)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    pages, refs = check_links(parser.parse_args().site)
    print(f"Checked {refs} local references across {pages} pages.")
