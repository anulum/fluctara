# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — App-first public landing contract tests

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from tools.public_site_gate import BYTE_BUDGETS, SiteParser, validate, validate_landing

ROOT = Path(__file__).parents[2]
SITE = ROOT / "docs/site"
LANDING = SITE / "index.html"
LANDING_CSS = SITE / "css/landing.css"
APP_SESSION = "https://app.fluctara.com/session"


def parse_landing() -> tuple[str, SiteParser]:
    html = LANDING.read_text(encoding="utf-8")
    parser = SiteParser()
    parser.feed(html)
    return html, parser


def validate_landing_html(
    html: str,
    *,
    main_css: str | None = None,
    landing_css: str | None = None,
) -> list[str]:
    parser = SiteParser()
    parser.feed(html)
    return validate_landing(
        parser,
        html,
        main_css or (SITE / "css/main.css").read_text(encoding="utf-8"),
        landing_css or LANDING_CSS.read_text(encoding="utf-8"),
        (SITE / "js/boot.js").read_text(encoding="utf-8"),
        (SITE / "js/main.js").read_text(encoding="utf-8"),
    )


def test_landing_is_app_first_with_supplementary_prebuilt_access() -> None:
    html, parser = parse_landing()

    assert parser.primary_actions[0] == (APP_SESSION, "open-app")
    assert [
        (href, attributes["data-conversion"])
        for href, attributes in parser.links
        if "app-primary-action" in attributes.get("class", "").split()
    ] == [(APP_SESSION, "open-app"), (APP_SESSION, "open-app")]
    assert html.index('id="application"') < html.index('id="prebuilt-programmes"')
    assert "The main product" in html
    assert "Supplementary access" in html
    assert 'data-conversion="explore-programmes"' in html
    assert "optional app" not in html.lower()


def test_landing_preserves_exact_catalogue_authority_markers() -> None:
    html, _ = parse_landing()

    assert html.count("<!-- catalogue-feature:start -->") == 1
    assert html.count("<!-- catalogue-feature:end -->") == 1
    assert html.count("<!-- catalogue-cta:start -->") == 1
    assert html.count("<!-- catalogue-cta:end -->") == 1
    assert html.index('id="prebuilt-programmes"') < html.index("<!-- catalogue-feature:start -->")
    assert html.index("<!-- catalogue-feature:end -->") < html.index('id="release-standard"')
    assert '<div id="release-standard" class="prebuilt-standard' in html


def test_landing_visual_identity_is_sinusoidal_without_violet_design_tokens() -> None:
    html, parser = parse_landing()
    css = LANDING_CSS.read_text(encoding="utf-8").lower()
    main_css = (SITE / "css/main.css").read_text(encoding="utf-8").lower()

    # The sinusoidal field is the shared `site-canvas` now: it moved out of
    # the welcome gate and behind the whole document, which is what put the
    # same waves on every page instead of only this one.
    assert {"site-canvas", "demo-canvas", "signal-showcase"} <= set(parser.ids)
    # The three visual studies moved to their own page when the root became a
    # welcome gate. The identity claim belongs wherever the studies are, so it
    # is asserted there rather than quietly dropped.
    visual = (SITE / "visual/index.html").read_text(encoding="utf-8").lower()
    assert "layered sinusoidal phase geometry" in visual
    assert "simulated radial cymatics study" in visual
    assert "static visual-stimulus protocol frame" in visual
    assert "violet" not in css
    assert "#7c3aed" not in css
    assert "#6d28d9" not in css
    assert "--accent-purple" not in css
    assert "--accent-purple" not in main_css
    # The palette moved to main.css so one set of tokens serves every page; the
    # landing stylesheet keeps only the tokens that are its own.
    assert "--accent-secondary" in main_css
    stray = sorted(
        set(re.findall(r"--[a-z0-9-]+(?=:\s*(?:#|rgba?\())", css))
        - {token for token in re.findall(r"--landing-[a-z0-9-]+", css)}
    )
    assert stray == [], f"landing.css must not redefine palette tokens: {stray}"
    assert "--accent-secondary" in main_css
    assert "co1-" not in html.lower()
    assert "co1-" not in css


def test_landing_keeps_accessibility_and_evidence_boundaries() -> None:
    html, parser = parse_landing()

    assert parser.h1_count == 1
    assert {"main-content", "safety", "research-and-experimental"} <= set(parser.ids)
    assert "prefers-reduced-motion: reduce" in LANDING_CSS.read_text(encoding="utf-8")
    assert "forced-colors: active" in LANDING_CSS.read_text(encoding="utf-8")
    assert '<canvas id="demo-canvas" role="img" aria-label=' in html
    assert "not a medical device" in html.lower()
    assert "not eeg input" in html.lower()
    assert "neither lane automatically becomes an available product" in html.lower()


def test_landing_surfaces_visual_player_sensor_lab_and_plans_overview() -> None:
    """Landing exposes hero preview, visual-player/Lab sensor cards, previews, and plan grid."""
    html, _ = parse_landing()

    assert 'class="gate-signals"' in html
    assert "No account needed for the preview" in html
    assert html.index("Hear a 30-second preview") < html.index("Open app &middot; sign in")
    assert html.index('id="preview-audio"') < html.index('id="preview-stage"')
    assert "Twelve-view signal and cymatics player" in html
    assert "Sensor-ready biofeedback (Lab)" in html
    assert 'class="plans-overview' in html
    assert "9.99 CHF / mo" in html
    assert "19.99 CHF / mo" in html
    assert html.count("catalogue-card-preview") == 3
    evidence_index = (SITE / "evidence/index.html").read_text(encoding="utf-8")
    assert '<time datetime="2027-02-28T00:00:00+00:00">28 Feb 2027</time>' in evidence_index


def test_public_copy_keeps_visual_modes_lab_sensors_and_billing_honest() -> None:
    """Landing and FAQ match preview.js mode labels, Lab/Premium sensor gating, and CHF framing."""
    landing = (SITE / "index.html").read_text(encoding="utf-8").lower()
    faq = (SITE / "faq/index.html").read_text(encoding="utf-8").lower()
    pricing = (SITE / "pricing/index.html").read_text(encoding="utf-8").lower()

    developers = (SITE / "developers/index.html").read_text(encoding="utf-8").lower()

    for page in (landing, faq):
        assert "computed directly from the signal" not in page
        assert "driven directly by the signal" not in page
        assert "free tier forever" not in page
        assert "and hrv resonance breath pacing are available as experimental lab" not in page
        assert "lissajous, oscilloscope, spectrum" in page
        assert "computed plate" in page
        assert "flashing visual-entrainment" in page
        assert "experimental (lab, premium)" in page
        assert "paced breathing" in page
        assert "available to every tier" in page

    assert "paced breathing available to every tier" in developers
    assert "0x2a37) and hrv resonance pacing" not in developers

    for page in (landing, faq, pricing):
        assert "billed in chf" not in page
        assert "free forever" not in page


def test_landing_and_topic_pages_surface_audience_lanes_visual_bridge_and_cli() -> None:
    """Landing exposes merged capability deep links and 14 Hz bridge; topics match preview/cli."""
    html, _ = parse_landing()

    intro_match = re.search(
        r'<div class="intro-grid fade-in">(.*?)</div>\s*<div class="intro-measure',
        html,
        flags=re.S,
    )
    assert intro_match is not None
    cards = re.findall(r"<article>(.*?)</article>", intro_match.group(1), flags=re.S)
    assert [re.findall(r'<a class="text-link" href="([^"]+)"', card) for card in cards] == [
        ["/programmes/"],
        ["/sessions/"],
        ["/technology/"],
        ["/visual/"],
        ["/sensory/"],
        ["/evidence-architecture/"],
    ]
    assert 'href="/explore/"' in html
    assert 'class="coherence-bridge' in html
    assert "deep-focus-and-flow-state-main-30s.mp3" in html
    assert "Open 14 Hz audio &amp; visual player" in html

    visual = (SITE / "visual/index.html").read_text(encoding="utf-8")
    assert "The twelve-view browser preview player" in visual
    assert "Audio-derived views (3)" in visual
    assert "Computed plate and pattern figures (8)" in visual
    assert "Visual entrainment stimulus (1, opt-in)" in visual
    assert (
        "five screened fields (Faraday, membrane, right spiral, left spiral, double spiral)"
        in visual
    )

    developers = (SITE / "developers/index.html").read_text(encoding="utf-8")
    assert "Command-line entry points" in developers
    for cmd in (
        "fluctara serve",
        "fluctara generate",
        "fluctara calibrate",
        "fluctara conformance and edge-sync",
        "fluctara ops",
    ):
        assert cmd in developers
    assert "seeded synthetic baseline EEG band-power check" in developers

    sessions = (SITE / "sessions/index.html").read_text(encoding="utf-8")
    assert "Feature and hardware readiness" in sessions
    for label in ("Available", "Preview", "Lab", "Unavailable"):
        assert f"<dt>{label}</dt>" in sessions
    assert "Paced breathing" in sessions
    assert "Bluetooth LE heart-rate (0x2A37)" in sessions
    assert "Wearable provider OAuth sync" in sessions
    assert "3D spatial audio" in sessions
    assert "clinical validation (outcome tracking and real-world-evidence reporting)" in sessions

    pricing = (SITE / "pricing/index.html").read_text(encoding="utf-8")
    assert "three device integrations (Lab)" in pricing
    assert "unlimited device integrations (Lab)" in pricing
    assert "3 device integrations (Lab)" in html
    assert "unlimited device integrations (Lab)" in html

    about = (SITE / "about/index.html").read_text(encoding="utf-8")
    assert "Staying informed" in about
    assert 'href="/feed.xml"' in about

    a11y = (SITE / "accessibility.html").read_text(encoding="utf-8")
    assert "We avoid intentional strobe effects." not in a11y
    assert "optional visual-entrainment view in the preview player is off by default" in a11y


def test_complete_public_site_passes_app_first_gate() -> None:
    assert validate(SITE) == []


def test_main_stylesheet_contains_only_site_referenced_class_selectors() -> None:
    css = (SITE / "css/main.css").read_text(encoding="utf-8")
    css_without_comments = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    defined_classes = set(re.findall(r"(?<![\w-])\.([A-Za-z_][\w-]*)", css_without_comments))
    html_classes: set[str] = set()
    javascript = "\n".join(path.read_text(encoding="utf-8") for path in SITE.rglob("*.js"))
    for path in SITE.rglob("*.html"):
        html = path.read_text(encoding="utf-8")
        html_classes.update(
            token
            for attribute in re.findall(r'\bclass\s*=\s*["\']([^"\']*)["\']', html)
            for token in attribute.split()
        )

    unreferenced = sorted(
        name
        for name in defined_classes
        if name not in html_classes
        and not re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", javascript)
    )

    assert unreferenced == []
    assert len(css.encode("utf-8")) <= BYTE_BUDGETS["css/main.css"] == 40_000


def test_complete_public_site_requires_dedicated_landing_stylesheet(tmp_path: Path) -> None:
    fixture = tmp_path / "site"
    shutil.copytree(SITE, fixture)
    (fixture / "css/landing.css").unlink()

    errors = validate(fixture)

    assert any("missing required file" in error and "landing.css" in error for error in errors)


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (
            lambda html: html.replace(
                "btn btn-outline app-primary-action",
                "btn btn-outline",
                1,
            ),
            "first primary CTA must open the Fluctara app",
        ),
        (
            lambda html: html.replace(APP_SESSION, "https://example.invalid/session"),
            "app primary CTAs must target the exact session surface",
        ),
        (
            lambda html: html.replace('data-conversion="open-app"', ""),
            "app primary CTAs must target the exact session surface",
        ),
        (
            lambda html: html.replace("programme-updates", "catalogue-unknown").replace(
                "explore-programmes", "catalogue-unknown"
            ),
            "supplementary catalogue CTAs must explore approved programmes",
        ),
        (
            lambda html: html.replace("The main product", "Product"),
            "app-first product hierarchy is missing",
        ),
        (
            lambda html: html.replace(
                "The main product",
                "The main product — optional app",
            ),
            "superseded optional-app hierarchy remains",
        ),
        (
            lambda html: html.replace('href="css/landing.css"', 'href="css/missing.css"'),
            "dedicated landing stylesheet is missing",
        ),
        (
            lambda html: html.replace('id="site-canvas"', 'id="missing-canvas"'),
            "sinusoidal visual identity is incomplete",
        ),
        (
            lambda html: html.replace(' role="img"', "", 1),
            "oscillator canvas image semantics are incomplete",
        ),
        (
            lambda html: html.replace(
                '<div id="release-standard"',
                "<div",
            ).replace(
                '<span id="programmes-and-app" class="legacy-anchor" aria-hidden="true"></span>',
                '<span id="programmes-and-app" class="legacy-anchor" '
                'aria-hidden="true"></span><span id="release-standard" '
                'class="legacy-anchor" aria-hidden="true"></span>',
            ),
            "release-standard anchor must identify the standard strip",
        ),
        (
            lambda html: html.replace(
                "Neither lane automatically becomes an available product",
                "No automatic product transition occurs",
            ),
            "experimental conversion boundary is missing",
        ),
    ],
)
def test_app_first_gate_rejects_regressions(mutate: Callable[[str], str], expected: str) -> None:
    """Every negative control must change the live landing before testing its refusal."""
    html = LANDING.read_text(encoding="utf-8")
    mutated = mutate(html)
    assert mutated != html
    errors = validate_landing_html(mutated)

    assert any(expected in error for error in errors)


@pytest.mark.parametrize(
    ("main_css_mutation", "landing_css_mutation", "expected"),
    [
        (
            lambda css: css.replace("--accent-secondary", "--accent-purple", 1),
            lambda css: css,
            "stale colour-specific accent token remains",
        ),
        (
            lambda css: css,
            lambda css: css + "\nbody.landing-page { --accent-purple: #7c3aed; }\n",
            "stale colour-specific accent token remains",
        ),
        (
            lambda css: css.replace("--accent-secondary", "--accent-tertiary"),
            lambda css: css,
            "semantic secondary accent token is missing",
        ),
        # The palette lives in main.css alone. A second definition in the landing
        # stylesheet is what let the front page and every other page drift into
        # different grounds while both looked deliberate, so it is refused.
        (
            lambda css: css,
            lambda css: css + "\nbody.landing-page { --bg-primary: #123456; }\n",
            "palette tokens must live in main.css only",
        ),
        (
            lambda css: css,
            lambda css: css + "\nbody.landing-page { --text-primary: rgb(1, 2, 3); }\n",
            "palette tokens must live in main.css only",
        ),
    ],
)
def test_landing_gate_rejects_stale_or_missing_semantic_tokens(
    main_css_mutation: Callable[[str], str],
    landing_css_mutation: Callable[[str], str],
    expected: str,
) -> None:
    html = LANDING.read_text(encoding="utf-8")
    main_css = main_css_mutation((SITE / "css/main.css").read_text(encoding="utf-8"))
    landing_css = landing_css_mutation(LANDING_CSS.read_text(encoding="utf-8"))

    errors = validate_landing_html(html, main_css=main_css, landing_css=landing_css)

    assert any(expected in error for error in errors)


def test_evidence_surface_switcher_and_reduced_motion_scroll() -> None:
    """Guard the reduced-motion scroll override and verify the reciprocal Evidence switcher."""
    from datetime import UTC, datetime

    from tools.public_evidence_site import load_json, render_index, validate_inputs
    from tools.public_topic_content import TOPIC_PAGES
    from tools.public_topic_site import render as render_topic

    main_css = (SITE / "css/main.css").read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in main_css
    assert "scroll-behavior: auto" in main_css
    assert len(main_css.encode("utf-8")) <= BYTE_BUDGETS["css/main.css"]

    arch_page = next(p for p in TOPIC_PAGES if p.slug == "evidence-architecture")
    safety_page = next(p for p in TOPIC_PAGES if p.slug == "safety")
    arch_html = render_topic(arch_page)
    assert "evidence-surface-switch" in arch_html
    assert (
        '<a href="/evidence-architecture/" aria-current="page">'
        "Methodology &amp; three layers</a>"
        '<a href="/evidence/">Evidence Lens — reviewed records</a>'
    ) in arch_html
    assert arch_html == (SITE / "evidence-architecture/index.html").read_text(encoding="utf-8")
    assert "evidence-surface-switch" not in render_topic(safety_page)

    pub = load_json(SITE / "data/public_evidence.json")
    inputs = validate_inputs(pub, datetime(2026, 12, 4, tzinfo=UTC))
    lens_html = render_index(inputs)
    assert "evidence-surface-switch" in lens_html
    assert (
        '<a href="/evidence-architecture/">Methodology &amp; three layers</a>'
        '<a href="/evidence/" aria-current="page">Evidence Lens — reviewed records</a>'
    ) in lens_html
    assert lens_html == (SITE / "evidence/index.html").read_text(encoding="utf-8")
