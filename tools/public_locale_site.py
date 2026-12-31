# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reviewed language editions of the public website
"""Assemble static language editions after the source website has been validated."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Collection, Iterator
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from bs4.dammit import EntitySubstitution
from bs4.element import NavigableString, Tag
from bs4.formatter import HTMLFormatter
from PIL import Image

from tools.public_atlas_addresses import ATLAS_VALUES, atlas_edits
from tools.public_seo_site import INDEX_ROBOTS, NOINDEX_PAGES, NOINDEX_ROBOTS, VERIFICATION_FILE
from tools.public_share_cards import attach_card, card_path
from tools.public_site_gate import SiteParser, validate_csp_declarations

ORIGIN = "https://fluctara.com"
LANGUAGES = {
    "de": "Deutsch",
    "sk": "Slovenčina",
    "fr": "Français",
    "it": "Italiano",
    "cs": "Čeština",
    "pl": "Polski",
    "ru": "Русский",
    "zh-Hans": "简体中文",
    "ja": "日本語",
}
SKIP_TAGS = {"script", "style", "code", "pre", "kbd", "svg", "math"}
TEXT_ATTRS = (
    "alt",
    "aria-label",
    "aria-valuetext",
    "title",
    "placeholder",
    "data-preview-title",
    "data-preview-meta",
)
METADATA = {
    "description",
    "og:title",
    "og:description",
    "og:image:alt",
    "twitter:title",
    "twitter:description",
    "twitter:image:alt",
}
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
#: The English-only publication notice the source pages carry. An edition replaces it, in a
#: paragraph, with SOURCE_LANGUAGE_NOTE before translation and drops it from a footer span.
PENDING_NOTICE = re.compile(
    r"German publication pending reviewed translation|A German publication is pending"
)
SOURCE_LANGUAGE_NOTE = (
    "The source language is British English. The language links on each page open the same "
    "page in another language."
)


class PageFormatter(HTMLFormatter):
    """Keep the source attribute order and serialise void elements as HTML."""

    def attributes(self, tag: Tag) -> list[tuple[str, Any]]:
        """Return attributes in source order for the CSP-sensitive HTML prelude."""
        return list(tag.attrs.items())


PAGE_FORMAT = PageFormatter(
    entity_substitution=EntitySubstitution.substitute_xml, void_element_close_prefix=""
)


def read_json(path: Path) -> dict[str, Any]:
    """Load a publication input and require a JSON object at its root."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


def routes(site: Path) -> dict[str, Path]:
    """Derive the route inventory independently of the sitemap being checked."""
    result = {}
    for file in sorted(site.rglob("*.html")):
        path = file.relative_to(site)
        if VERIFICATION_FILE.fullmatch(path.as_posix()):
            continue
        route = "/" + path.as_posix()
        if path.name == "index.html":
            route = route.removesuffix("index.html")
        result[route] = path
    return result


def protected(offers: Path) -> re.Pattern[str]:
    """Match programme names, identifiers and addresses that retain their source spelling."""
    names = [row["name"] for row in read_json(offers)["offers"]]
    names += [
        "Miroslav Šotek",
        "Anulum Institute",
        "Fluctara",
        "FLUCTARA",
        "WebAudio",
        "WebAudioWorklet",
        "Evidence Lens",
        "ORCID",
        "Polar",
        "Chladni",
        "Lissajous",
    ]
    return re.compile(
        r"(https?://[^\s<>]+|[\w.+-]+@[\w.-]+\.[A-Za-z]+|"
        + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        + ")"
    )


# Short interface labels that need a different word order around a name.
# They are translated as a unit and the name is checked before rendering.
WHOLE_LABELS = {
    "Open Fluctara App",
    "Founder ORCID ↗",
    "Recommend Fluctara",
    "Ways to use Fluctara",
    "Pricing — Ready-Made Fluctara Programmes",
    "Building on Fluctara",
    "Return to the Fluctara landing page",
    "Who publishes Fluctara",
    "Fluctara home",
    "Fluctara Updates",
}


def pieces(text: str, terms: re.Pattern[str]) -> list[str]:
    """Split source text into alternating editable and protected segments."""
    return [text] if text.strip() in WHOLE_LABELS else terms.split(text)


def slots(soup: BeautifulSoup) -> Iterator[tuple[Tag | NavigableString, str | None, str]]:
    """Yield text and user-facing attributes while leaving code and technical identifiers intact."""
    for node in soup.find_all(string=True):
        if type(node) is NavigableString and not node.find_parent(list(SKIP_TAGS)):
            yield node, None, str(node)
    for tag in soup.find_all(True):
        for attr in TEXT_ATTRS:
            if tag.has_attr(attr):
                yield tag, attr, str(tag[attr])
        if tag.name == "meta" and tag.get("name", tag.get("property")) in METADATA:
            yield tag, "content", str(tag["content"])


def translatable(text: str) -> bool:
    """Identify English text segments and exclude hexadecimal identifiers."""
    return bool(re.search(r"[a-zA-Z]{2}", text)) and not bool(
        re.fullmatch(r"[A-Fa-f0-9]{16,}", text)
    )


def strings(site: Path, pages: dict[str, Path], terms: re.Pattern[str]) -> set[str]:
    """Collect the distinct source segments that an edition must translate.

    This follows the assembly: the publication notice an edition replaces is left out, and the
    note it is replaced with is included.
    """
    result: set[str] = set()
    for text in [SOURCE_LANGUAGE_NOTE] + [
        text
        for path in pages.values()
        for _, _, text in slots(
            BeautifulSoup((site / path).read_bytes().decode("utf-8"), "html.parser")
        )
        if not PENDING_NOTICE.search(text)
    ]:
        result.update(
            p.strip()
            for i, p in enumerate(pieces(text, terms))
            if not i % 2 and translatable(p.strip())
        )
    return result


def source_receipt(site: Path, pages: dict[str, Path], terms_path: Path, runtime_path: Path) -> str:
    """Bind review to the exact HTML, runtime labels, edition names and active scripts."""
    digest = hashlib.sha256()
    for key, file in sorted(
        [(r, site / p) for r, p in pages.items()]
        + [(p.name, p) for p in (site / "js").glob("*.js")]
        + [
            ("offers", terms_path),
            ("runtime", runtime_path),
            ("phase-plans", terms_path.with_name("offer_phase_plans.json")),
            ("assembler", Path(__file__)),
            ("atlas-titles", Path(__file__).with_name("public_atlas_addresses.py")),
            ("share-cards", Path(__file__).with_name("public_share_cards.py")),
        ]
    ):
        digest.update(key.encode() + b"\0" + hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def numbers(text: str) -> list[str]:
    """Compare numeric data across decimal comma and thousands separator conventions."""
    # A thousands group never starts with 0: "0,047" is a decimal comma, not 47.
    text = re.sub(
        r"(?<![\d.,])[1-9]\d{0,2}(?:[,\u202f\u00a0 ]\d{3})+(?!\d)",
        lambda match: re.sub(r"\D", "", match[0]),
        text,
    )
    return [n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)*", text)]


def source_order_dates(source: str, target: str) -> str:
    """Compare an East Asian year-first date with its exact British English source."""
    months = "January February March April May June July August September October November December"
    for month, name in enumerate(months.split(), start=1):
        pattern = rf"\b(?:(\d{{1,2}})\s+)?(?:{name}|{name[:3]})\s+(\d{{4}})\b"
        for match in re.finditer(pattern, source):
            day, year = match.groups()
            local = f"{year}年{month}月" + (f"{int(day)}日" if day else "")
            target = target.replace(local, match[0], 1)
    return target


def translated(text: str, translations: dict[str, str], terms: re.Pattern[str]) -> str:
    """Translate editable segments and check their numbers, placeholders and identifiers.

    Identifiers that must survive verbatim: digests, ``{placeholders}``, currency and
    format codes, and DOIs (a translated or re-spaced DOI no longer resolves).
    """
    result = []
    for index, piece in enumerate(pieces(text, terms)):
        key = piece.strip()
        if index % 2 or not translatable(key):
            result.append(piece)
        else:
            target = translations.get(key, "")
            if not target.strip():
                raise ValueError(f"Missing translation: {key[:100]}")
            if key in WHOLE_LABELS and terms.findall(target) != terms.findall(key):
                raise ValueError(f"Changed protected name: {key}")
            expected_numbers = numbers(key)
            if (
                expected_numbers
                and expected_numbers != numbers(target)
                and expected_numbers != numbers(source_order_dates(key, target))
            ):
                raise ValueError(f"Changed numerical value: {key[:100]}")
            for token in re.findall(
                r"(?:sha256:)?[a-fA-F0-9]{32,}|\{[a-z]+\}|\b(?:EUR|CHF|WAV|FLAC|MP3|MP4|SHA-256)\b"
                r"|\b10\.\d{4,9}/[^\s;,]*[^\s;,.):]",
                key,
            ):
                if token not in target:
                    raise ValueError(f"Lost identifier: {token}")
            if "▁" in target or "@@ " in target:
                raise ValueError(f"Tokenizer residue in translation: {key[:100]}")
            # Removing an English possessive can leave two words joined at the brand.
            if index and piece.startswith("'s ") and re.match(r"[A-Za-zÀ-žА-Яа-яЁё]", target):
                result.append(" ")
            result.append(piece.replace(key, target, 1))
    return "".join(result)


def localized_url(url: str, route: str, lang: str, pages: Collection[str]) -> str:
    """Map public routes and translated scripts to an edition, preserving query and fragment."""
    if not url or url.startswith(("#", "mailto:", "tel:", "data:")):
        return url
    parts = urlsplit(urljoin(ORIGIN + route, url))
    if parts.netloc != urlsplit(ORIGIN).netloc or parts.scheme != "https":
        return url
    path = parts.path
    if path.endswith("/index.html") and path[:-10] in pages:
        path = path[:-10]
    if path in pages:
        path = f"/{lang}{path}" if lang else path
    return urlunsplit(("", "", path, parts.query, parts.fragment))


def navigation(doc: BeautifulSoup, route: str, languages: list[str], current: str) -> None:
    """Link equivalent editions in the page head and the visible language selector."""
    for old in doc.select("link[hreflang]"):
        old.decompose()
    head = doc.head
    if head is None:
        raise ValueError("Missing document head")
    nav = doc.new_tag(
        "nav", attrs={"aria-label": "Languages", "class": "language-editions", "lang": "en"}
    )
    for code, name in [("en-GB", "English"), *((code, LANGUAGES[code]) for code in languages)]:
        href = route if code == "en-GB" else "/" + code + route
        head.append(
            doc.new_tag("link", attrs={"rel": "alternate", "hreflang": code, "href": ORIGIN + href})
        )
        a = doc.new_tag("a", attrs={"href": href, "hreflang": code, "lang": code})
        a.string = name
        if code == current:
            a["aria-current"] = "page"
        nav.append(a)
        nav.append(" ")
    head.append(
        doc.new_tag(
            "link", attrs={"rel": "alternate", "hreflang": "x-default", "href": ORIGIN + route}
        )
    )
    if not doc.select_one('link[rel="canonical"]'):
        for alternative in head.select("link[hreflang]"):
            alternative.decompose()
    if languages:
        notice = doc.new_tag("span", attrs={"translate": "no"})
        notice.string = (
            "English is the default. If translations differ, the English text takes precedence. "
            "Safety information, consent forms and contraindications stay in English "
            "until their translations have been reviewed."
        )
        nav.append(notice)
        host = doc.select_one("footer") or doc.body
        if host is not None:
            host.insert(0, nav)
        if not doc.select_one('link[href="/css/editions.css"]'):
            head.append(
                doc.new_tag("link", attrs={"rel": "stylesheet", "href": "/css/editions.css"})
            )


def replace_graph(obj: Any, route: str, lang: str, title: str, description: str) -> None:
    """Update page-specific JSON-LD while preserving shared site and organisation identities."""
    if isinstance(obj, list):
        for value in obj:
            replace_graph(value, route, lang, title, description)
    if isinstance(obj, dict):
        if obj.get("@type") in {"WebSite", "Organization"}:
            return
        for key, value in obj.items():
            if isinstance(value, str):
                if key == "inLanguage":
                    obj[key] = lang
                elif (
                    key == "url" and obj.get("@type") == "WebPage" and value == ORIGIN + route
                ) or value == ORIGIN + route + "#webpage":
                    obj[key] = value.replace(ORIGIN + route, ORIGIN + "/" + lang + route, 1)
            else:
                replace_graph(value, route, lang, title, description)
        if obj.get("@type") == "WebPage":
            obj["name"] = title
            obj["description"] = description


def translate_page(
    doc: BeautifulSoup,
    route: str,
    lang: str,
    pages: Collection[str],
    translations: dict[str, str],
    terms: re.Pattern[str],
) -> None:
    """Apply a reviewed dictionary and rewrite the language-specific links and metadata."""
    for node, attr, text in list(slots(doc)):
        value = translated(text, translations, terms)
        if attr is None:
            node.replace_with(value)
        elif isinstance(node, Tag):
            node[attr] = value
    if doc.html is None:
        raise ValueError("Missing HTML element")
    doc.html["lang"] = lang
    for section in doc.select('section[lang="en"]:not([translate="no"])'):
        section["lang"] = lang
    for node in doc.select("[href], [src]"):
        for attr in ("href", "src"):
            if node.has_attr(attr):
                node[attr] = localized_url(str(node[attr]), route, lang, pages)
    canonical = ORIGIN + "/" + lang + route
    for tag in doc.select('link[rel="canonical"]'):
        tag["href"] = canonical
    for tag in doc.select('meta[property="og:url"]'):
        tag["content"] = canonical
    for tag in doc.select('meta[property="og:locale"]'):
        tag["content"] = {
            "de": "de_CH",
            "sk": "sk_SK",
            "fr": "fr_CH",
            "it": "it_CH",
            "cs": "cs_CZ",
            "pl": "pl_PL",
            "ru": "ru_RU",
            "zh-Hans": "zh_CN",
            "ja": "ja_JP",
        }[lang]
    for tag in doc.select("[data-share-url]"):
        tag["data-share-url"] = canonical
        for field in tag.select("input[readonly]"):
            field["value"] = canonical
        for link in tag.select('a[href^="mailto:?"]'):
            from urllib.parse import quote

            link["href"] = "mailto:?subject=Fluctara&body=" + quote(canonical, safe="")
    for tag in doc.select('input[name="locale"]'):
        # The checkout contract accepts a language or a language-region pair.
        tag["value"] = "zh" if lang == "zh-Hans" else lang
    for tag in doc.select('script[type="application/ld+json"]'):
        obj = json.loads(tag.get_text())
        meta = doc.select_one('meta[name="description"]')
        replace_graph(
            obj,
            route,
            lang,
            doc.title.get_text() if doc.title else "",
            str(meta["content"]) if meta else "",
        )
        tag.string = json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")
    for link in doc.select(
        'a[href^="https://app.fluctara.com"], a[href^="https://api.fluctara.com"]'
    ):
        if "media/preview/" not in str(link["href"]):
            link.append(" (English)")
            link["hreflang"] = "en"
    for form in doc.select("form.purchase-form"):
        for button in form.select('button[type="submit"]'):
            note = doc.new_tag("span", attrs={"lang": "en"})
            note.string = " (English)"
            button.append(note)


def disable_review_actions(doc: BeautifulSoup) -> None:
    """Mark a preview private and prevent form submission from the generated page."""
    robots = doc.select_one('meta[name="robots"]')
    if not robots and doc.head:
        robots = doc.new_tag("meta", attrs={"name": "robots"})
        doc.head.append(robots)
    if robots:
        robots["content"] = "noindex,nofollow,noarchive"
    if doc.body:
        notice = doc.new_tag("p", attrs={"lang": "en"})
        notice.string = "Private review copy. Checkout is disabled."
        host = doc.select_one("footer") or doc.body
        host.append(notice)
    for form in doc.find_all("form"):
        for control in form.select("button, input, select, textarea"):
            control["disabled"] = ""
        form.attrs.pop("action", None)
    for policy in doc.select('meta[http-equiv="Content-Security-Policy"]'):
        directives = [
            part.strip()
            for part in str(policy["content"]).split(";")
            if part.strip() and not part.strip().startswith("form-action ")
        ]
        policy["content"] = "; ".join([*directives, "form-action 'none'"])


# Catalogues supply text and placeholder order. Only these script expressions
# may supply the matching values.
RUNTIME_VALUES = {
    "main.js": {
        "visible": "visible",
        "total": "evidenceCards.length",
        "value": "coherence.toFixed(2)",
        "level": "label.toLowerCase()",
    },
    **ATLAS_VALUES,
}


def runtime_label(filename: str, source: str, target: str) -> str:
    """Quote a translated label and bind its values in the owning script."""
    bindings = RUNTIME_VALUES.get(filename, {})
    names = re.findall(r"\{([a-z]+)\}", source)
    fields = re.findall(r"\{([^{}]*)\}", target)
    if sorted(names) != sorted(fields) or not set(names).issubset(bindings):
        raise ValueError(f"Invalid counter placeholders in {filename}: {source}")
    code = json.dumps(target, ensure_ascii=False)
    for name in names:
        code += f'.replace("{{{name}}}", {bindings[name]})'
    return code


def rewrite_runtime(filename: str, script: str, replacements: dict[str, str]) -> str:
    """Substitute reviewed expressions once, without changing inserted text."""
    # Some labels are suffixes of longer expressions. Match the longest first
    # and never reprocess text inserted by a translation.
    pattern = re.compile("|".join(map(re.escape, sorted(replacements, key=len, reverse=True))))
    missing = replacements.keys() - set(pattern.findall(script))
    if missing:
        raise ValueError(f"Runtime source changed: {filename}: {min(missing)}")
    return pattern.sub(lambda match: replacements[match.group()], script)


def compile_runtime(
    site: Path,
    out: Path,
    runtime: dict[str, dict[str, str]],
    translate: Callable[[str], str],
) -> None:
    """Write each script once with local labels, shared imports and links to its edition."""
    (out / "js").mkdir(parents=True, exist_ok=True)
    lang = out.name
    for filename, expressions in runtime.items():
        script = (site / "js" / filename).read_text(encoding="utf-8")
        atlas, constants = atlas_edits(site, filename, lang, translate)
        replacements = {
            expression: runtime_label(filename, source, translate(source))
            for expression, source in expressions.items()
        }
        replacements.update(atlas)
        output = rewrite_runtime(filename, script, replacements) + constants
        (out / "js" / filename).write_text(output, encoding="utf-8")


def verify_artifact(
    stage: Path, pages: dict[str, Path], languages: list[str], *, draft: bool
) -> None:
    """Check emitted documents and asset bytes before the directory becomes deployable."""
    expected_sitemap = set()
    for route, path in pages.items():
        editions = {"en-GB": route, **{code: "/" + code + route for code in languages}}
        for code, address in editions.items():
            dest = stage / ("" if code == "en-GB" else code) / path
            html = dest.read_text(encoding="utf-8")
            doc = BeautifulSoup(html, "html.parser")
            if not draft:
                parser = SiteParser()
                parser.feed(html)
                # The gate keys its per-page CSP exceptions by source file, which is the same
                # for every edition of a page; the address names the edition that failed.
                errors = validate_csp_declarations(path.as_posix(), parser)
                if errors:
                    raise ValueError(f"{address}: " + "; ".join(errors))
            elif doc.select_one("form[action], form button:not([disabled])"):
                raise ValueError(f"Active form on private review page: {address}")
            if not doc.html or doc.html.get("lang") != code:
                raise ValueError(f"Wrong HTML language at {address}")
            indexable = path.as_posix() not in NOINDEX_PAGES
            robots = (
                "noindex,nofollow,noarchive"
                if draft
                else (INDEX_ROBOTS if indexable else NOINDEX_ROBOTS)
            )
            if [m.get("content") for m in doc.select('meta[name="robots"]')] != [robots]:
                raise ValueError(f"Wrong robots directive at {address}")
            canonical = [tag.get("href") for tag in doc.select('link[rel~="canonical"]')]
            if canonical != ([ORIGIN + address] if indexable else []):
                raise ValueError(f"Wrong canonical at {address}")
            expected = {key: ORIGIN + url for key, url in editions.items()} if indexable else {}
            if indexable:
                expected["x-default"] = ORIGIN + route
                expected_sitemap.add(ORIGIN + address)
            links = doc.select("link[hreflang]")
            alternatives = {
                str(tag["hreflang"]): tag.get("href")
                for tag in links
                if tag.get("rel") == ["alternate"]
            }
            if len(links) != len(expected) or alternatives != expected:
                raise ValueError(f"Wrong language alternatives at {address}")
            if route != "/404.html":
                relative = card_path(route, "" if code == "en-GB" else code)
                url = ORIGIN + "/" + relative.as_posix()
                for selector in ('meta[property="og:image"]', 'meta[name="twitter:image"]'):
                    if [m.get("content") for m in doc.select(selector)] != [url]:
                        raise ValueError(f"Wrong share image at {address}")
                with Image.open(stage / relative) as picture:
                    if picture.format != "PNG" or picture.size != (1200, 630):
                        raise ValueError(f"Invalid share image at {address}")
                    picture.verify()
    sitemap = stage / "sitemap.xml"
    if draft:
        if sitemap.exists() or (stage / "robots.txt").read_text() != "User-agent: *\nDisallow: /\n":
            raise ValueError("Private review artifact advertises discovery")
    else:
        root = ElementTree.parse(sitemap).getroot()
        entries = root.findall(f"{{{SITEMAP_NS}}}url")
        locations = [loc.text for entry in entries for loc in entry.findall(f"{{{SITEMAP_NS}}}loc")]
        if (
            root.tag != f"{{{SITEMAP_NS}}}urlset"
            or len(entries) != len(expected_sitemap)
            or len(locations) != len(expected_sitemap)
            or set(locations) != expected_sitemap
            or any(len(entry.findall(f"{{{SITEMAP_NS}}}loc")) != 1 for entry in entries)
        ):
            raise ValueError("Sitemap differs from the indexable page inventory")


def assemble(site: Path, catalogues: Path, offers: Path, out: Path, *, draft: bool = False) -> None:
    """Build a separate deploy tree. A stale or incomplete language receipt stops the build."""
    site = site.resolve()
    out = out.resolve()
    if out.exists() or site in out.parents or out in site.parents:
        raise ValueError("Use a fresh output directory outside the source site")
    pages = routes(site)
    phases = read_json(offers.with_name("offer_phase_plans.json"))["plans"]
    terms = protected(offers)
    runtime = read_json(catalogues / "runtime.json")
    destinations = pages.keys() | {f"/js/{name}" for name in runtime}
    receipt = source_receipt(site, pages, offers, catalogues / "runtime.json")
    approvals = read_json(catalogues / "publication.json")["approved"]
    if any((site / code).exists() for code in LANGUAGES):
        raise ValueError("Language directories must be assembled from reviewed catalogues")
    selected = list(LANGUAGES) if draft else list(approvals)
    tables: dict[str, dict[str, str]] = {}
    for lang in selected:
        if lang not in LANGUAGES:
            raise ValueError(f"Unknown language {lang}")
        path = catalogues / (lang + ".json")
        if not draft and approvals[lang] != {
            "source_sha256": receipt,
            "translation_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }:
            raise ValueError(f"Review receipt is stale for {lang}")
        tables[lang] = read_json(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "site"
        shutil.copytree(site, stage)
        for lang, values in tables.items():
            compile_runtime(
                site, stage / lang, runtime, partial(translated, translations=values, terms=terms)
            )
        for route, path in pages.items():
            source = (site / path).read_text()
            for lang in ["", *selected]:
                doc = BeautifulSoup(source, "html.parser")
                if selected:
                    for node in doc.find_all(string=PENDING_NOTICE):
                        if node.parent and node.parent.name == "p":
                            node.replace_with(SOURCE_LANGUAGE_NOTE)
                        elif node.parent and node.parent.name == "span":
                            node.parent.decompose()
                if lang:
                    translate_page(doc, route, lang, destinations, tables[lang], terms)
                if selected:
                    navigation(doc, route, selected, lang or "en-GB")
                if draft:
                    disable_review_actions(doc)
                attach_card(doc, route, lang, stage, phases)
                dest = stage / lang / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(doc.decode(formatter=PAGE_FORMAT), encoding="utf-8")
        if selected and not draft:
            sitemap = ElementTree.parse(site / "sitemap.xml")
            for entry in list(sitemap.getroot()):
                loc = entry.find(f"{{{SITEMAP_NS}}}loc")
                if loc is None or not loc.text:
                    raise ValueError("Malformed sitemap")
                route = urlsplit(loc.text).path
                for lang in selected:
                    element = ElementTree.SubElement(sitemap.getroot(), f"{{{SITEMAP_NS}}}url")
                    ElementTree.SubElement(element, f"{{{SITEMAP_NS}}}loc").text = (
                        ORIGIN + "/" + lang + route
                    )
            ElementTree.register_namespace("", SITEMAP_NS)
            sitemap.write(stage / "sitemap.xml", encoding="utf-8", xml_declaration=True)
        if draft:
            (stage / "sitemap.xml").unlink()
            (stage / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
        verify_artifact(stage, pages, selected, draft=draft)
        os.rename(stage, out)


def main() -> None:
    """Assemble either the approved public release or an isolated language preview."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("docs/site"))
    parser.add_argument("--catalogues", type=Path, default=Path("operations/locales"))
    parser.add_argument(
        "--offers", type=Path, default=Path("operations/catalogue/build_offers.json")
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--draft", action="store_true", help="Build an isolated, non-indexable review copy"
    )
    args = parser.parse_args()
    assemble(args.site, args.catalogues, args.offers, args.output, draft=args.draft)


if __name__ == "__main__":
    main()
