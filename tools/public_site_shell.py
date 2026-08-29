# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared public page shell
# ruff: noqa: E501
"""Own the one head, navigation, and footer every public page is built from.

Each generator used to carry its own copy of this markup. The copies drifted:
the catalogue pages ended up labelling the application "Optional App" — the
superseded hierarchy the landing gate explicitly rejects — and dropped the
Reliability link from their footer, while the evidence pages kept both. A single
owner makes that class of divergence unrepresentable rather than merely
detected, so a navigation change is one edit instead of a reconciliation.
"""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

if __package__ in {None, ""}:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.public_structured_data import render_block

BASE_URL = "https://fluctara.com"
APP_SESSION_URL = "https://app.fluctara.com/session"
SOCIAL_IMAGE = f"{BASE_URL}/assets/screenshot.png"
SOCIAL_IMAGE_ALT = "Fluctara app-first session surface with a cyan sinusoidal signal"

# `form-action 'self'` is the site-wide rule. Only the catalogue pages carry a
# purchase form that posts to the API host, so only they widen it, and they
# widen it by exactly one origin.
CATALOGUE_FORM_ACTION = " https://api.fluctara.com"

#: Route -> visible label for the pages the primary navigation exposes. The
#: remaining public routes are reachable from the footer map; a navigation that
#: lists every page stops being a navigation.
PRIMARY_NAVIGATION: tuple[tuple[str, str], ...] = (
    ("/technology/", "Technology"),
    ("/sessions/", "Sessions"),
    ("/evidence-architecture/", "Evidence"),
    ("/safety/", "Safety"),
    ("/programmes/", "Programmes"),
    ("/pricing/", "Pricing"),
)

#: Footer map: heading -> ((href, label), ...). This is the complete public
#: surface, and it is what a crawler follows from any page on the site.
FOOTER_MAP: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "System",
        (
            ("/technology/", "Signal technology"),
            ("/sessions/", "Sessions and limits"),
            ("/visual/", "Visual layer"),
            ("/developers/", "For developers"),
        ),
    ),
    (
        "Catalogue",
        (
            ("/programmes/", "Programmes"),
            ("/collections/", "Collections"),
            ("/licence/", "File licence"),
            (APP_SESSION_URL, "Open App"),
        ),
    ),
    (
        "Trust",
        (
            ("/evidence-architecture/", "Evidence architecture"),
            ("/evidence/", "Evidence Lens"),
            ("/reliability/", "Reliability"),
            ("/safety/", "Safety"),
            ("/data-and-privacy/", "Data and privacy"),
        ),
    ),
)


def page_head(
    title: str,
    description: str,
    canonical: str,
    depth: int,
    *,
    marker: str,
    catalogue_forms: bool = False,
    extra_stylesheet: str = "",
) -> str:
    """Render shared strict metadata and local assets.

    `marker` is the generating tool's own provenance comment: the shell is
    shared, but each page still records which generator produced it.
    """

    prefix = "../" * depth
    form_action = f"form-action 'self'{CATALOGUE_FORM_ACTION if catalogue_forms else ''}"
    extra = (
        f'\n  <link rel="stylesheet" href="{prefix}css/{extra_stylesheet}">'
        if extra_stylesheet
        else ""
    )
    return f"""<!DOCTYPE html>
{marker}
<html lang="en-GB" class="no-js">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="color-scheme" content="dark light">
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'self'; {form_action}; upgrade-insecure-requests">
  <script src="{prefix}js/boot.js"></script>
  <title>{escape(title)}</title>
  <meta name="description" content="{escape(description, quote=True)}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{escape(title, quote=True)}">
  <meta property="og:description" content="{escape(description, quote=True)}">
  <meta property="og:url" content="{escape(canonical, quote=True)}">
  <meta property="og:image" content="{SOCIAL_IMAGE}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="{SOCIAL_IMAGE_ALT}">
  <meta property="og:locale" content="en_GB">
  <meta property="og:site_name" content="Fluctara">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{escape(title, quote=True)}">
  <meta name="twitter:description" content="{escape(description, quote=True)}">
  <meta name="twitter:image" content="{SOCIAL_IMAGE}">
  <meta name="twitter:image:alt" content="{SOCIAL_IMAGE_ALT}">
  <link rel="canonical" href="{escape(canonical, quote=True)}">
  <link rel="alternate" hreflang="en-GB" href="{escape(canonical, quote=True)}">
  <link rel="alternate" hreflang="x-default" href="{escape(canonical, quote=True)}">
  <link rel="icon" href="{prefix}assets/favicon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="{prefix}css/main.css">{extra}
  <script src="{prefix}js/main.js" defer></script>
{render_block(canonical, title, description, home=canonical == f"{BASE_URL}/")}
</head>"""


def navigation(current: str = "", *, body_class: str = "") -> str:
    """Render the one primary navigation, marking at most one route current.

    `current` is a route such as "/technology/". A value that matches no route
    marks nothing current, which is the correct outcome for a page that is not
    itself in the primary navigation.

    `body_class` carries a page-family class onto `<body>`. The root page needs
    `landing-page`, which scopes the landing stylesheet; without it a large part
    of that stylesheet silently stops applying.
    """

    marker = ' aria-current="page"'
    items = "".join(
        f'\n      <li><a href="{href}"{marker if href == current else ""}>{label}</a></li>'
        for href, label in PRIMARY_NAVIGATION
    )
    attribute = f' class="{body_class}"' if body_class else ""
    # One field behind every page, the landing included. It began inside the
    # landing's welcome gate, which is why every other page had a flat ground;
    # as a fixed layer it is the same waves and rules everywhere, and the
    # surfaces above it are translucent so it shows through.
    field = (
        '\n<div class="site-field" aria-hidden="true"></div>'
        '\n<canvas id="site-canvas" aria-hidden="true"></canvas>'
    )
    return f"""<body{attribute}>{field}
<a href="#main-content" class="skip-link">Skip to content</a>
<nav class="nav nav-scrolled" aria-label="Main navigation">
  <div class="container">
    <a href="/" class="nav-brand" aria-label="Fluctara home">Fluctara</a>
    <ul class="nav-links" id="primary-navigation">{items}
      <li><a href="{APP_SESSION_URL}" class="nav-app-link" data-conversion="open-app">Open App</a></li>
      <li><button class="theme-toggle" type="button" aria-label="Switch to light theme" title="Switch colour theme"><span class="icon-sun" aria-hidden="true">&#9728;</span><span class="icon-moon" aria-hidden="true">&#9790;</span></button></li>
    </ul>
    <button class="hamburger" type="button" aria-label="Open navigation" aria-expanded="false" aria-controls="primary-navigation"><span></span><span></span><span></span></button>
  </div>
</nav>"""


def footer(depth: int) -> str:
    """Render the shared public footer and close the document."""

    prefix = "../" * depth
    columns = "".join(
        f"\n      <div><h3>{heading}</h3>"
        + "".join(f'<a href="{href}">{label}</a>' for href, label in links)
        + "</div>"
        for heading, links in FOOTER_MAP
    )
    return f"""</main>
<footer id="support" class="footer">
  <div class="container">
    <div class="footer-grid footer-grid-expanded">
      <div><h2 class="footer-brand">Fluctara</h2><p>Research-led audio software with explicit evidence, safety, and experimental boundaries.</p></div>{columns}
      <div><h3>Help and legal</h3><a href="/about/">About</a><a href="/faq/">FAQ</a><a href="mailto:protoscience@anulum.li">Contact support</a><a href="{prefix}accessibility.html">Accessibility</a><a href="{prefix}privacy-policy.html">Privacy Policy</a><a href="{prefix}terms.html">Terms of Service</a></div>
    </div>
    <div class="footer-bottom"><span>Fluctara &middot; Anulum Institute &middot; 2026</span><span>English source &middot; German publication pending reviewed translation</span></div>
  </div>
</footer>
</body>
</html>
"""


def breadcrumb(items: list[tuple[str, str | None]]) -> str:
    """Render BreadcrumbList microdata from label and optional URL pairs."""

    values: list[str] = []
    for index, (label, url) in enumerate(items, start=1):
        name = f'<span itemprop="name">{escape(label)}</span>'
        content = f'<a itemprop="item" href="{escape(url, quote=True)}">{name}</a>' if url else name
        values.append(
            '<li itemprop="itemListElement" itemscope itemtype="https://schema.org/ListItem">'
            f'{content}<meta itemprop="position" content="{index}"></li>'
        )
    return (
        '<nav class="breadcrumbs" aria-label="Breadcrumb"><ol itemscope '
        'itemtype="https://schema.org/BreadcrumbList">' + "".join(values) + "</ol></nav>"
    )
