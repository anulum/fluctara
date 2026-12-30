# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public journey route manifest and browser contracts
"""State the public route inventory and the contracts a real browser must satisfy.

The route list is written out here rather than read from the generator. A gate
that imports the generator's own inventory only proves the generator agrees with
itself; stating the expectation independently is what lets a dropped or renamed
route be noticed. `tools/public_site_gate.py` takes the same position for the
static checks, and this module is its browser-side counterpart.

The contract functions return violations instead of asserting. That is what makes
the negative controls honest: the test that proves the site is clean and the test
that proves the check has teeth call the same function, so a check that silently
stopped looking would fail its negative control rather than pass everything.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page

SITE = Path(__file__).resolve().parents[2] / "docs/site"

#: The exact public API endpoint a purchase form is allowed to post to. Stated
#: here as a literal for the same reason as the routes: a form that started
#: posting somewhere else must fail this gate, not be described by it.
CHECKOUT_ENDPOINT = "https://api.fluctara.com/api/v1/public-purchases/checkout"

#: The two legal instruments that predate the shared page shell. Measured, not
#: assumed: they are the only public routes that carry neither a `<main>`
#: landmark nor the primary navigation, and every other route — the 404 page
#: included — carries both. One renderer, two consequences: a visitor who lands
#: on either has no way back into the site and no region to skip to.
#:
#: Repairing them means changing the policy renderer, which belongs to WEB-12's
#: source owners. This gate records the gap and stops it growing; the tests that
#: use this set fail in both directions, so fixing either page fails the gate and
#: forces this constant to be deleted rather than left describing a site that no
#: longer has the problem.
LEGACY_LEGAL_ROUTES = frozenset({"/privacy-policy.html", "/terms.html"})

#: The error page carries its own four-link navigation instead of the shared
#: seven-link block, and no menu button. Measured: it is visible and usable at
#: 320px, 390px and 1280px alike, so this is a difference rather than a break —
#: which is why it is recorded here and left to WEB-13's "polish mobile 404
#: navigation" rather than repaired under a regression-gate card.
UNSHARED_NAVIGATION_ROUTES: frozenset[str] = frozenset()

#: Public documents served from the site root rather than a directory index.
TOP_LEVEL_DOCUMENT_ROUTES = (
    "/404.html",
    "/accessibility.html",
    "/privacy-policy.html",
    "/terms.html",
)

TOPIC_ROUTES = tuple(
    f"/{slug}/"
    for slug in (
        "about",
        "collections",
        "data-and-privacy",
        "developers",
        "evidence",
        "evidence-architecture",
        "explore",
        "faq",
        "licence",
        "pricing",
        "programmes",
        "reliability",
        "safety",
        "sensory",
        "sessions",
        "statistics",
        "statutory-rights",
        "technology",
        "terms-of-sale",
        "visual",
    )
)

EVIDENCE_ROUTES = (
    "/evidence/binaural-beats-cognitive-outcomes/",
    "/evidence/binaural-beats-procedural-anxiety/",
)

#: Every published programme detail page. Each one is a build offer that declares
#: its own sale state in its bytes.
PROGRAMME_ROUTES = tuple(
    f"/programmes/{slug}/"
    for slug in (
        "528-hz-cellular-healing",
        "afternoon-energy-recharge",
        "creative-flow-state",
        "deep-focus-and-flow-state",
        "deep-relaxation-and-recovery",
        "deep-sleep-induction",
        "instant-calm",
        "morning-activation",
        "natural-pain-relief",
        "pre-performance-peak-state",
        "sacred-connection",
        "study-and-learning-enhancement",
        "theta-gateway-deep-meditation",
        "twenty-minute-power-nap",
        "zen-meditation",
    )
)

#: The Human Holonomic Atlas: a directory index and its research pages, each a
#: standalone document with the shared navigation. The review page is published
#: but not indexed.
ATLAS_ROUTES = (
    "/human-holonomic-atlas/",
    *(
        f"/human-holonomic-atlas/{name}.html"
        for name in ("body", "cohort", "conditions", "interior", "motion", "review", "validation")
    ),
)

#: The device inventory: an index of every catalogued device and one page each for
#: EEG devices, other sensors and outputs. The access guides share the same navigation.
DEVICE_ROUTES = (
    "/sensory/devices/",
    *(f"/sensory/devices/{name}/" for name in ("eeg", "outputs", "sensors")),
    *(f"/sensory/devices/{name}/" for name in ("boards", "signals", "accounts", "recordings")),
)

PUBLIC_ROUTES = (
    "/",
    *TOP_LEVEL_DOCUMENT_ROUTES,
    *TOPIC_ROUTES,
    *EVIDENCE_ROUTES,
    *PROGRAMME_ROUTES,
    *ATLAS_ROUTES,
    *DEVICE_ROUTES,
)

#: The sale state markers the generator writes, mirroring
#: `tools/public_site_gate.py`. A page carrying neither is refused rather than
#: assumed to be a preview: a page that lost its marker would otherwise look
#: exactly like one that never offered a purchase.
OFFER_STATE_MARKERS = {
    "preview": "<!-- fluctara-offer-state: preview -->",
    "on_sale": "<!-- fluctara-offer-state: on_sale -->",
}


def source_path(route: str) -> Path:
    """Return the file on disk that a public route is served from."""
    if route == "/":
        return SITE / "index.html"
    if route.endswith(".html"):
        return SITE / route.lstrip("/")
    return SITE / route.strip("/") / "index.html"


def declared_offer_state(html: str) -> str | None:
    """Return the single sale state the given page bytes declare, else None.

    None covers both "no marker" and "more than one marker". Neither is a state
    the page may be published in, and the caller reports it as a violation.
    """
    declared = [name for name, marker in OFFER_STATE_MARKERS.items() if marker in html]
    return declared[0] if len(declared) == 1 else None


def reflow_violations(page: Page, route: str, width: int) -> list[str]:
    """Report horizontal overflow of the document at the current viewport."""
    scroll_width = page.evaluate("document.documentElement.scrollWidth")
    if scroll_width > width:
        return [f"{route} at {width}px: document scrollWidth {scroll_width} exceeds the viewport"]
    return []


def availability_violations(page: Page, route: str, declared: str | None) -> list[str]:
    """Report where the rendered page contradicts the sale state it declares.

    `tools/public_site_gate.py` already holds the markup to this contract. This
    is the half that only a browser can see: a control present in the bytes but
    hidden by CSS or removed by script still reads as "on sale" to the static
    gate while a visitor is offered nothing, and a page whose marker went stale
    projects a sale the page no longer makes.
    """
    violations: list[str] = []
    if declared is None:
        return [f"{route}: does not declare exactly one sale state"]

    controls = page.locator('button[data-conversion="purchase-programme"]')
    visible = [control for control in controls.all() if control.is_visible()]

    if declared == "preview":
        if visible:
            violations.append(
                f"{route}: declares preview but renders {len(visible)} visible purchase control(s)"
            )
        return violations

    # on_sale: the offer must actually be purchasable, in the browser, through
    # the exact endpoint. Two controls, because an on-sale build offer publishes
    # an audio and an audiovisual variant.
    if len(visible) != 2:
        violations.append(
            f"{route}: declares on_sale but renders {len(visible)} visible purchase "
            "control(s), expected 2"
        )
    for control in visible:
        if control.is_disabled():
            violations.append(f"{route}: purchase control is rendered disabled while on sale")
    actions = page.locator("form.purchase-form").evaluate_all(
        "forms => forms.filter(f => f.offsetParent !== null).map(f => f.action)"
    )
    for action in actions:
        if action != CHECKOUT_ENDPOINT:
            violations.append(f"{route}: purchase form posts to {action}, not the public endpoint")
    if len(actions) != 2:
        violations.append(
            f"{route}: declares on_sale but exposes {len(actions)} visible purchase form(s)"
        )
    return violations


def hide_purchase_controls(html: str) -> str:
    """Return the page bytes with its purchase panels hidden, marker untouched.

    This is the stale-projection shape no static check can catch: the page still
    declares a sale, still contains every control and every form action, and a
    visitor is shown none of them. The `hidden` attribute is used rather than an
    injected stylesheet because the page's own CSP is `style-src 'self'`, which
    would drop an inline style and leave the control silently still visible.
    `.purchase-panel` carries no `display` declaration, so the user-agent rule
    for `[hidden]` is what decides.
    """
    return html.replace('<div class="purchase-panel"', '<div hidden class="purchase-panel"')


def disable_purchase_controls(html: str) -> str:
    """Return the page bytes with the purchase submit controls made inert.

    The control is present, visible and described as on sale; pressing it does
    nothing. The site already has a `.purchase-disabled` styling hook, so this is
    a state the surface can genuinely reach rather than an invented one.
    """
    return html.replace(
        '<button class="btn btn-primary" type="submit" data-conversion="purchase-programme">',
        '<button class="btn btn-primary" type="submit" disabled '
        'data-conversion="purchase-programme">',
    )


def project_stale_preview(html: str) -> str:
    """Return the page bytes with the sale marker rewound while the sale renders.

    The mirror image of `hide_purchase_controls`: the page says it is not selling
    and offers the purchase anyway.
    """
    return html.replace(OFFER_STATE_MARKERS["on_sale"], OFFER_STATE_MARKERS["preview"], 1)


def force_horizontal_overflow(html: str, width: int) -> str:
    """Return the page bytes with one element deliberately wider than the viewport.

    A canvas sized by its presentational width attribute, not an inline style:
    the page's CSP is `style-src 'self'`, so an injected style attribute would be
    dropped and the control would prove nothing. Neither `html` nor `body`
    carries `overflow-x: hidden`, so the element genuinely widens the document.
    """
    return re.sub(
        r"(<body[^>]*>)",
        r'\1<canvas data-negative-control="overflow" width="'
        + str(width + 400)
        + '" height="4"></canvas>',
        html,
        count=1,
    )
