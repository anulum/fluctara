# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public topic page generator
"""Render the authored topic pages into deterministic static HTML.

The generator owns structure, not words. It refuses to emit a page that omits
the statement of limits or that leads nowhere, so the properties this site is
built to keep cannot be lost by an editor working quickly.

Run with `--check` to assert the committed pages match what the current copy
renders, and with `--self-test` to prove the structural refusals actually fire.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import date
from html import escape
from pathlib import Path

from scripts.generated_header import dated_output

from tools.public_site_shell import breadcrumb, footer, navigation, page_head
from tools.public_topic_content import (
    OWNER_PLACEHOLDER,
    TOPIC_PAGES,
    Figure,
    Section,
    TopicPage,
)

MARKER = "<!-- generated-by: fluctara-public-topic-v1 -->"
BASE_URL = "https://fluctara.com"
MINIMUM_SECTIONS = 2
#: Assembled so licence scanners read this module's own header rather than a
#: template string emitted into newly generated HTML pages.
_HTML_SPDX_TAG = "SPDX-" + "License-Identifier"


class TopicError(RuntimeError):
    """A topic page violates a structural requirement and must not be published."""


def canonical_for(page: TopicPage) -> str:
    """Return the exact canonical URL a topic page publishes under."""

    return f"{BASE_URL}/{page.slug}/"


def validate(page: TopicPage) -> None:
    """Refuse a page that drops a property the site is required to keep."""

    if not page.slug or not page.slug.replace("-", "").isalnum():
        raise TopicError(f"{page.slug!r}: slug must be lowercase alphanumeric with hyphens")
    if len(page.sections) < MINIMUM_SECTIONS:
        raise TopicError(f"{page.slug}: expected at least {MINIMUM_SECTIONS} sections")
    if not page.boundary.strip():
        raise TopicError(f"{page.slug}: a page must state what it does not claim")
    if not page.related:
        raise TopicError(f"{page.slug}: a page must link onward")
    if not page.description.strip():
        raise TopicError(f"{page.slug}: a meta description is required")
    for section in page.sections:
        if not (section.paragraphs or section.rows or section.bullets or section.figures):
            raise TopicError(f"{page.slug}: section {section.heading!r} has no content")


def render_figure(figure: Figure) -> str:
    """Render one authored illustration with its category label and caption.

    The SVG is authored markup from `public_topic_content` and is emitted
    verbatim; every surrounding value is escaped.
    """

    stamp = f'<span class="visual-stamp">{escape(figure.stamp)}</span>' if figure.stamp else ""
    return (
        '<figure class="topic-figure">'
        f'<div class="topic-figure-visual">{figure.svg}{stamp}</div>'
        f"<figcaption><span>{escape(figure.label)}</span>"
        f"<h3>{escape(figure.heading)}</h3><p>{escape(figure.caption)}</p></figcaption>"
        "</figure>"
    )


def render_section(section: Section, number: int) -> str:
    """Render one section as prose, a definition list, bullets, or a combination.

    The number carries the landing page's editorial device onto these pages:
    a small cyan ordinal above the heading. It states position and nothing
    else, so it adds no copy that an author did not write.
    """

    parts = [
        f'    <p class="eyebrow"><span>{number:02d}</span></p>',
        f"    <h2>{escape(section.heading)}</h2>",
    ]
    parts.extend(f"    <p>{escape(paragraph)}</p>" for paragraph in section.paragraphs)
    if section.rows:
        entries = "".join(
            f"<div><dt>{escape(row.term)}</dt><dd>{escape(row.detail)}</dd></div>"
            for row in section.rows
        )
        parts.append(f'    <dl class="topic-rows">{entries}</dl>')
    if section.bullets:
        items = "".join(f"<li>{escape(bullet)}</li>" for bullet in section.bullets)
        parts.append(f'    <ul class="topic-bullets">{items}</ul>')
    if section.figures:
        figures = "".join(render_figure(figure) for figure in section.figures)
        parts.append(f'    <div class="topic-figures">{figures}</div>')
    return "\n".join(parts)


def _evidence_switcher(slug: str) -> str:
    """Return a reciprocal Evidence surface switcher for the architecture page."""

    if slug != "evidence-architecture":
        return ""
    return (
        '\n    <nav class="evidence-surface-switch" aria-label="Evidence surfaces">'
        "<span>Evidence views:</span>"
        '<a href="/evidence-architecture/" aria-current="page">'
        "Methodology &amp; three layers</a>"
        '<a href="/evidence/">Evidence Lens — reviewed records</a>'
        "</nav>"
    )


def _statistics_spdx_header(year: int) -> str:
    """Return the canonical HTML comment licence header for ``/statistics/``."""

    return (
        "<!--\n"
        f"{_HTML_SPDX_TAG}: AGPL-3.0-or-later\n"
        "Commercial license available\n"
        f"© Concepts 1996–{year} Miroslav Šotek. All rights reserved.\n"
        f"© Code 2020–{year} Miroslav Šotek. All rights reserved.\n"
        "ORCID: 0009-0009-3560-0851\n"
        "Contact: www.anulum.li | protoscience@anulum.li\n"
        "Fluctara — Public aggregate user statistics page\n"
        "-->\n"
    )


def _statistics_readout(slug: str) -> str:
    """Return the fixed-height live aggregate readout card for ``/statistics/``."""

    if slug != "statistics":
        return ""
    return (
        '    <section id="public-statistics-card" class="statistics-card" '
        'data-statistics-state="unavailable" aria-labelledby="public-statistics-heading">\n'
        '      <div class="statistics-card-header">\n'
        '        <h2 id="public-statistics-heading">Latest published snapshot</h2>\n'
        '        <p id="public-statistics-status" class="statistics-status" '
        'role="status" aria-live="polite">Statistics unavailable</p>\n'
        "      </div>\n"
        '      <dl class="statistics-metrics">\n'
        '        <div class="statistics-metric">\n'
        "          <dt>Registered users</dt>\n"
        '          <dd id="public-statistics-users">&mdash;</dd>\n'
        "        </div>\n"
        '        <div class="statistics-metric">\n'
        "          <dt>As of (UTC)</dt>\n"
        '          <dd id="public-statistics-date">&mdash;</dd>\n'
        "        </div>\n"
        "      </dl>\n"
        "    </section>\n"
    )


def render(page: TopicPage, *, target: Path | None = None, today: date | None = None) -> str:
    """Render one complete topic page."""

    validate(page)
    canonical = canonical_for(page)
    crumbs = breadcrumb([("Home", "/"), (page.heading, None)])
    # Named from the route, so the label is the page's own address rather
    # than a phrase nobody authored.
    kicker = page.slug.replace("-", " ")
    sections = "\n".join(
        render_section(section, index) for index, section in enumerate(page.sections, start=1)
    )
    related = "".join(
        f'<li><a href="{escape(href, quote=True)}">{escape(label)}</a></li>'
        for href, label in page.related
    )
    is_statistics = page.slug == "statistics"
    body = (
        page_head(
            page.title,
            page.description,
            canonical,
            1,
            marker=MARKER,
            public_statistics_api=is_statistics,
            extra_stylesheet="topic.css",
            extra_scripts=("statistics.js",) if is_statistics else (),
        )
        + navigation(f"/{page.slug}/")
        + f"""
<main id="main-content" class="topic-main">
  <div class="container">
    {crumbs}
    <header class="section-intro topic-header">
      <p class="eyebrow">{escape(kicker)}</p>
      <h1>{escape(page.heading)}</h1>
      <p class="topic-lede">{escape(page.lede)}</p>
    </header>{_evidence_switcher(page.slug)}
  </div>
  <div class="container">
   <div class="topic-container">
{_statistics_readout(page.slug)}{sections}
    <aside class="topic-boundary" aria-label="Stated limits">
      <h2>What this page does not claim</h2>
      <p>{escape(page.boundary)}</p>
    </aside>
    <nav class="topic-related" aria-label="Related pages">
      <h2>Continue</h2>
      <ul>{related}</ul>
    </nav>
   </div>
  </div>
"""
        + footer(1, canonical)
    )
    if not is_statistics:
        return body
    return dated_output(
        target, today or date.today(), lambda year: _statistics_spdx_header(year) + body
    )


def build(site_root: Path, *, today: date | None = None) -> list[Path]:
    """Write every topic page and return the paths written."""

    written: list[Path] = []
    for page in TOPIC_PAGES:
        if held_as_draft(page):
            print(f"  held as draft (owner decisions outstanding): {page.slug}")
            continue
        target = site_root / page.slug / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render(page, target=target, today=today), encoding="utf-8")
        written.append(target)
    return written


def held_as_draft(page: TopicPage) -> bool:
    """Whether a page still contains a fact only the owner can supply.

    A legal page whose seller, registered address or governing law is a marker is
    not a page that should be one forgotten commit away from the web. The
    generator refuses to write it at all, so a draft lives in source where it can
    be reviewed and cannot reach a buyer by being overlooked.
    """

    return OWNER_PLACEHOLDER in render(page)


def write_drafts(review_root: Path, *, today: date | None = None) -> list[Path]:
    """Render the held pages somewhere private so they can actually be read.

    A draft nobody can look at is reviewed by nobody. These go under
    ``docs/internal``, which is private and ignored, so the text can be read as a
    page rather than as a Python literal without being one mistake away from the
    public site.
    """

    written: list[Path] = []
    for page in TOPIC_PAGES:
        if not held_as_draft(page):
            continue
        target = review_root / page.slug / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render(page, target=target, today=today), encoding="utf-8")
        written.append(target)
    return written


def check(site_root: Path, *, today: date | None = None) -> list[str]:
    """Report every topic page whose committed bytes differ from the render."""

    drift: list[str] = []
    for page in TOPIC_PAGES:
        if held_as_draft(page):
            continue
        target = site_root / page.slug / "index.html"
        if not target.is_file():
            drift.append(f"{page.slug}: page is missing")
            continue
        if target.read_text(encoding="utf-8") != render(page, target=target, today=today):
            drift.append(f"{page.slug}: committed page differs from the current copy")
    return drift


def self_test() -> list[str]:
    """Prove each structural refusal fires on a page that violates it."""

    failures: list[str] = []
    sample = TOPIC_PAGES[0]
    cases: list[tuple[str, TopicPage]] = [
        ("does not claim", replace(sample, boundary="   ")),
        ("link onward", replace(sample, related=())),
        ("at least", replace(sample, sections=sample.sections[:1])),
        ("meta description", replace(sample, description="")),
        ("slug must be", replace(sample, slug="Not A Slug")),
        (
            "has no content",
            replace(sample, sections=(Section(heading="Empty"), *sample.sections)),
        ),
    ]
    for expected, mutated in cases:
        try:
            render(mutated)
        except TopicError as error:
            if expected not in str(error):
                failures.append(f"{expected!r}: raised the wrong refusal: {error}")
        else:
            failures.append(f"{expected!r}: a violating page rendered without refusal")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("docs/site"))
    parser.add_argument(
        "--drafts",
        type=Path,
        help="Render pages held for owner decisions into this private directory",
    )
    parser.add_argument("--check", action="store_true", help="Fail if committed pages drift")
    parser.add_argument("--self-test", action="store_true", help="Prove the refusals fire")
    args = parser.parse_args()

    if args.self_test:
        failures = self_test()
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        if failures:
            return 1
        print(f"public-topic-site self-test: PASS ({len(TOPIC_PAGES)} pages)")
        return 0

    if args.drafts is not None:
        written = write_drafts(args.drafts.resolve())
        for path in written:
            print(f"  draft: {path}")
        print(f"public-topic-site drafts: {len(written)} page(s) held for owner decisions")
        return 0

    site_root = args.site.resolve()
    if args.check:
        drift = check(site_root)
        for item in drift:
            print(f"FAIL: {item}", file=sys.stderr)
        if drift:
            return 1
        print(f"public-topic-site: PASS ({len(TOPIC_PAGES)} pages match)")
        return 0

    written = build(site_root)
    print(f"public-topic-site: wrote {len(written)} pages")
    for path in written:
        print(f"  {path.relative_to(site_root)}: {path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
