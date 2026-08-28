# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — public structured-data contract
"""Single owner for the public site's JSON-LD graph.

Every indexable route on ``fluctara.com`` carries exactly one
``application/ld+json`` block. This module is the only place that decides what
goes into it, so the hand-maintained pages and the three page generators cannot
drift apart, and :mod:`tools.public_seo_site` can validate the deployed HTML
against the same source of truth that produced it.

Truthfulness boundary
---------------------
The graph describes only what the visible page already states: the publisher,
the site, and the page itself. It deliberately omits every construct that would
assert evidence the product does not have — no ``Offer``, ``Product``,
``AggregateRating``, ``Review``, ``MedicalEntity``, ``HealthApplication``, or
``SearchAction``. A ``SearchAction`` in particular would advertise a site search
that does not exist. Adding any such node is a structured-data-drift incident
under ``docs/trust/search-conversion-operations.md``, not a routine enrichment.

Content-Security-Policy note
----------------------------
The site ships ``script-src 'self'`` with no inline allowance. A
``<script type="application/ld+json">`` element holds a data block rather than
an executable script, so the user agent never treats it as script execution and
CSP does not apply to it. No policy relaxation is required, and none was made.
"""

from __future__ import annotations

import json
from typing import Any

BASE_URL = "https://fluctara.com"
ORGANIZATION_ID = f"{BASE_URL}/#organization"
WEBSITE_ID = f"{BASE_URL}/#website"
LANGUAGE = "en-GB"
#: The publisher's contact address, matching the footer's "Contact support" link.
CONTACT_EMAIL = "protoscience@anulum.li"
#: The only deployed brand mark. `assets/screenshot.png` is a product
#: screenshot, not a logo, so it is not offered here as one.
LOGO_URL = f"{BASE_URL}/assets/favicon.svg"
ORCID_URL = "https://orcid.org/0009-0009-3560-0851"

JsonLd = dict[str, Any]


def organization_node() -> JsonLd:
    """Return the publisher node behind every page on the site.

    Returns
    -------
    dict
        A schema.org ``Organization`` describing Fluctara, its parent, its
        founder, and its support address. Every value restates something the
        footer already shows to a reader.
    """
    return {
        "@type": "Organization",
        "@id": ORGANIZATION_ID,
        "name": "Fluctara",
        "url": f"{BASE_URL}/",
        "logo": LOGO_URL,
        "email": CONTACT_EMAIL,
        "parentOrganization": {"@type": "Organization", "name": "Anulum Institute"},
        "founder": {
            "@type": "Person",
            "name": "Miroslav Šotek",
            "identifier": ORCID_URL,
        },
    }


def website_node() -> JsonLd:
    """Return the site node that every page declares itself part of.

    Returns
    -------
    dict
        A schema.org ``WebSite`` naming the site, its single published
        language, and its publisher. It carries no ``potentialAction``: the
        site has no search endpoint to point one at.
    """
    return {
        "@type": "WebSite",
        "@id": WEBSITE_ID,
        "name": "Fluctara",
        "url": f"{BASE_URL}/",
        "inLanguage": LANGUAGE,
        "publisher": {"@id": ORGANIZATION_ID},
    }


def webpage_node(canonical: str, title: str, description: str) -> JsonLd:
    """Return the node describing one indexable route.

    Parameters
    ----------
    canonical:
        The page's exact self-referencing canonical URL.
    title:
        The page's ``<title>`` text, reused verbatim so the graph cannot
        describe a different page than the one a reader sees.
    description:
        The page's ``<meta name="description">`` content, reused verbatim for
        the same reason.

    Returns
    -------
    dict
        A schema.org ``WebPage`` bound to the site node by reference.
    """
    return {
        "@type": "WebPage",
        "@id": f"{canonical}#webpage",
        "url": canonical,
        "name": title,
        "description": description,
        "inLanguage": LANGUAGE,
        "isPartOf": {"@id": WEBSITE_ID},
    }


def page_graph(canonical: str, title: str, description: str, *, home: bool) -> JsonLd:
    """Return the complete JSON-LD graph for one indexable route.

    The home page defines the publisher and the site once; every other route
    references the site by ``@id`` and defines only itself. That keeps the
    duplicated payload off the inner routes while still giving each of them a
    resolvable place in the graph.

    Parameters
    ----------
    canonical:
        The page's exact self-referencing canonical URL.
    title:
        The page's ``<title>`` text.
    description:
        The page's meta description.
    home:
        Whether this route is the site root, which alone carries the
        ``Organization`` and ``WebSite`` definitions.

    Returns
    -------
    dict
        A ``@graph`` document ready to serialise into the page head.
    """
    nodes: list[JsonLd] = []
    if home:
        nodes.extend((organization_node(), website_node()))
    nodes.append(webpage_node(canonical, title, description))
    return {"@context": "https://schema.org", "@graph": nodes}


def render_block(canonical: str, title: str, description: str, *, home: bool) -> str:
    """Render the exact ``<script>`` element for one indexable route.

    Parameters
    ----------
    canonical:
        The page's exact self-referencing canonical URL.
    title:
        The page's ``<title>`` text.
    description:
        The page's meta description.
    home:
        Whether this route is the site root.

    Returns
    -------
    str
        A two-space-indented ``application/ld+json`` block matching the
        surrounding head indentation of every page on the site.

    Notes
    -----
    The element's contents are raw text, not markup: HTML entities are never
    decoded inside it, so escaping with ``html.escape`` would corrupt the JSON.
    ``<``, ``>``, and ``&`` are therefore emitted as JSON ``\\u`` escapes
    instead. That keeps the payload valid JSON, decodes back to the original
    characters, and makes it impossible for a future title or description to
    close the element early.
    """
    graph = page_graph(canonical, title, description, home=home)
    body = json.dumps(graph, ensure_ascii=False, indent=2)
    for character, escaped in (("&", "\\u0026"), ("<", "\\u003c"), (">", "\\u003e")):
        body = body.replace(character, escaped)
    indented = "\n".join(f"  {line}" for line in body.splitlines())
    return f'  <script type="application/ld+json">\n{indented}\n  </script>'
