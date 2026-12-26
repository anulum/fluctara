# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — deterministic public SEO and indexability gate
"""Build and validate the public site's technical SEO projection."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
from xml.sax.saxutils import quoteattr as xml_quoteattr

from scripts.generated_header import dated_output

from tools.public_site_shell import SUPPLIER
from tools.public_structured_data import page_graph

BASE_URL = "https://fluctara.com"
INDEX_ROBOTS = "index,follow,max-image-preview:large"
NOINDEX_ROBOTS = "noindex,follow"
SOCIAL_IMAGE = f"{BASE_URL}/assets/screenshot.png"
SOCIAL_IMAGE_ALT = "Fluctara app-first session surface with a cyan sinusoidal signal"
SOCIAL_IMAGE_WIDTH = 1200
SOCIAL_IMAGE_HEIGHT = 630
VERIFICATION_FILE = re.compile(r"google[0-9a-f]+\.html")
NOINDEX_PAGES = {
    "human-holonomic-atlas/review.html",
    "404.html",
    "privacy-policy.html",
    "terms.html",
}
# IndexNow ownership key. It is public by construction: the protocol proves
# control of the host by serving the key back from `<key>.txt` at the site root,
# so this is an ownership token rather than a credential and belongs in the
# governed projection, not the vault. Rotating it means changing this constant,
# rebuilding, redeploying, and only then submitting under the new key.
INDEXNOW_KEY = "37874d7051c4ac77c8834a18bc482fc5"
INDEXNOW_KEY_FILE = f"{INDEXNOW_KEY}.txt"
# Seznam Webmaster ownership token, served as a root file for the same reason the
# Google one is: it proves host control and is public by construction.
#
# Unlike the IndexNow key, this value is not pinned in code. The Seznam console
# reissues it on demand and invalidates the previous one the moment it does, so a
# pinned constant would turn every console-side rotation into a code change. What
# is invariant is the shape: exactly one token file exists, and its body is the
# token its own filename names. That is self-checking, so a rotation stays a
# `docs/site/**`-only change.
SEZNAM_TOKEN_FILE = re.compile(r"seznam-wmt-([A-Za-z0-9]{16,64})\.txt")
#: Crawlers that collect content for training or datasets, refused under the
#: owner's text and data mining reservation (EU DSM Directive Art. 4(3); owner
#: orders of 2026-10-19 and 2026-10-20, list from the community
#: ``ai-robots-txt/ai.robots.txt``). Search crawlers and the agents that fetch a
#: page for a person (AI search and assistant fetchers) stay under ``*``, so the
#: site remains findable. Matching is case-insensitive (RFC 9309), so a name is
#: listed once.
AI_TRAINING_CRAWLERS = (
    "GPTBot",
    "ClaudeBot",
    "anthropic-ai",
    "CCBot",
    "Google-Extended",
    "Applebot-Extended",
    "Bytespider",
    "meta-externalagent",
    "PerplexityBot",
    "Amazonbot",
    "cohere-ai",
    "cohere-training-data-crawler",
    "Diffbot",
    "AI2Bot",
    "Ai2Bot-Dolma",
    "omgili",
    "omgilibot",
    "Timpibot",
    "ImagesiftBot",
    "img2dataset",
    "laion-huggingface-processor",
    "LAIONDownloader",
    "PanguBot",
    "Kangaroo Bot",
    "Webzio-Extended",
    "MistralAI-Training",
    "FacebookBot",
    "YandexAdditional",
    "YandexAdditionalBot",
    "Google-CloudVertexBot",
)
#: Usage categories of the IETF AI Preferences vocabulary, written as pseudo user
#: agents. ``__usage_ai-training`` states the training refusal to every crawler
#: operator that reads it, whatever its crawler is called; Microsoft honours it from
#: 2027-02-01 and retires NoArchive/NoCache as training signals on 2027-03-01.
#: Grounding (citing a page in a generated answer) has no robots.txt form and stays
#: allowed, matching the search and fetch agents left under ``*``.
AI_USAGE_PREFERENCES = ("__usage_ai-training",)
ROBOTS = (
    "User-agent: *\nAllow: /\nDisallow: /data/\n\n"
    + "".join(
        f"User-agent: {name}\nDisallow: /\n\n"
        for name in AI_TRAINING_CRAWLERS + AI_USAGE_PREFERENCES
    )
    + f"Sitemap: {BASE_URL}/sitemap.xml\n"
)
#: Machine-readable reservation under the W3C TDM Reservation Protocol: the
#: well-known file covers the whole origin, and every page repeats it in its head.
TDMREP_PATH = ".well-known/tdmrep.json"
TDMREP = '[{"location": "/", "tdm-reservation": 1}]\n'
TDM_RESERVATION = "1"


class SEOError(ValueError):
    """Raised when the public SEO projection is inconsistent."""


class MetadataParser(HTMLParser):
    """Collect metadata needed for deterministic indexability checks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang = ""
        self.titles: list[str] = []
        self.meta_names: defaultdict[str, list[str]] = defaultdict(list)
        self.meta_properties: defaultdict[str, list[str]] = defaultdict(list)
        self.canonicals: list[str] = []
        self.hreflangs: list[tuple[str, str]] = []
        self.itemtypes: list[str] = []
        self.links: list[str] = []
        self.scripts: list[tuple[str, bool]] = []
        self.structured_data: list[str] = []
        self.h1_count = 0
        self.meta_refresh = False
        self._title_parts: list[str] | None = None
        self._structured_parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name.lower(): value or "" for name, value in attrs}
        if tag == "html":
            self.html_lang = values.get("lang", "")
        elif tag == "title":
            self._title_parts = []
        elif tag == "h1":
            self.h1_count += 1
        elif tag == "meta":
            name = values.get("name", "").lower()
            property_name = values.get("property", "").lower()
            if name:
                self.meta_names[name].append(values.get("content", ""))
            if property_name:
                self.meta_properties[property_name].append(values.get("content", ""))
            if values.get("http-equiv", "").lower() == "refresh":
                self.meta_refresh = True
        elif tag == "link":
            rel = set(values.get("rel", "").lower().split())
            if "canonical" in rel:
                self.canonicals.append(values.get("href", ""))
            if "alternate" in rel and values.get("hreflang"):
                self.hreflangs.append((values["hreflang"], values.get("href", "")))
        elif tag == "a":
            self.links.append(values.get("href", ""))
        elif tag == "script":
            if values.get("src"):
                self.scripts.append((values["src"], "defer" in values))
            elif values.get("type", "").lower() == "application/ld+json":
                self._structured_parts = []
        if values.get("itemtype"):
            self.itemtypes.append(values["itemtype"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._title_parts is not None:
            self.titles.append(" ".join(" ".join(self._title_parts).split()))
            self._title_parts = None
        elif tag == "script" and self._structured_parts is not None:
            self.structured_data.append("".join(self._structured_parts))
            self._structured_parts = None

    def handle_data(self, data: str) -> None:
        if self._title_parts is not None:
            self._title_parts.append(data)
        if self._structured_parts is not None:
            self._structured_parts.append(data)


@dataclass(frozen=True)
class PageRecord:
    """Validated metadata for one ordinary public HTML page."""

    relative: str
    canonical: str | None
    title: str
    description: str
    indexable: bool


#: The licence tag of the generated feed's header, assembled so that licence scanners read
#: this module's own header only and not a string it writes into the feed.
_SPDX_TAG = "SPDX-" + "License-Identifier"


def public_path(relative: str) -> str:
    """Map a deploy-tree HTML path to its public URL path."""

    if relative == "index.html":
        return "/"
    if relative.endswith("/index.html"):
        return f"/{relative.removesuffix('index.html')}"
    return f"/{relative}"


def one(values: list[str], field: str, relative: str) -> str:
    """Return one required metadata value or fail with path context."""

    if len(values) != 1 or not values[0].strip():
        raise SEOError(f"{relative}: {field} must appear exactly once")
    return values[0].strip()


def parse_page(path: Path) -> MetadataParser:
    """Parse one HTML document."""

    parser = MetadataParser()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


def validate_social(
    parser: MetadataParser,
    relative: str,
    canonical: str,
    *,
    image: str = SOCIAL_IMAGE,
    alt: str = SOCIAL_IMAGE_ALT,
) -> None:
    """Require complete and truthful Open Graph and Twitter metadata."""

    title = one(parser.titles, "title", relative)
    one(parser.meta_names["description"], "description", relative)
    open_graph_description = one(
        parser.meta_properties["og:description"], "og:description", relative
    )
    twitter_description = one(
        parser.meta_names["twitter:description"], "twitter:description", relative
    )
    if len(open_graph_description) > 200 or len(twitter_description) > 200:
        raise SEOError(f"{relative}: social description exceeds 200 characters")
    expected_properties = {
        "og:type": "website",
        "og:title": title,
        "og:url": canonical,
        "og:image": image,
        "og:image:width": str(SOCIAL_IMAGE_WIDTH),
        "og:image:height": str(SOCIAL_IMAGE_HEIGHT),
        "og:image:alt": alt,
        "og:locale": "en_GB",
        "og:site_name": "Fluctara",
    }
    for field, expected in expected_properties.items():
        if one(parser.meta_properties[field], field, relative) != expected:
            raise SEOError(f"{relative}: {field} must equal {expected!r}")
    expected_names = {
        "twitter:card": "summary_large_image",
        "twitter:title": title,
        "twitter:image": image,
        "twitter:image:alt": alt,
    }
    for field, expected in expected_names.items():
        if one(parser.meta_names[field], field, relative) != expected:
            raise SEOError(f"{relative}: {field} must equal {expected!r}")


def validate_structured_data(
    parser: MetadataParser, relative: str, canonical: str, title: str, description: str
) -> None:
    """Require the exact governed JSON-LD graph on one indexable route.

    The comparison is made on the parsed document rather than on the raw text,
    so formatting is free to differ between the hand-maintained pages and the
    three generators while the asserted facts stay identical to
    :func:`tools.public_structured_data.page_graph`. A page that invents a node,
    drops one, or describes a different URL, title, or description than the one
    a reader sees fails closed here.

    Parameters
    ----------
    parser:
        The parsed document under validation.
    relative:
        The page's deploy-tree path, used for error context.
    canonical:
        The page's exact self-referencing canonical URL.
    title:
        The page's ``<title>`` text.
    description:
        The page's meta description.

    Raises
    ------
    SEOError
        When the block is absent, duplicated, malformed, or differs from the
        governed graph.
    """
    if len(parser.structured_data) != 1:
        raise SEOError(
            f"{relative}: expected exactly one application/ld+json block, "
            f"found {len(parser.structured_data)}"
        )
    try:
        found = json.loads(parser.structured_data[0])
    except json.JSONDecodeError as error:
        raise SEOError(f"{relative}: structured data is not valid JSON ({error})") from error
    expected = page_graph(canonical, title, description, home=relative == "index.html")
    if found != expected:
        raise SEOError(f"{relative}: structured data differs from the governed graph")


def validate_page(site: Path, path: Path) -> PageRecord:
    """Validate one non-verification page and return its indexability record."""

    relative = path.relative_to(site).as_posix()
    parser = parse_page(path)
    if parser.html_lang != "en-GB":
        raise SEOError(f"{relative}: html lang must be en-GB")
    if parser.h1_count != 1:
        raise SEOError(f"{relative}: expected one h1, found {parser.h1_count}")
    if parser.meta_refresh:
        raise SEOError(f"{relative}: meta refresh and soft redirects are forbidden")
    if parser.meta_names["tdm-reservation"] != [TDM_RESERVATION]:
        raise SEOError(f"{relative}: expected one tdm-reservation meta with content 1")
    if any("?page=" in href.lower() for href in parser.links):
        raise SEOError(f"{relative}: ungoverned pagination URL detected")

    title = one(parser.titles, "title", relative)
    description = one(parser.meta_names["description"], "description", relative)
    if len(title) > 70:
        raise SEOError(f"{relative}: title exceeds 70 characters")
    if len(description) > 180:
        raise SEOError(f"{relative}: description exceeds 180 characters")

    expected_indexable = relative not in NOINDEX_PAGES
    robots = one(parser.meta_names["robots"], "robots", relative)
    expected_robots = INDEX_ROBOTS if expected_indexable else NOINDEX_ROBOTS
    if robots != expected_robots:
        raise SEOError(f"{relative}: robots must equal {expected_robots!r}")

    if relative == "404.html":
        if parser.canonicals or parser.hreflangs or parser.itemtypes or parser.structured_data:
            raise SEOError("404.html: canonical, hreflang, and structured data are forbidden")
        return PageRecord(relative, None, title, description, False)

    canonical = f"{BASE_URL}{public_path(relative)}"
    if expected_indexable:
        if parser.canonicals != [canonical]:
            raise SEOError(f"{relative}: canonical must be exactly {canonical}")
        expected_hreflang = {("en-GB", canonical), ("x-default", canonical)}
        if len(parser.hreflangs) != 2 or set(parser.hreflangs) != expected_hreflang:
            raise SEOError(f"{relative}: hreflang must self-reference en-GB and x-default")
        script_contract = [(Path(source).name, deferred) for source, deferred in parser.scripts]
        # The contract worth keeping is the pre-paint one: boot.js runs first and
        # synchronously so the no-JS class is swapped before the first paint, and
        # nothing after it may block rendering. A page may carry further local
        # modules — the preview player is one — provided every one of them is
        # deferred.
        if script_contract[:2] != [("boot.js", False), ("main.js", True)]:
            raise SEOError(f"{relative}: scripts must be synchronous boot.js then deferred main.js")
        blocking = [name for name, deferred in script_contract[2:] if not deferred]
        if blocking:
            raise SEOError(f"{relative}: additional scripts must be deferred: {blocking}")
        validate_structured_data(parser, relative, canonical, title, description)
    elif parser.canonicals or parser.hreflangs or parser.itemtypes or parser.structured_data:
        raise SEOError(
            f"{relative}: draft noindex page cannot carry canonical, hreflang, or schema"
        )
    if (site / "assets/cards/en").is_dir():
        route = public_path(relative).strip("/").replace("/", "--").replace(".", "-") or "home"
        card = f"assets/cards/en/{route}.png"
        validate_social_image(site, card)
        alt = one(parser.meta_properties["og:image:alt"], "og:image:alt", relative)
        summary = one(parser.meta_properties["og:description"], "og:description", relative)
        if not alt.endswith(". " + summary):
            raise SEOError(f"{relative}: share image description must identify this page")
        validate_social(parser, relative, canonical, image=f"{BASE_URL}/{card}", alt=alt)
    else:
        validate_social(parser, relative, canonical)
    return PageRecord(
        relative,
        canonical if expected_indexable else None,
        title,
        description,
        expected_indexable,
    )


def validate_social_image(site: Path, relative: str = "assets/screenshot.png") -> None:
    """Require the declared PNG dimensions to match the deployed image."""

    path = site / relative
    header = path.read_bytes()[:24]
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise SEOError(f"{relative}: expected a PNG with an IHDR header")
    width, height = struct.unpack(">II", header[16:24])
    if (width, height) != (SOCIAL_IMAGE_WIDTH, SOCIAL_IMAGE_HEIGHT):
        raise SEOError(f"{relative}: declared social dimensions do not match {width}x{height}")


def inventory(site: Path) -> list[PageRecord]:
    """Validate all HTML metadata and return ordinary page records."""

    validate_social_image(site)
    records: list[PageRecord] = []
    for path in sorted(site.rglob("*.html")):
        relative = path.relative_to(site).as_posix()
        if VERIFICATION_FILE.fullmatch(relative):
            expected = f"google-site-verification: {relative}\n"
            if path.read_text(encoding="utf-8") != expected:
                raise SEOError(f"{relative}: malformed verification file")
            continue
        records.append(validate_page(site, path))

    indexable = [record for record in records if record.indexable]
    for field in ("canonical", "title", "description"):
        values = [getattr(record, field) for record in indexable]
        duplicates = sorted(value for value, count in Counter(values).items() if count > 1)
        if duplicates:
            raise SEOError(f"duplicate indexable {field}: {duplicates}")
    return records


def render_sitemap(records: list[PageRecord]) -> str:
    """Render only exact canonical URLs for indexable public pages."""

    urls = sorted(
        (record.canonical for record in records if record.indexable and record.canonical),
        key=lambda url: (url != f"{BASE_URL}/", url),
    )
    entries = "\n".join(f"  <url><loc>{url}</loc></url>" for url in urls)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    )


def _rfc3339(value: str) -> str:
    """Normalise an ISO 8601 timestamp string to UTC RFC 3339 without subseconds."""

    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def render_atom_feed(site: Path, *, today: date | None = None) -> str:
    """Render a deterministic Atom 1.0 feed from approved public site manifests.

    Only published evidence claims and approved reliability records are emitted,
    using their own manifest timestamps so the feed is byte-reproducible and
    never invents publication dates.
    """

    entries: list[tuple[str, str, str, str, str, str]] = []
    fallback_updated = ""

    evidence_path = site / "data/public_evidence.json"
    if evidence_path.is_file():
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        if isinstance(evidence.get("generated_at"), str):
            fallback_updated = _rfc3339(evidence["generated_at"])
        for claim in evidence.get("claims", ()):
            if claim.get("publication_status") != "published":
                continue
            url = f"{BASE_URL}/evidence/{claim['slug']}/"
            entries.append(
                (
                    _rfc3339(str(claim["reviewed_at"])),
                    url,
                    url,
                    str(claim["title"]),
                    str(claim["summary"]),
                    "evidence",
                )
            )

    reliability_path = site / "data/public_reliability.json"
    if reliability_path.is_file():
        reliability = json.loads(reliability_path.read_text(encoding="utf-8"))
        if not fallback_updated and isinstance(reliability.get("generated_at"), str):
            fallback_updated = _rfc3339(reliability["generated_at"])
        if reliability.get("publication_state") == "approved":
            for record in reliability.get("records", ()):
                entry_id = f"{BASE_URL}/reliability/#record-{record['slug']}"
                entries.append(
                    (
                        _rfc3339(str(record["reviewed_at"])),
                        entry_id,
                        f"{BASE_URL}/reliability/",
                        str(record["title"]),
                        str(record["summary"]),
                        "reliability",
                    )
                )

    entries.sort(key=lambda item: item[1])
    entries.sort(key=lambda item: item[0], reverse=True)
    feed_updated = entries[0][0] if entries else fallback_updated
    if not feed_updated:
        raise SEOError("cannot derive deterministic Atom feed timestamp from site manifests")

    rendered_entries = "\n".join(
        "  <entry>\n"
        f"    <title>{xml_escape(title)}</title>\n"
        f"    <id>{xml_escape(entry_id)}</id>\n"
        f'    <link href={xml_quoteattr(href)} rel="alternate" type="text/html"/>\n'
        f"    <updated>{updated}</updated>\n"
        f"    <category term={xml_quoteattr(category)}/>\n"
        f"    <summary>{xml_escape(summary)}</summary>\n"
        "  </entry>"
        for updated, entry_id, href, title, summary, category in entries
    )
    entries_block = f"\n{rendered_entries}\n" if rendered_entries else "\n"
    return dated_output(
        site / "feed.xml",
        today,
        lambda year: _feed(year, feed_updated, entries_block),
    )


def _feed(year: int, feed_updated: str, entries_block: str) -> str:
    """Wrap the approved entries without changing their publication dates."""
    return (
        "<!--\n"
        f"{_SPDX_TAG}: AGPL-3.0-or-later\n"
        "Commercial license available\n"
        f"© Concepts 1996–{year} Miroslav Šotek. All rights reserved.\n"
        f"© Code 2020–{year} Miroslav Šotek. All rights reserved.\n"
        "ORCID: 0009-0009-3560-0851\n"
        "Contact: www.anulum.li | protoscience@anulum.li\n"
        "Fluctara — Public Atom 1.0 updates feed\n"
        "-->\n"
        '<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en-GB">\n'
        "  <title>Fluctara — Published Evidence and Reliability Updates</title>\n"
        "  <subtitle>Reviewed public evidence records and reliability notices from Fluctara. "
        "Zero tracking.</subtitle>\n"
        f"  <id>{BASE_URL}/feed.xml</id>\n"
        f'  <link href="{BASE_URL}/feed.xml" rel="self" type="application/atom+xml"/>\n'
        f'  <link href="{BASE_URL}/" rel="alternate" type="text/html"/>\n'
        "  <author>\n"
        f"    <name>{SUPPLIER}</name>\n"
        "    <uri>https://www.anulum.li/</uri>\n"
        "  </author>\n"
        f"  <updated>{feed_updated}</updated>\n"
        f"  <rights>Published by {SUPPLIER} (fluctara.com); text and data mining "
        "reserved.</rights>"
        f"{entries_block}"
        "</feed>\n"
    )


def validate_seznam_token(site: Path) -> str:
    """Require exactly one self-consistent Seznam ownership token file.

    Parameters
    ----------
    site:
        The deploy tree to inspect.

    Returns
    -------
    str
        The token the file names and serves.

    Raises
    ------
    SEOError
        When no token file is present, when more than one is (a rotation that
        left the superseded file behind — Seznam invalidates the old token the
        moment it issues a new one, so a stale file is a live wrong answer), or
        when the body does not match the token in the filename. Seznam compares
        the body byte-for-byte, so a trailing newline is a failure too.
    """
    candidates = sorted(
        (path, match.group(1))
        for path in site.glob("seznam-wmt-*.txt")
        if (match := SEZNAM_TOKEN_FILE.fullmatch(path.name)) is not None
    )
    stray = sorted(
        path.name
        for path in site.glob("seznam-wmt-*.txt")
        if not SEZNAM_TOKEN_FILE.fullmatch(path.name)
    )
    if stray:
        raise SEOError(f"malformed Seznam token files: {stray}")
    if len(candidates) != 1:
        raise SEOError(f"expected exactly one Seznam ownership token file, found {len(candidates)}")
    path, token = candidates[0]
    if path.read_text(encoding="utf-8") != token:
        raise SEOError(f"{path.name} must serve exactly the token its name declares")
    return token


def build(site: Path, *, today: date | None = None) -> list[PageRecord]:
    """Write deterministic robots, sitemap, Atom feed, IndexNow, and TDM reservation artifacts."""

    records = inventory(site)
    (site / "robots.txt").write_text(ROBOTS, encoding="utf-8")
    (site / "sitemap.xml").write_text(render_sitemap(records), encoding="utf-8")
    (site / "feed.xml").write_text(render_atom_feed(site, today=today), encoding="utf-8")
    (site / INDEXNOW_KEY_FILE).write_text(f"{INDEXNOW_KEY}\n", encoding="utf-8")
    (site / TDMREP_PATH).parent.mkdir(exist_ok=True)
    (site / TDMREP_PATH).write_text(TDMREP, encoding="utf-8")
    validate_seznam_token(site)
    return records


def validate(site: Path, *, today: date | None = None) -> list[PageRecord]:
    """Validate metadata and exact generated SEO artifacts."""

    records = inventory(site)
    if (site / "robots.txt").read_text(encoding="utf-8") != ROBOTS:
        raise SEOError("robots.txt differs from the governed projection")
    expected_sitemap = render_sitemap(records)
    if (site / "sitemap.xml").read_text(encoding="utf-8") != expected_sitemap:
        raise SEOError("sitemap.xml differs from indexable canonical routes")
    feed_path = site / "feed.xml"
    expected_feed = render_atom_feed(site, today=today)
    if not feed_path.is_file() or feed_path.read_text(encoding="utf-8") != expected_feed:
        raise SEOError("feed.xml differs from the governed Atom feed")
    key_file = site / INDEXNOW_KEY_FILE
    if not key_file.is_file() or key_file.read_text(encoding="utf-8") != f"{INDEXNOW_KEY}\n":
        raise SEOError(f"{INDEXNOW_KEY_FILE} must serve the exact IndexNow ownership key")
    stray = sorted(
        path.name
        for path in site.glob("*.txt")
        if re.fullmatch(r"[0-9a-f]{8,128}\.txt", path.name) and path.name != INDEXNOW_KEY_FILE
    )
    if stray:
        raise SEOError(f"superseded IndexNow key files must be removed: {stray}")
    tdmrep = site / TDMREP_PATH
    if not tdmrep.is_file() or tdmrep.read_text(encoding="utf-8") != TDMREP:
        raise SEOError(f"{TDMREP_PATH} must serve the exact TDM reservation")
    validate_seznam_token(site)
    return records


def replace_once(path: Path, old: str, new: str) -> None:
    """Replace one exact fixture fragment."""

    content = path.read_text(encoding="utf-8")
    if content.count(old) != 1:
        raise SEOError(f"self-test fixture drift in {path.name}: {old!r}")
    path.write_text(content.replace(old, new), encoding="utf-8")


def strip_structured_data(path: Path) -> None:
    """Remove the one structured-data block from a self-test fixture page."""

    content = path.read_text(encoding="utf-8")
    stripped = re.sub(
        r'[ \t]*<script type="application/ld\+json">.*?</script>\n',
        "",
        content,
        flags=re.DOTALL,
    )
    if stripped == content:
        raise SEOError(f"self-test fixture drift in {path.name}: no structured-data block")
    path.write_text(stripped, encoding="utf-8")


def write_fixture(path: Path, content: str) -> None:
    """Write one complete negative-control fixture."""

    path.write_text(content, encoding="utf-8")


def self_test(site: Path) -> int:
    """Exercise the committed site and real refusal controls on private copies.

    Parameters
    ----------
    site : Path
        Complete public deploy tree to validate and copy for each control.

    Returns
    -------
    int
        Number of deliberately damaged site copies the validator refused.

    Raises
    ------
    SEOError
        If the original site is invalid, a fixture has drifted, or a damaged
        copy is accepted instead of being refused.
    OSError
        If a site fixture cannot be copied, read or written.
    """

    validate(site)
    controls: list[tuple[str, Callable[[Path], None]]] = [
        (
            "robots drift",
            lambda root: write_fixture(root / "robots.txt", "User-agent: *\n"),
        ),
        (
            "sitemap omission",
            lambda root: write_fixture(
                root / "sitemap.xml",
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>\n',
            ),
        ),
        (
            "atom feed drift",
            lambda root: write_fixture(
                root / "feed.xml",
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<feed xmlns="http://www.w3.org/2005/Atom"></feed>\n',
            ),
        ),
        (
            "duplicate title",
            lambda root: replace_once(
                root / "evidence/index.html",
                "<title>Evidence Lens — Claim States, Results, and Limitations — Fluctara</title>",
                "<title>Programmes — Structured Audio Sessions to Download — Fluctara</title>",
            ),
        ),
        (
            "social dimension mismatch",
            lambda root: replace_once(
                root / "index.html",
                '<meta property="og:image:width" content="1200">',
                '<meta property="og:image:width" content="1521">',
            ),
        ),
        (
            "draft structured data",
            lambda root: replace_once(
                root / "privacy-policy.html",
                '<article class="legal">',
                '<article class="legal" itemscope itemtype="https://schema.org/WebPage">',
            ),
        ),
        (
            "soft redirect",
            lambda root: replace_once(
                root / "404.html",
                '<meta name="robots" content="noindex,follow">',
                '<meta name="robots" content="noindex,follow">\n'
                '  <meta http-equiv="refresh" content="0; url=/">',
            ),
        ),
        (
            "canonical conflict",
            lambda root: replace_once(
                root / "programmes/index.html",
                '<link rel="canonical" href="https://fluctara.com/programmes/">',
                '<link rel="canonical" href="https://fluctara.com/collections/">',
            ),
        ),
        (
            "ai training crawler admitted",
            lambda root: replace_once(
                root / "robots.txt", "User-agent: GPTBot\nDisallow: /\n\n", ""
            ),
        ),
        (
            "tdm reservation file drift",
            lambda root: write_fixture(root / TDMREP_PATH, '[{"location": "/"}]\n'),
        ),
        (
            "page without tdm reservation",
            lambda root: replace_once(
                root / "programmes/index.html",
                '<meta name="tdm-reservation" content="1">',
                "",
            ),
        ),
        (
            "indexnow key drift",
            lambda root: write_fixture(root / INDEXNOW_KEY_FILE, "0000\n"),
        ),
        (
            "superseded indexnow key retained",
            lambda root: write_fixture(root / "deadbeefdeadbeef.txt", "deadbeefdeadbeef\n"),
        ),
        (
            "seznam ownership token missing",
            lambda root: next(root.glob("seznam-wmt-*.txt")).unlink(),
        ),
        (
            "multiple valid seznam ownership token files",
            lambda root: write_fixture(
                root / "seznam-wmt-SeznamControl0001.txt", "SeznamControl0001"
            ),
        ),
        (
            "seznam token drift",
            lambda root: write_fixture(next(root.glob("seznam-wmt-*.txt")), "wrong-token"),
        ),
        (
            "superseded seznam token retained",
            lambda root: write_fixture(root / "seznam-wmt-old.txt", "old"),
        ),
        (
            "structured data removed",
            lambda root: strip_structured_data(root / "evidence/index.html"),
        ),
        (
            "structured data describes another route",
            lambda root: replace_once(
                root / "collections/index.html",
                '"url": "https://fluctara.com/collections/"',
                '"url": "https://fluctara.com/programmes/"',
            ),
        ),
        (
            "structured data node injected",
            lambda root: replace_once(
                root / "index.html",
                '      "@type": "WebPage",',
                '      "@type": "WebPage",\n'
                '      "aggregateRating": {"@type": "AggregateRating", "ratingValue": "5"},',
            ),
        ),
        (
            "draft page carries structured data",
            lambda root: replace_once(
                root / "terms.html",
                "</head>",
                '  <script type="application/ld+json">{"@context":"https://schema.org",'
                '"@type":"WebPage"}</script>\n</head>',
            ),
        ),
    ]
    with tempfile.TemporaryDirectory(prefix="fluctara-public-seo-") as temporary:
        temporary_root = Path(temporary)
        for index, (label, mutate) in enumerate(controls):
            fixture = temporary_root / str(index)
            shutil.copytree(site, fixture)
            mutate(fixture)
            try:
                validate(fixture)
            except SEOError:
                continue
            raise SEOError(f"negative control did not fail closed: {label}")
    print(f"public-seo-self-test: PASS ({len(controls)} negative controls)")
    return len(controls)


def main() -> int:
    """Run the public SEO build, validation, or self-test command."""

    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "validate", "self-test"):
        sub = subparsers.add_parser(command)
        sub.add_argument("--site", type=Path, required=True)
    args = parser.parse_args()
    site = args.site.resolve()
    try:
        if args.command == "build":
            records = build(site)
        elif args.command == "validate":
            records = validate(site)
        else:
            self_test(site)
            return 0
        indexable = sum(record.indexable for record in records)
        print(f"public-seo-{args.command}: PASS ({indexable} indexable routes)")
        return 0
    except (OSError, SEOError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
