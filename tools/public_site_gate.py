# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public static-site deployment gate
"""Validate the deployable Fluctara public landing shell with stdlib only."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

REQUIRED_SECTIONS = {
    "hero",
    "what-is-fluctara",
    "programmes-and-app",
    "how-it-works",
    "calibration-demo",
    "evidence-and-safety",
    "research-and-experimental",
    "final-orientation",
}
LEGACY_IDS = {
    "hero",
    "vision",
    "usecases",
    "protocols",
    "demo",
    "science",
    "technology",
    "audio-engine",
    "biometrics",
    "cli",
    "comparison",
    "research",
    "api",
    "devices",
    "examples",
    "benchmarks",
    "glossary",
    "citation",
    "license",
    "roadmap",
    "faq",
    "access",
    "team",
}
REQUIRED_CSP = {
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "connect-src 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
}
STALE_OR_UNSAFE_COPY = {
    "verified by real-time eeg",
    "clinical protocols",
    "therapy & mental health",
    "consciousness-mediated healing",
    "supported devices",
    "healthapplication",
    "9,800+ tests",
    "2,100+ api operations",
    "560 python modules",
}
ALLOWED_EXTERNAL_HOSTS = {
    "app.fluctara.com",
    "fluctara.com",
    "orcid.org",
}
BYTE_BUDGETS = {
    "index.html": 45_000,
    "css/main.css": 55_000,
    "js/main.js": 20_000,
}


class SiteParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.section_ids: set[str] = set()
        self.links: list[tuple[str, dict[str, str]]] = []
        self.resources: list[str] = []
        self.inline_scripts = 0
        self.inline_styles = 0
        self.inline_handlers: list[str] = []
        self.h1_count = 0
        self.images_without_alt = 0
        self.buttons_without_type = 0
        self.csp = ""
        self.html_lang = ""
        self.primary_conversions: list[str] = []
        self.status_labels: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        element_id = values.get("id")
        if element_id:
            self.ids.append(element_id)
            if tag == "section":
                self.section_ids.add(element_id)
        if tag == "html":
            self.html_lang = values.get("lang", "")
        if tag == "h1":
            self.h1_count += 1
        if tag == "a":
            self.links.append((values.get("href", ""), values))
            classes = set(values.get("class", "").split())
            if "btn-primary" in classes:
                self.primary_conversions.append(values.get("data-conversion", ""))
        resource_link = tag == "link" and values.get("rel") in {
            "icon",
            "preload",
            "stylesheet",
        }
        if resource_link or tag in {"script", "img"}:
            resource = values.get("href") or values.get("src")
            if resource:
                self.resources.append(resource)
        if tag == "script" and not values.get("src"):
            self.inline_scripts += 1
        if tag == "style" or "style" in values:
            self.inline_styles += 1
        if tag == "img" and "alt" not in values:
            self.images_without_alt += 1
        if tag == "button" and not values.get("type"):
            self.buttons_without_type += 1
        for name in values:
            if name.startswith("on"):
                self.inline_handlers.append(name)
        if tag == "meta" and values.get("http-equiv", "").lower() == "content-security-policy":
            self.csp = values.get("content", "")
        classes = set(values.get("class", "").split())
        if "status-pill" in classes:
            self.status_labels.update(classes - {"status-pill"})


def local_target(site_root: Path, source: Path, href: str) -> Path | None:
    parsed = urlparse(href)
    if parsed.scheme or parsed.netloc or href.startswith("#"):
        return None
    path = unquote(parsed.path)
    if not path:
        return None
    target = site_root / path.lstrip("/") if path.startswith("/") else source.parent / path
    if path.endswith("/"):
        target /= "index.html"
    return target.resolve()


def validate(site_root: Path) -> list[str]:
    errors: list[str] = []
    index = site_root / "index.html"
    css_path = site_root / "css/main.css"
    js_path = site_root / "js/main.js"
    for path in (index, css_path, js_path):
        if not path.is_file():
            errors.append(f"missing required file: {path}")
    if errors:
        return errors

    html = index.read_text(encoding="utf-8")
    css = css_path.read_text(encoding="utf-8")
    js = js_path.read_text(encoding="utf-8")
    parser = SiteParser()
    parser.feed(html)

    duplicates = sorted(name for name, count in Counter(parser.ids).items() if count > 1)
    if duplicates:
        errors.append(f"duplicate ids: {', '.join(duplicates)}")
    missing_sections = sorted(REQUIRED_SECTIONS - parser.section_ids)
    if missing_sections:
        errors.append(f"missing landing sections: {', '.join(missing_sections)}")
    missing_legacy = sorted(LEGACY_IDS - set(parser.ids))
    if missing_legacy:
        errors.append(f"missing legacy ids: {', '.join(missing_legacy)}")
    if parser.html_lang != "en-GB":
        errors.append(f"html lang must be en-GB, found {parser.html_lang!r}")
    if parser.h1_count != 1:
        errors.append(f"expected one h1, found {parser.h1_count}")
    if parser.inline_scripts:
        errors.append(f"inline scripts are forbidden, found {parser.inline_scripts}")
    if parser.inline_styles:
        errors.append(f"inline styles are forbidden, found {parser.inline_styles}")
    if parser.inline_handlers:
        errors.append(f"inline event handlers are forbidden: {parser.inline_handlers}")
    if parser.images_without_alt:
        errors.append(f"images without alt: {parser.images_without_alt}")
    if parser.buttons_without_type:
        errors.append(f"buttons without explicit type: {parser.buttons_without_type}")

    csp_directives = {directive.strip() for directive in parser.csp.split(";") if directive.strip()}
    missing_csp = sorted(REQUIRED_CSP - csp_directives)
    if missing_csp:
        errors.append(f"missing CSP directives: {', '.join(missing_csp)}")
    if "'unsafe-inline'" in parser.csp or "'unsafe-eval'" in parser.csp:
        errors.append("CSP contains an unsafe script/style source")

    for href, attrs in parser.links:
        if not href:
            errors.append("empty link href")
            continue
        parsed = urlparse(href)
        if href.startswith("#"):
            fragment = unquote(parsed.fragment)
            if fragment not in parser.ids:
                errors.append(f"broken fragment link: {href}")
        elif parsed.scheme in {"http", "https"}:
            if parsed.hostname not in ALLOWED_EXTERNAL_HOSTS:
                errors.append(f"unapproved external link host: {parsed.hostname}")
            if attrs.get("target") == "_blank" and "noopener" not in attrs.get("rel", "").split():
                errors.append(f"target=_blank missing rel=noopener: {href}")
        elif parsed.scheme not in {"", "mailto"}:
            errors.append(f"unapproved link scheme: {parsed.scheme}")
        target = local_target(site_root, index, href)
        if target is not None:
            if not target.is_relative_to(site_root):
                errors.append(f"local link escapes site root: {href}")
            elif not target.is_file():
                errors.append(f"missing local link target: {href}")

    for resource in parser.resources:
        parsed = urlparse(resource)
        if parsed.scheme in {"http", "https"} or parsed.netloc:
            errors.append(f"external page resource is forbidden: {resource}")
            continue
        target = local_target(site_root, index, resource)
        if target is not None:
            if not target.is_relative_to(site_root):
                errors.append(f"local resource escapes site root: {resource}")
            elif not target.is_file():
                errors.append(f"missing local resource: {resource}")

    if not parser.primary_conversions or set(parser.primary_conversions) != {"explore-programmes"}:
        errors.append("all visually primary CTAs must use the single explore-programmes action")
    required_statuses = {
        "status-implemented",
        "status-boundary",
        "status-unavailable",
        "status-qualified",
        "status-research",
        "status-experimental",
    }
    missing_statuses = sorted(required_statuses - parser.status_labels)
    if missing_statuses:
        errors.append(f"missing public status labels: {', '.join(missing_statuses)}")

    html_lower = html.lower()
    for phrase in sorted(STALE_OR_UNSAFE_COPY):
        if phrase in html_lower:
            errors.append(f"stale or unsafe copy remains: {phrase}")
    if "not a medical device" not in html_lower:
        errors.append("non-medical boundary is missing")
    if "not eeg input" not in html_lower or "not evidence of a personal outcome" not in html_lower:
        errors.append("illustrative demo boundary is incomplete")
    if "no purchase or app-launch cta" not in html_lower:
        errors.append("experimental conversion boundary is missing")

    if not re.search(r"^\.fade-in\s*\{[^}]*opacity:\s*1", css, re.MULTILINE | re.DOTALL):
        errors.append("fade-in content is not visible by default")
    if ".js-motion .fade-in" not in css:
        errors.append("progressive motion scope is missing")
    if "prefers-reduced-motion: reduce" not in css:
        errors.append("reduced-motion stylesheet is missing")
    if "fetch(" in js or "sendBeacon" in js or "XMLHttpRequest" in js or "WebSocket" in js:
        errors.append("landing JavaScript contains a network telemetry primitive")
    if "fluctara:conversion" not in js or "data-conversion" not in html:
        errors.append("consent-safe conversion event seam is missing")

    for relative, budget in BYTE_BUDGETS.items():
        size = (site_root / relative).stat().st_size
        if size > budget:
            errors.append(f"byte budget exceeded: {relative} is {size}, limit {budget}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("docs/site"))
    args = parser.parse_args()
    site_root = args.site.resolve()
    errors = validate(site_root)
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print("public-site-gate: PASS")
    for relative, budget in BYTE_BUDGETS.items():
        size = (site_root / relative).stat().st_size
        print(f"  {relative}: {size}/{budget} bytes")
    print(f"  landing sections: {len(REQUIRED_SECTIONS)}")
    print(f"  legacy ids: {len(LEGACY_IDS)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
