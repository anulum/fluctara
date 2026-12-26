# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared public page shell
"""Own the one head, navigation, and footer every public page is built from.

Each generator used to carry its own copy of this markup. The copies drifted:
the catalogue pages ended up labelling the application "Optional App" — the
superseded hierarchy the landing gate explicitly rejects — and dropped the
Reliability link from their footer, while the evidence pages kept both. A single
owner makes that class of divergence unrepresentable rather than merely
detected, so a navigation change is one edit instead of a reconciliation.
"""

from __future__ import annotations

from html import escape
from urllib.parse import quote

from tools.public_structured_data import render_block

BASE_URL = "https://fluctara.com"
ATOM_FEED_URL = f"{BASE_URL}/feed.xml"
APP_SESSION_URL = "https://app.fluctara.com/session"
PURCHASE_RECOVERY_URL = "https://api.fluctara.com/api/v1/public-purchases/recover"
WITHDRAWAL_URL = "https://api.fluctara.com/api/v1/public-purchases/withdraw"
# The supplier named in the Terms of Service, decided by the owner on 2026-12-25.
SUPPLIER = "Miroslav Šotek, Anulum Institute / ANULUM / Fortis Studio"
SOCIAL_IMAGE = f"{BASE_URL}/assets/screenshot.png"
SOCIAL_IMAGE_ALT = "Fluctara app-first session surface with a cyan sinusoidal signal"

# `form-action 'self'` is the site-wide rule. Only the catalogue pages carry a
# purchase form that posts to the API host, so only they widen it: by the API
# origin the form posts to, and by the provider checkout origin the API answers
# with a 303 to. Browsers enforce `form-action` on every redirect of a form
# submission, so without the checkout origin the buyer's click on "Continue to
# secure checkout" silently stays on the page (seen in Chrome, 2026-11-16).
CATALOGUE_FORM_ACTION = " https://api.fluctara.com https://polar.sh"
# `connect-src 'none'` is the site-wide rule. Only `/statistics/` reads the
# public unauthenticated aggregate count from the application host, so only it
# opens `connect-src` to that single origin without credentials or cookies.
PUBLIC_STATISTICS_CONNECT_SRC = "https://app.fluctara.com"

#: Route -> visible label for the pages the primary navigation exposes. The
#: remaining public routes are reachable from the footer map; a navigation that
#: lists every page stops being a navigation.
PRIMARY_NAVIGATION: tuple[tuple[str, str], ...] = (
    ("/technology/", "Technology"),
    ("/sessions/", "Sessions"),
    ("/sensory/", "Sensory"),
    ("/human-holonomic-atlas/", "Atlas"),
    ("/evidence-architecture/", "Evidence"),
    ("/safety/", "Safety"),
    ("/programmes/", "Programmes"),
    ("/pricing/", "Pricing"),
)

#: Footer map: heading -> ((href, label), ...). With the help and legal column in
#: `footer`, it links every public page or the page above it, and it is what a
#: crawler follows from any page on the site. The site gate refuses an omission.
FOOTER_MAP: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "System",
        (
            ("/explore/", "Explore the system"),
            ("/technology/", "Signal technology"),
            ("/sessions/", "Sessions and limits"),
            ("/sensory/", "Sensory body map"),
            ("/human-holonomic-atlas/", "Human Holonomic Atlas"),
            ("/visual/", "Visual layer"),
            ("/developers/", "For developers"),
        ),
    ),
    (
        "Catalogue",
        (
            ("/programmes/", "Programmes"),
            ("/pricing/", "Pricing"),
            (PURCHASE_RECOVERY_URL, "My purchases"),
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
    public_statistics_api: bool = False,
    extra_stylesheet: str = "",
    preview_player: bool = False,
    extra_scripts: tuple[str, ...] = (),
) -> str:
    """Render shared strict metadata and local assets.

    `marker` is the generating tool's own provenance comment: the shell is
    shared, but each page still records which generator produced it.
    `public_statistics_api` widens `connect-src` from `'none'` to the single
    application origin solely for `/statistics/`.
    `extra_scripts` appends local deferred modules after `main.js` (and after
    `preview.js` when enabled), preserving the pre-paint script contract.
    """

    prefix = "../" * depth
    connect_src = (
        f"connect-src {PUBLIC_STATISTICS_CONNECT_SRC}"
        if public_statistics_api
        else "connect-src 'none'"
    )
    form_action = f"form-action 'self'{CATALOGUE_FORM_ACTION if catalogue_forms else ''}"
    extra = (
        f'\n  <link rel="stylesheet" href="{prefix}css/{extra_stylesheet}">'
        if extra_stylesheet
        else ""
    )
    # Both, or the control is broken in one of two ways: without the script the
    # button does nothing, and without the stylesheet the panel opens unstyled
    # over the page. They are added in different places on purpose — see below.
    player_stylesheet = f'\n  <link rel="stylesheet" href="{prefix}css/preview.css">'
    # The player's script goes *after* main.js, not into `extra`. The published
    # contract is that the first two scripts are exactly synchronous boot.js then
    # deferred main.js: boot.js swaps the no-JS class before the first paint and
    # nothing may come between them. A further deferred module is fine, and this
    # is one — but only behind them.
    player_script = f'\n  <script src="{prefix}js/preview.js" defer></script>'
    if preview_player:
        extra += player_stylesheet
    else:
        player_script = ""
    deferred_scripts = "".join(
        f'\n  <script src="{prefix}js/{escape(script, quote=True)}" defer></script>'
        for script in extra_scripts
    )
    return (
        "<!DOCTYPE html>\n"
        f"{marker}\n"
        '<html lang="en-GB" class="no-js">\n'
        "<head>\n"
        '  <meta charset="UTF-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        '  <meta name="color-scheme" content="dark light">\n'
        '  <meta http-equiv="Content-Security-Policy" content="default-src \'self\'; '
        "script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' "
        f"https://app.fluctara.com; font-src 'self'; {connect_src}; object-src 'none'; "
        f"""base-uri 'self'; {form_action}; upgrade-insecure-requests">\n"""
        f'  <script src="{prefix}js/boot.js"></script>\n'
        f"  <title>{escape(title)}</title>\n"
        f'  <meta name="description" content="{escape(description, quote=True)}">\n'
        '  <meta name="robots" content="index,follow,max-image-preview:large">\n'
        '  <meta name="tdm-reservation" content="1">\n'
        '  <meta property="og:type" content="website">\n'
        f'  <meta property="og:title" content="{escape(title, quote=True)}">\n'
        f'  <meta property="og:description" content="{escape(description, quote=True)}">\n'
        f'  <meta property="og:url" content="{escape(canonical, quote=True)}">\n'
        f'  <meta property="og:image" content="{SOCIAL_IMAGE}">\n'
        '  <meta property="og:image:width" content="1200">\n'
        '  <meta property="og:image:height" content="630">\n'
        f'  <meta property="og:image:alt" content="{SOCIAL_IMAGE_ALT}">\n'
        '  <meta property="og:locale" content="en_GB">\n'
        '  <meta property="og:site_name" content="Fluctara">\n'
        '  <meta name="twitter:card" content="summary_large_image">\n'
        f'  <meta name="twitter:title" content="{escape(title, quote=True)}">\n'
        f'  <meta name="twitter:description" content="{escape(description, quote=True)}">\n'
        f'  <meta name="twitter:image" content="{SOCIAL_IMAGE}">\n'
        f'  <meta name="twitter:image:alt" content="{SOCIAL_IMAGE_ALT}">\n'
        f'  <link rel="canonical" href="{escape(canonical, quote=True)}">\n'
        f'  <link rel="alternate" hreflang="en-GB" href="{escape(canonical, quote=True)}">\n'
        f'  <link rel="alternate" hreflang="x-default" href="{escape(canonical, quote=True)}">'
        "\n"
        '  <link rel="alternate" type="application/atom+xml" title="Fluctara Updates" href="'
        f'{ATOM_FEED_URL}">\n'
        f'  <link rel="icon" href="{prefix}assets/favicon.svg" type="image/svg+xml">\n'
        f'  <link rel="stylesheet" href="{prefix}css/main.css">{extra}\n'
        f'  <script src="{prefix}js/main.js" defer></script>{player_script}{deferred_scripts}\n'
        f"{render_block(canonical, title, description, home=canonical == f'{BASE_URL}/')}\n"
        "</head>"
    )


#: The preview player's panel, authored once and used by every page that offers
#: a preview.
#:
#: It was authored only on the landing page, while all fifteen offer pages
#: carried a "Hear the main phase" button. ``preview.js`` returns immediately
#: when the panel is absent, so on every one of those pages the button was inert
#: — present, enabled, and wired to nothing. A control that cannot work is worse
#: than no control, so the panel now travels with the button.
#:
#: ``tests/unit/test_public_offer_content.py`` binds this to the copy in
#: ``index.html``, which is hand-authored and must not drift from it.
PREVIEW_DIALOG = (
    '<dialog id="preview-dialog" class="preview-dialog" aria-labelledby="preview-title">\n'
    '  <div class="preview-head">\n'
    "    <div>\n"
    '      <h2 id="preview-title">Preview</h2>\n'
    '      <p id="preview-meta"></p>\n'
    "    </div>\n"
    '    <button type="button" id="preview-close" class="preview-close" aria-label="Close '
    'preview">&times;</button>\n'
    "  </div>\n"
    '  <audio id="preview-audio" controls preload="none" crossorigin="anonymous"></audio>\n'
    '  <div id="preview-stage" class="preview-stage">\n'
    '    <canvas id="preview-canvas" role="img" aria-label="Live view of the two audio '
    'channels"></canvas>\n'
    '    <button type="button" id="preview-fullscreen" class="preview-full" '
    'aria-pressed="false" aria-label="Full screen"><span '
    'aria-hidden="true">&#9974;</span></button>\n'
    "  </div>\n"
    '  <div class="preview-modes" role="group" aria-label="View">\n'
    '    <button type="button" data-preview-mode="lissajous" '
    'aria-pressed="true">Lissajous</button>\n'
    '    <button type="button" data-preview-mode="oscilloscope" '
    'aria-pressed="false">Oscilloscope</button>\n'
    '    <button type="button" data-preview-mode="spectrum" '
    'aria-pressed="false">Spectrum</button>\n'
    '    <button type="button" data-preview-mode="chladni" '
    'aria-pressed="false">Chladni</button>\n'
    '    <button type="button" data-preview-mode="faraday" '
    'aria-pressed="false">Faraday</button>\n'
    '    <button type="button" data-preview-mode="membrane" '
    'aria-pressed="false">Membrane</button>\n'
    '    <button type="button" data-preview-mode="concentric" '
    'aria-pressed="false">Concentric</button>\n'
    '    <button type="button" data-preview-mode="spiral-right" aria-pressed="false">Spiral '
    "R</button>\n"
    '    <button type="button" data-preview-mode="spiral-left" aria-pressed="false">Spiral '
    "L</button>\n"
    '    <button type="button" data-preview-mode="double-spiral" aria-pressed="false">Double '
    "spiral</button>\n"
    '    <button type="button" data-preview-mode="tunnel" '
    'aria-pressed="false">Tunnel</button>\n'
    '    <button type="button" data-preview-mode="entrainment" '
    'aria-pressed="false">Entrainment</button>\n'
    "  </div>\n"
    '  <div id="preview-arm" class="preview-arm" hidden>\n'
    '    <p id="preview-arm-warning"></p>\n'
    '    <label class="preview-consent" for="preview-consent">\n'
    '      <input type="checkbox" id="preview-consent">\n'
    "      <span>I have read the warning above. I do not have photosensitive epilepsy, or I "
    "accept the risk of continuing.</span>\n"
    "    </label>\n"
    '    <div class="preview-profiles">\n'
    '      <button type="button" data-preview-profile="delta_sleep">Delta &middot; 2 Hz '
    "preview</button>\n"
    '      <button type="button" data-preview-profile="theta_meditation">Theta (6 Hz) '
    "&middot; 1.5 Hz preview</button>\n"
    '      <button type="button" data-preview-profile="safe_mode">Reduced (6 Hz) &middot; '
    "1.5 Hz preview</button>\n"
    '      <button type="button" data-preview-profile="color_therapy">Colour (8 Hz) &middot; '
    "2 Hz preview</button>\n"
    '      <button type="button" data-preview-profile="alpha_relaxation">Alpha (10 Hz) '
    "&middot; 2.5 Hz preview</button>\n"
    '      <button type="button" data-preview-profile="bilateral_hemisync">Bilateral (10 Hz) '
    "&middot; 2.5 Hz preview</button>\n"
    '      <button type="button" data-preview-profile="beta_focus">Beta (14 Hz) &middot; '
    "1.75 Hz preview</button>\n"
    '      <button type="button" data-preview-profile="gamma_genus_40hz">Gamma (40 Hz) '
    "&middot; 2.5 Hz preview</button>\n"
    "    </div>\n"
    "  </div>\n"
    '  <button type="button" id="preview-stop" class="preview-stop" hidden>Stop the '
    "flashing</button>\n"
    '  <div class="preview-schemes" role="group" aria-label="Colour">\n'
    '    <button type="button" data-preview-scheme="brand" aria-pressed="true">Cyan</button>\n'
    '    <button type="button" data-preview-scheme="red" aria-pressed="false">Red</button>\n'
    '    <button type="button" data-preview-scheme="warm" aria-pressed="false">Amber</button>'
    "\n"
    '    <button type="button" data-preview-scheme="green" '
    'aria-pressed="false">Green</button>\n'
    '    <button type="button" data-preview-scheme="purple" '
    'aria-pressed="false">Purple</button>\n'
    '    <button type="button" data-preview-scheme="white" '
    'aria-pressed="false">White</button>\n'
    '    <button type="button" data-preview-scheme="spectrum" '
    'aria-pressed="false">Spectrum</button>\n'
    "  </div>\n"
    '  <p id="preview-kind" class="preview-kind">Drawn from the playing audio.</p>\n'
    '  <p class="preview-note">Explore the sound with audio-driven figures and simulated '
    "plate patterns. These visualisations are not measurements of your hearing. This player "
    "loads only a short preview, never the full paid programme. Start at a low volume.</p>\n"
    "</dialog>"
)


def preview_dialog() -> str:
    """Return the preview player's panel."""

    return PREVIEW_DIALOG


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
    return (
        f"<body{attribute}>{field}\n"
        '<a href="#main-content" class="skip-link">Skip to content</a>\n'
        '<nav class="nav nav-scrolled" aria-label="Main navigation">\n'
        '  <div class="container">\n'
        '    <a href="/" class="nav-brand" aria-label="Fluctara home">Fluctara</a>\n'
        f'    <ul class="nav-links" id="primary-navigation">{items}\n'
        f'      <li><a href="{APP_SESSION_URL}" class="nav-app-link" '
        'data-conversion="open-app">Open App</a></li>\n'
        '      <li><button class="theme-toggle" type="button" aria-label="Switch to light '
        'theme" title="Switch colour theme"><span class="icon-sun" '
        'aria-hidden="true">&#9728;</span><span class="icon-moon" '
        'aria-hidden="true">&#9790;</span></button></li>\n'
        "    </ul>\n"
        '    <button class="hamburger" type="button" aria-label="Open navigation" '
        'aria-expanded="false" '
        'aria-controls="primary-navigation"><span></span><span></span><span></span></button>\n'
        "  </div>\n"
        "</nav>"
    )


def footer(depth: int, canonical: str = "https://fluctara.com/") -> str:
    """Render the public footer with sharing of the exact canonical page URL.

    Parameters
    ----------
    depth : int
        Directory depth used to resolve local scripts and legal documents.
    canonical : str
        Public page URL for copying, native sharing and recipient-free email drafts.

    Returns
    -------
    str
        Shared footer markup and closing document tags.
    """

    prefix = "../" * depth
    email_share = "mailto:?subject=Fluctara&body=" + quote(canonical, safe="")
    columns = "".join(
        f"\n      <div><h3>{heading}</h3>"
        + "".join(f'<a href="{href}">{label}</a>' for href, label in links)
        + "</div>"
        for heading, links in FOOTER_MAP
    )
    return (
        "</main>\n"
        '<footer id="support" class="footer">\n'
        '  <div class="container">\n'
        '    <div class="footer-grid footer-grid-expanded">\n'
        '      <div><h2 class="footer-brand">Fluctara</h2><p>Research-led audio software '
        f"with explicit evidence, safety, and experimental boundaries.</p></div>{columns}\n"
        '      <div><h3>Help and legal</h3><a href="/about/">About</a><a '
        'href="/statistics/">Statistics</a><a href="/faq/">FAQ</a><a '
        f'href="mailto:protoscience@anulum.li">Contact support</a><a href="{prefix}'
        f'accessibility.html">Accessibility</a><a href="{prefix}privacy-policy.html">Privacy '
        f'Policy</a><a href="{prefix}terms.html">Terms of Service</a><a '
        'href="/terms-of-sale/">Terms of sale</a><a '
        'href="/statutory-rights/">Statutory rights</a><a '
        f'href="{WITHDRAWAL_URL}">Withdraw from contract here</a></div>\n'
        "    </div>\n"
        f'    <div class="footer-bottom"><span>Fluctara &middot; {SUPPLIER} &middot; '
        "2026</span><span>English source &middot; German publication pending reviewed "
        "translation</span></div>\n"
        '    <p class="footer-signature"><span>Swiss technology</span> <svg '
        'class="swiss-flag" xmlns="http://www.w3.org/2000/svg" width="14" height="14" '
        'viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path fill="#da291c" d="M0 '
        '0h32v32H0z"/><path fill="#fff" d="M13 6h6v7h7v6h-7v7h-6v-7H6v-6h7z"/></svg> '
        "<span>Engineered in Switzerland</span></p>\n"
        f'    <div class="footer-share" data-share-url="{escape(canonical, quote=True)}">\n'
        "      <span>Recommend Fluctara</span>\n"
        '      <button type="button" data-share-native hidden>Share</button>\n'
        '      <button type="button" data-share-copy hidden>Copy link</button>\n'
        f'      <a href="{escape(email_share, quote=True)}">Email a link</a>\n'
        '      <input type="text" aria-label="Link to share" value="'
        f'{escape(canonical, quote=True)}" readonly hidden>\n'
        '      <span role="status" aria-live="polite"></span>\n'
        "    </div>\n"
        "  </div>\n"
        "</footer>\n"
        f'<script src="{prefix}js/share.js" defer></script>\n'
        "</body>\n"
        "</html>\n"
    )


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
