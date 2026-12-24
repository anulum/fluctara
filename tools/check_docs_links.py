# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Link checks for the assembled documentation and website
"""Check rendered links locally and run a cacheable public hyperlink audit."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.public_atlas_addresses import view_patterns


class HyperlinkParser(HTMLParser):
    """Collect HTTP navigation links from a rendered HTML document."""

    def __init__(self) -> None:
        """Start from an empty set of public destinations."""
        super().__init__()
        self.destinations: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Collect anchor destinations without treating form actions as GET links."""
        if tag != "a":
            return
        href = dict(attrs).get("href")
        if href and urlsplit(href).scheme in {"https", "http"}:
            self.destinations.add(href)


def external_links(lychee: str, directories: tuple[Path, ...], cache: Path, report: Path) -> int:
    """Probe rendered HTTP hyperlinks with a persistent response cache."""
    destinations: set[str] = set()
    for directory in directories:
        for path in directory.rglob("*.html"):
            doc = HyperlinkParser()
            doc.feed(path.read_text(encoding="utf-8"))
            destinations.update(doc.destinations)
    if not destinations:
        raise ValueError("Expected at least one HTTP hyperlink in rendered documentation")

    source = cache / "external-links.md"
    source.write_text(
        "\n".join(f"<{url}>" for url in sorted(destinations)) + "\n", encoding="utf-8"
    )
    return subprocess.run(
        [
            lychee,
            "--cache",
            "--max-cache-age",
            "1d",
            "--scheme",
            "https",
            "--scheme",
            "http",
            "--exclude-all-private",
            "--max-concurrency",
            "8",
            "--timeout",
            "8",
            "--max-retries",
            "1",
            "--no-progress",
            "--format",
            "json",
            "--output",
            str(report),
            "--",
            str(source),
        ],
        cwd=cache,
        check=False,
    ).returncode


def answered_views(site: Path) -> list[str]:
    """Return one Lychee pattern per atlas page for the fragments its script answers.

    Such a fragment names a view, not an element, so Lychee cannot find it. Every other
    fragment of the page stays checked.
    """
    patterns = []
    for page, views in view_patterns(site).items():
        address = re.escape(page.as_uri())
        if page.name == "index.html":
            # Lychee resolves a directory URL without its trailing slash.
            address = re.escape(page.parent.as_uri()) + r"(?:/index\.html|/)?"
        patterns.append(f"^{address}#(?:{views.pattern})$")
    return patterns


def main() -> int:
    """Run offline links on actual build outputs or audit external hyperlinks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, required=True, help="Parent of the manual and Sphinx trees"
    )
    parser.add_argument("--site", type=Path, required=True, help="Rendered product website root")
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--lychee", default="lychee")
    parser.add_argument("--external-report", type=Path)
    args = parser.parse_args()
    lychee = shutil.which(args.lychee)
    if lychee is None:
        parser.error(f"Install the pinned Lychee executable: {args.lychee}")
    lychee = str(Path(lychee).resolve())
    root = args.root.resolve()
    manual, sphinx, site = root / "manual", root / "sphinx", args.site.resolve()
    for path in (manual, sphinx, site):
        if not (path / "index.html").is_file():
            parser.error(f"Missing rendered index page at {path}")
    cache = args.cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    if args.external_report:
        report = args.external_report.resolve()
        report.parent.mkdir(parents=True, exist_ok=True)
        return external_links(lychee, (manual, sphinx, site), cache, report)

    # The strict MkDocs build checks anchors in source. Lychee can resolve a
    # directory's index.html yet misread valid fragments in its directory URL.
    # The website links to elements behind such URLs, so there the index is named.
    for directory, link_root, fragments, index in (
        (manual, root, "none", ()),
        (sphinx, root, "anchor-only", ()),
        (site, site, "anchor-only", ("--index-files=index.html",)),
    ):
        check = subprocess.run(
            [
                lychee,
                "--offline",
                "--no-progress",
                f"--include-fragments={fragments}",
                *index,
                *(f"--exclude={view}" for view in answered_views(directory)),
                "--root-dir",
                str(link_root),
                "--",
                str(directory / "**" / "*.html"),
            ],
            cwd=cache,
            check=False,
        )
        if check.returncode:
            return check.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
