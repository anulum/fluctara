# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public /explore/ system directory hub generator
"""Generate and validate the strict-CSP ``/explore/`` annotated directory hub.

Every numeric count shown on ``/explore/`` is derived at build time from the
live site artefacts (``docs/site/js/sensory-data.js``,
``operations/catalogue/build_offers.json``, and ``tools/public_site_shell.py``)
so the directory cannot drift from ``/sensory/``, ``/programmes/``, or
``/visual/``. Stdlib-only beyond ``tools.public_site_shell`` so static Pages
CI validates freshness without installing the runtime package.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

from tools.public_site_shell import (
    BASE_URL,
    PREVIEW_DIALOG,
    breadcrumb,
    footer,
    navigation,
    page_head,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OFFERS_PATH = REPO_ROOT / "operations/catalogue/build_offers.json"
MARKER = "<!-- generated-by: fluctara-public-explore-v1 -->"
CANONICAL_URL = f"{BASE_URL}/explore/"
PAGE_TITLE = "Explore the System — Annotated Directory — Fluctara"
PAGE_DESCRIPTION = (
    "Browse every public Fluctara explanation, living evidence record, "
    "programme surface, developer guide, and legal notice with live counts."
)
BOUNDARY_TEXT = (
    "This directory indexes public documentation, living records, and catalogue "
    "surfaces. Listing a research lane, an experimental Lab capability, or a "
    "planned hardware route does not imply clinical validation, medical efficacy, "
    "or availability for sale. Fluctara is not a medical device and does not "
    "diagnose, treat, or replace professional care."
)
HTML_BYTE_BUDGET = 25_000
AUDIO_PREVIEW_MODES = frozenset({"lissajous", "oscilloscope", "spectrum"})
STIMULUS_PREVIEW_MODES = frozenset({"entrainment"})

_SENSORY_JSON_RE = re.compile(
    r"window\.FLUCTARA_BODY_MAP\s*=\s*Object\.freeze\((\{.*\})\);",
    re.DOTALL,
)
_PREVIEW_MODE_RE = re.compile(r'data-preview-mode="([^"]+)"')


class ExploreSiteError(RuntimeError):
    """Raised when ``/explore/`` counts, targets, or structure violate a gate."""


@dataclass(frozen=True)
class LiveCounts:
    """Build-time counts derived directly from live site and catalogue sources."""

    interfaces: int
    loops: int
    total_devices: int
    hardware_devices: int
    simulated_devices: int
    programmes: int
    total_views: int
    audio_views: int
    plate_views: int
    stimulus_views: int


@dataclass(frozen=True)
class DirectoryCard:
    """One annotated route card inside a category grid."""

    href: str
    kicker: str
    title: str
    description: str


@dataclass(frozen=True)
class DirectoryCategory:
    """One of the five approved ``/explore/`` categories."""

    slug: str
    heading: str
    scope: str
    cards: tuple[DirectoryCard, ...]


LEGAL_STRIP_LINKS: tuple[tuple[str, str], ...] = (
    ("/accessibility.html", "Accessibility"),
    ("/privacy-policy.html", "Privacy policy"),
    ("/terms.html", "Terms"),
    ("/terms-of-sale/", "Terms of sale"),
    ("/statutory-rights/", "Statutory rights"),
)

RELATED_LINKS: tuple[tuple[str, str], ...] = (
    ("/", "Return to the Fluctara landing page"),
    ("/sensory/", "Open the interactive sensory body map"),
    ("/programmes/", "Preview prepared audio programmes"),
    ("/safety/", "Read listening safety and boundaries"),
)


def _extract_sensory_snapshot(sensory_js_path: Path) -> Mapping[str, object]:
    if not sensory_js_path.is_file():
        raise ExploreSiteError(f"missing sensory snapshot: {sensory_js_path}")
    text = sensory_js_path.read_text(encoding="utf-8")
    match = _SENSORY_JSON_RE.search(text)
    if match is None:
        raise ExploreSiteError("sensory-data.js does not expose FLUCTARA_BODY_MAP")
    parsed = json.loads(match.group(1))
    if not isinstance(parsed, Mapping):
        raise ExploreSiteError("FLUCTARA_BODY_MAP payload must be a JSON object")
    return parsed


def _load_offer_count(offers_path: Path) -> int:
    if not offers_path.is_file():
        raise ExploreSiteError(f"missing build offers manifest: {offers_path}")
    parsed = json.loads(offers_path.read_text(encoding="utf-8"))
    if not isinstance(parsed, Mapping):
        raise ExploreSiteError("build_offers.json must be a JSON object")
    offers = parsed.get("offers")
    if not isinstance(offers, Sequence) or isinstance(offers, str) or not offers:
        raise ExploreSiteError("build_offers.json must list a non-empty offers array")
    return len(offers)


def load_live_counts(
    site_root: Path,
    *,
    offers_path: Path = DEFAULT_OFFERS_PATH,
    preview_dialog_html: str = PREVIEW_DIALOG,
) -> LiveCounts:
    """Derive every count shown on ``/explore/`` from live build sources."""

    snapshot = _extract_sensory_snapshot(site_root / "js/sensory-data.js")
    interfaces = snapshot.get("interfaces")
    loops = snapshot.get("loops")
    catalog_devices = snapshot.get("catalog_devices")
    if not isinstance(interfaces, Sequence) or isinstance(interfaces, str) or not interfaces:
        raise ExploreSiteError("sensory snapshot missing interfaces sequence")
    if not isinstance(loops, Sequence) or isinstance(loops, str) or not loops:
        raise ExploreSiteError("sensory snapshot missing loops sequence")
    if not isinstance(catalog_devices, Mapping) or not catalog_devices:
        raise ExploreSiteError("sensory snapshot missing catalog_devices mapping")

    simulated = sum(
        1
        for rec in catalog_devices.values()
        if isinstance(rec, Mapping) and rec.get("public_status") == "simulated"
    )
    total_devices = len(catalog_devices)
    hardware = total_devices - simulated

    modes = _PREVIEW_MODE_RE.findall(preview_dialog_html)
    if not modes:
        raise ExploreSiteError("preview dialog exposes no data-preview-mode controls")
    audio_views = sum(1 for mode in modes if mode in AUDIO_PREVIEW_MODES)
    stimulus_views = sum(1 for mode in modes if mode in STIMULUS_PREVIEW_MODES)
    plate_views = len(modes) - audio_views - stimulus_views
    if audio_views <= 0 or plate_views <= 0 or stimulus_views <= 0:
        raise ExploreSiteError("preview dialog view categories are incomplete")

    return LiveCounts(
        interfaces=len(interfaces),
        loops=len(loops),
        total_devices=total_devices,
        hardware_devices=hardware,
        simulated_devices=simulated,
        programmes=_load_offer_count(offers_path),
        total_views=len(modes),
        audio_views=audio_views,
        plate_views=plate_views,
        stimulus_views=stimulus_views,
    )


def build_categories(counts: LiveCounts) -> tuple[DirectoryCategory, ...]:
    """Assemble the five approved ``/explore/`` categories using live counts."""

    return (
        DirectoryCategory(
            slug="how-it-works",
            heading="How it works",
            scope=(
                "How structured audio is synthesised, sequenced into sessions, "
                "visualised, and coupled to body sensors."
            ),
            cards=(
                DirectoryCard(
                    href="/technology/",
                    kicker="Signal",
                    title="How the signal is built",
                    description=(
                        "Binaural, monaural, and isochronic construction, seeded noise "
                        "layers, spatial placement, and EBU loudness measurement."
                    ),
                ),
                DirectoryCard(
                    href="/sessions/",
                    kicker="Runtime",
                    title="Sessions and declared limits",
                    description=(
                        "Protocol phases, duration scaling, the five preflight states, "
                        "readiness tiers, and what a delivery record does not prove."
                    ),
                ),
                DirectoryCard(
                    href="/visual/",
                    kicker="Visual",
                    title="The visual layer",
                    description=(
                        f"{counts.total_views} browser visual views: {counts.audio_views} "
                        f"audio-derived views, {counts.plate_views} labelled computed plate "
                        f"figures, and {counts.stimulus_views} opt-in visual-entrainment "
                        "stimulus behind a photosensitivity gate."
                    ),
                ),
                DirectoryCard(
                    href="/sensory/",
                    kicker="Sensors",
                    title="Sensory body map",
                    description=(
                        f"Interactive atlas across {counts.interfaces} body sites, "
                        f"{counts.loops} closed-loop pathways, browser compatibility, EEG "
                        f"10–20 montages, and {counts.total_devices} catalogued devices "
                        f"({counts.hardware_devices} hardware devices and "
                        f"{counts.simulated_devices} simulated)."
                    ),
                ),
            ),
        ),
        DirectoryCategory(
            slug="trust-and-evidence",
            heading="Trust and evidence",
            scope=(
                "Where claims stop, how research and technical records stay separate, "
                "and how safety, privacy, and file licences are enforced."
            ),
            cards=(
                DirectoryCard(
                    href="/evidence-architecture/",
                    kicker="Evidence",
                    title="Evidence architecture",
                    description=(
                        "How technical verification, research evaluation, and personal "
                        "questions are kept distinct and enforced across every release."
                    ),
                ),
                DirectoryCard(
                    href="/evidence/",
                    kicker="Living record",
                    title="Evidence Lens",
                    description=(
                        "Published research findings with method, uncertainty, limitations, "
                        "and expiry attached; shown as empty when nothing passes review."
                    ),
                ),
                DirectoryCard(
                    href="/reliability/",
                    kicker="Living record",
                    title="Reliability",
                    description=(
                        "Published technical verification records, never padded with weaker "
                        "material while a verification lane is empty."
                    ),
                ),
                DirectoryCard(
                    href="/safety/",
                    kicker="Safety",
                    title="Listening safety",
                    description=(
                        "Volume guidance, when to stop, when not to listen, "
                        "photosensitivity gates, and the strict non-medical boundary."
                    ),
                ),
                DirectoryCard(
                    href="/data-and-privacy/",
                    kicker="Data",
                    title="Data and privacy",
                    description=(
                        "Sealed profile fields, what a session records, local-only "
                        "preferences, and browser-enforced CSP boundaries across this site."
                    ),
                ),
                DirectoryCard(
                    href="/licence/",
                    kicker="Licence",
                    title="File licence",
                    description=(
                        "What purchasers and listeners are permitted to do with downloaded "
                        "audio and audiovisual files, and what remains reserved."
                    ),
                ),
            ),
        ),
        DirectoryCategory(
            slug="programmes-and-plans",
            heading="Programmes and plans",
            scope=(
                "Ready-made audio downloads, named programme sets, and transparent "
                "pricing across direct purchases and application tiers."
            ),
            cards=(
                DirectoryCard(
                    href="/programmes/",
                    kicker="Catalogue",
                    title="Prebuilt programmes",
                    description=(
                        f"Preview {counts.programmes} prepared programmes and inspect "
                        "checkout availability. Available editions use guest checkout in "
                        "EUR with no app account required."
                    ),
                ),
                DirectoryCard(
                    href="/collections/",
                    kicker="Sets",
                    title="Collections",
                    description=(
                        "Named sets of exact programme versions. Grouping never widens the "
                        "evidence or safety status of any member programme."
                    ),
                ),
                DirectoryCard(
                    href="/pricing/",
                    kicker="Plans",
                    title="Pricing and memberships",
                    description=(
                        "Compare one-off EUR downloads (4–18 EUR, plus VAT where "
                        "applicable, calculated at checkout) with Free, Premium, Pro, and "
                        "Enterprise application tiers listed in CHF."
                    ),
                ),
            ),
        ),
        DirectoryCategory(
            slug="build",
            heading="Build",
            scope=(
                "Programmatic access, native audio acceleration, command-line workflows, "
                "and open-source or commercial licensing."
            ),
            cards=(
                DirectoryCard(
                    href="/developers/",
                    kicker="Build",
                    title="For developers",
                    description=(
                        "API overview, command-line entry points, Rust and WebAudio "
                        "synthesis, and AGPL-3.0-or-later or commercial licensing."
                    ),
                ),
            ),
        ),
        DirectoryCategory(
            slug="about",
            heading="About",
            scope=(
                "Direct answers, authorship, licensing, updates feed, and standalone "
                "legal and statutory notices."
            ),
            cards=(
                DirectoryCard(
                    href="/faq/",
                    kicker="Answers",
                    title="Questions and direct answers",
                    description=(
                        "Headphones, accounts, safety, sensor readiness, visual modes, "
                        "and billing — answered plainly."
                    ),
                ),
                DirectoryCard(
                    href="/about/",
                    kicker="Project",
                    title="About this project",
                    description=(
                        "Authorship, founder ORCID, licensing, language status, Atom "
                        "updates feed, and how corrections are submitted and logged."
                    ),
                ),
                DirectoryCard(
                    href="/statistics/",
                    kicker="Aggregate",
                    title="Public statistics",
                    description=(
                        "Daily aggregate count of registered external accounts as of "
                        "the stated UTC date, excluding team accounts."
                    ),
                ),
            ),
        ),
    )


def _route_target(site_root: Path, href: str) -> Path:
    clean = href.lstrip("/")
    if href.endswith("/"):
        return site_root / clean / "index.html"
    return site_root / clean


def _validate_targets(
    site_root: Path,
    categories: Sequence[DirectoryCategory],
) -> None:
    for cat in categories:
        for card in cat.cards:
            target = _route_target(site_root, card.href)
            if not target.is_file():
                raise ExploreSiteError(f"missing directory target for {card.href!r}: {target}")
    for href, _ in LEGAL_STRIP_LINKS:
        target = _route_target(site_root, href)
        if not target.is_file():
            raise ExploreSiteError(f"missing legal strip target for {href!r}: {target}")


def _render_category(category: DirectoryCategory, number: int) -> str:
    cards_html = "".join(
        f'<a class="topic-explore-card" href="{escape(card.href, quote=True)}">'
        f"<span>{escape(card.kicker)}</span>"
        f"<h3>{escape(card.title)}</h3>"
        f"<p>{escape(card.description)}</p></a>"
        for card in category.cards
    )
    legal_html = ""
    if category.slug == "about":
        strip_links = "".join(
            f'<a href="{escape(href, quote=True)}">{escape(label)}</a>'
            for href, label in LEGAL_STRIP_LINKS
        )
        legal_html = (
            '\n      <nav class="topic-legal-strip" aria-label="Legal documents">'
            f"<span>Legal</span>{strip_links}</nav>"
        )
    return (
        f'    <section id="{escape(category.slug, quote=True)}" '
        'class="topic-explore-section">\n'
        f'      <p class="eyebrow"><span>{number:02d}</span></p>\n'
        f"      <h2>{escape(category.heading)}</h2>\n"
        f"      <p>{escape(category.scope)}</p>\n"
        f'      <div class="topic-explore-grid">{cards_html}</div>'
        f"{legal_html}\n"
        "    </section>"
    )


def validate_rendered_html(html: str) -> None:
    """Refuse missing boundary copy, inline styles, or byte-budget overflow."""

    if "not a medical device" not in html.lower() or "does not claim" not in html.lower():
        raise ExploreSiteError("explore page must state the non-medical boundary explicitly")
    if ' style="' in html.lower() or " style='" in html.lower():
        raise ExploreSiteError("explore page must not contain inline styles")
    size = len(html.encode("utf-8"))
    if size > HTML_BYTE_BUDGET:
        raise ExploreSiteError(
            f"explore/index.html byte budget exceeded: {size} > {HTML_BYTE_BUDGET}"
        )


def render(
    site_root: Path,
    *,
    offers_path: Path = DEFAULT_OFFERS_PATH,
    boundary_text: str = BOUNDARY_TEXT,
    preview_dialog_html: str = PREVIEW_DIALOG,
) -> str:
    """Render deterministic static HTML for ``docs/site/explore/index.html``."""

    if not boundary_text.strip() or "not a medical device" not in boundary_text.lower():
        raise ExploreSiteError("boundary_text must state the non-medical limit explicitly")

    counts = load_live_counts(
        site_root, offers_path=offers_path, preview_dialog_html=preview_dialog_html
    )
    categories = build_categories(counts)
    _validate_targets(site_root, categories)

    crumbs = breadcrumb([("Home", "/"), ("Explore the system", None)])
    jump_links = "".join(
        f'<a href="#{escape(cat.slug, quote=True)}">{escape(cat.heading)}</a>' for cat in categories
    )
    sections_html = "\n".join(
        _render_category(cat, idx) for idx, cat in enumerate(categories, start=1)
    )
    related_html = "".join(
        f'<li><a href="{escape(href, quote=True)}">{escape(label)}</a></li>'
        for href, label in RELATED_LINKS
    )

    html = (
        page_head(
            PAGE_TITLE,
            PAGE_DESCRIPTION,
            CANONICAL_URL,
            1,
            marker=MARKER,
            extra_stylesheet="topic.css",
        )
        + navigation("/explore/")
        + f"""
<main id="main-content" class="topic-main">
  <div class="container">
    {crumbs}
    <header class="section-intro topic-header">
      <p class="eyebrow">explore</p>
      <h1>Explore Fluctara by topic</h1>
      <p class="topic-lede">Every public explanation, living record, programme surface, \
developer guide, and legal notice in one annotated index, with live counts derived at \
build time.</p>
      <nav class="explore-jump" aria-label="Topic categories">{jump_links}</nav>
    </header>
  </div>
  <div class="container">
   <div class="topic-explore-wide">
{sections_html}
    <aside class="topic-boundary" aria-label="Stated limits">
      <h2>What this page does not claim</h2>
      <p>{escape(boundary_text)}</p>
    </aside>
    <nav class="topic-related" aria-label="Related pages">
      <h2>Continue</h2>
      <ul>{related_html}</ul>
    </nav>
   </div>
  </div>
"""
        + footer(1, CANONICAL_URL)
    )
    validate_rendered_html(html)
    return html


def build(site_root: Path, *, offers_path: Path = DEFAULT_OFFERS_PATH) -> Path:
    """Write ``docs/site/explore/index.html`` and return the written path."""

    html = render(site_root, offers_path=offers_path)
    target = site_root / "explore/index.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return target


def check(site_root: Path, *, offers_path: Path = DEFAULT_OFFERS_PATH) -> list[str]:
    """Return freshness/drift errors for ``docs/site/explore/index.html``."""

    target = site_root / "explore/index.html"
    if not target.is_file():
        return [f"missing generated file: {target.relative_to(site_root)}"]
    try:
        expected = render(site_root, offers_path=offers_path)
    except ExploreSiteError as error:
        return [f"explore/index.html: {error}"]
    actual = target.read_text(encoding="utf-8")
    if actual != expected:
        return ["explore/index.html differs from live build counts or template"]
    return []


def self_test(site_root: Path, *, offers_path: Path = DEFAULT_OFFERS_PATH) -> int:
    """Prove every refusal control fails closed on mutated fixtures."""

    valid_html = render(site_root, offers_path=offers_path)
    probes: tuple[tuple[str, str, object], ...] = (
        (
            "missing boundary",
            "non-medical",
            lambda: render(site_root, offers_path=offers_path, boundary_text="   "),
        ),
        (
            "inline style",
            "inline styles",
            lambda: validate_rendered_html(
                valid_html.replace("<main ", '<main style="color:red" ', 1)
            ),
        ),
        (
            "byte budget overflow",
            "byte budget exceeded",
            lambda: validate_rendered_html(valid_html + (" " * HTML_BYTE_BUDGET)),
        ),
        (
            "missing offers file",
            "missing build offers manifest",
            lambda: render(site_root, offers_path=site_root / "nonexistent-offers.json"),
        ),
    )
    for label, expected, fn in probes:
        assert callable(fn)
        try:
            fn()
        except ExploreSiteError as error:
            if expected not in str(error):
                raise ExploreSiteError(
                    f"self-test {label!r}: got {error!r}, expected {expected!r}"
                ) from error
        else:
            raise ExploreSiteError(f"self-test {label!r}: expected ExploreSiteError")
    return len(probes)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for building, checking, and self-testing ``/explore/``."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("docs/site"))
    parser.add_argument("--check", action="store_true", help="Fail if committed file drifts")
    parser.add_argument("--self-test", action="store_true", help="Prove refusals fail closed")
    args = parser.parse_args(argv)
    site_root = args.site.resolve()

    if args.self_test:
        count = self_test(site_root)
        print(f"public-explore-site self-test: PASS ({count} negative controls)")
        return 0
    if args.check:
        drift = check(site_root)
        for item in drift:
            print(f"FAIL: {item}", file=sys.stderr)
        if drift:
            return 1
        counts = load_live_counts(site_root)
        print(
            f"public-explore-site: PASS ({counts.total_devices} devices, "
            f"{counts.programmes} programmes, {counts.total_views} views)"
        )
        return 0
    written = build(site_root)
    print(
        f"public-explore-site: wrote {written.relative_to(site_root)} ({written.stat().st_size} B)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
