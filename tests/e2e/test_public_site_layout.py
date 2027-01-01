# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public page layout browser regressions
"""Measure the actual static site's shared navigation, spacing and reflow."""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import Error, Page, Route

SITE = Path(__file__).resolve().parents[2] / "docs/site"
EVIDENCE = (
    "/evidence/binaural-beats-cognitive-outcomes/",
    "/evidence/binaural-beats-procedural-anxiety/",
)


@pytest.fixture(scope="module")
def public_site_url() -> Iterator[str]:
    """Serve repository HTML and assets on an ephemeral loopback port."""
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(SITE))
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
        assert not thread.is_alive()


@pytest.fixture(scope="module")
def public_page() -> Iterator[Page]:
    """Reuse one Chromium page; the browser CI job rejects optional-extra skips."""
    api = pytest.importorskip("playwright.sync_api", reason="requires the e2e extra")
    with api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--mute-audio"])
        try:
            yield browser.new_page(reduced_motion="reduce")
        finally:
            browser.close()


@pytest.mark.parametrize("width", [320, 390, 768, 900, 1080, 1280])
def test_navigation_matches_home_across_page_families(
    public_page: Page, public_site_url: str, width: int
) -> None:
    """Keep link metrics and menu controls stable across public navigation."""
    public_page.set_viewport_size({"width": width, "height": 900})
    baseline = None
    for route in (
        "/",
        "/programmes/",
        "/programmes/instant-calm/",
        "/technology/",
        "/pricing/",
        "/licence/",
        *EVIDENCE,
    ):
        response = public_page.goto(public_site_url + route)
        assert response is not None and response.status == 200
        if width <= 768:
            public_page.get_by_role("button", name="Open navigation", exact=True).click()
        metrics = public_page.locator(".nav").evaluate(
            """nav => ({
                height: nav.getBoundingClientRect().height,
                links: [...nav.querySelectorAll('.nav-links a')].map(link => {
                    const s = getComputedStyle(link);
                    return [s.fontSize, s.letterSpacing, s.padding, s.borderRadius,
                            link.getBoundingClientRect().height];
                }),
                padding: getComputedStyle(nav.querySelector('.container')).paddingInline,
                gap: getComputedStyle(nav.querySelector('.nav-links')).gap
            })"""
        )
        if baseline is None:
            baseline = metrics
        assert metrics == baseline, route
        assert metrics["height"] == 64
        assert all(link[-1] >= 44 for link in metrics["links"])
        assert public_page.evaluate("document.documentElement.scrollWidth") <= width
        assert public_page.locator(".footer").evaluate(
            "e => getComputedStyle(e).position !== 'static' && "
            "Number(getComputedStyle(e).zIndex) > "
            "Number(getComputedStyle(document.querySelector('#site-canvas')).zIndex)"
        )
        if width <= 768:
            public_page.keyboard.press("Escape")
            button = public_page.get_by_role("button", name="Open navigation", exact=True)
            assert button.get_attribute("aria-expanded") == "false"
            assert button.evaluate("button => document.activeElement === button")


def test_sensory_compatibility_on_a_phone(public_page: Page, public_site_url: str) -> None:
    """Keep column headings with their data as the reader scrolls the comparison by keyboard."""
    public_page.set_viewport_size({"width": 320, "height": 800})
    public_page.goto(f"{public_site_url}/sensory/")
    public_page.locator('#sensory-jump-bar a[href="#compatibility"]').click()
    label = public_page.locator("#compat-heading").inner_text()
    region = public_page.get_by_role("group", name=label, exact=True)
    assert region.get_by_role("columnheader").count() == 6
    assert region.evaluate(
        """box => {
            const table = box.querySelector("table");
            const header = table.tHead.getBoundingClientRect();
            const data = table.tBodies[0].getBoundingClientRect();
            return header.width > box.clientWidth && header.width === data.width &&
                header.left === data.left && header.bottom <= data.top + 1;
        }"""
    )
    assert region.evaluate("box => box.tabIndex === 0")
    region.focus()
    public_page.keyboard.press("ArrowRight")
    public_page.wait_for_function("() => document.activeElement.scrollLeft > 0")
    assert region.evaluate("box => box.scrollLeft > 0")
    assert public_page.evaluate("() => document.documentElement.scrollWidth === innerWidth")


def _edition_labels(page: Page, base: str, language: str) -> dict[str, str]:
    """Use the edition stylesheet and load the catalogue for the public page under test."""
    page.add_style_tag(url=f"{base}/css/editions.css")
    page.evaluate("lang => { document.documentElement.lang = lang; }", language)
    table = SITE.parents[1] / "operations" / "locales" / f"{language}.json"
    labels: dict[str, str] = json.loads(table.read_bytes())
    return labels


def _resize_edition(page: Page, width: int) -> None:
    """Wait for the requested viewport and font metrics before measuring or clicking."""
    page.set_viewport_size({"width": width, "height": 900})
    page.wait_for_function("w => innerWidth === w && innerHeight === 900", arg=width)
    page.evaluate("() => document.fonts.ready")
    page.evaluate(
        "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )


@pytest.mark.parametrize("language", ["de", "sk", "fr", "it", "cs", "pl", "ru", "zh-Hans", "ja"])
def test_navigation_fits_translated_labels(
    public_page: Page, public_site_url: str, language: str
) -> None:
    """Measure the shared header with each catalogue's labels and the app language note."""
    public_page.goto(f"{public_site_url}/human-holonomic-atlas/")
    translations = _edition_labels(public_page, public_site_url, language)
    links = public_page.locator(".nav-links a")
    labels = [translations[text] for text in links.all_text_contents()]
    assert len(labels) == 9
    # The app link also carries the destination language in every non-English edition.
    links.evaluate_all(
        """(links, labels) => links.forEach((link, i) => {
            const note = link.matches('.nav-app-link') ? ' (English)' : '';
            link.textContent = labels[i] + note;
        })""",
        labels,
    )

    for width in (769, 900, 1080, 1081, 1199, 1200, 1280):
        _resize_edition(public_page, width)
        assert public_page.locator(".nav").evaluate(
            """nav => {
                const bar = nav.getBoundingClientRect();
                const items = nav.querySelectorAll('.nav-brand, .nav-links a, .nav-links button');
                const boxes = [...items].map(item => item.getBoundingClientRect());
                return items.length === 11 && boxes.every((box, i) =>
                    box.height >= 44 && box.top >= bar.top + 4 && box.bottom + 4 <= bar.bottom &&
                    box.left >= 0 && box.right <= innerWidth &&
                    items[i].contains(document.elementFromPoint(
                        box.left + box.width / 2, box.top + box.height / 2
                    )) && boxes.slice(0, i).every(other =>
                        box.left >= other.right + 4 || box.right + 4 <= other.left ||
                        box.top >= other.bottom + 4 || box.bottom + 4 <= other.top
                    )
                );
            }"""
        ), (language, width)
    for width in (769, 1280):
        _resize_edition(public_page, width)
        public_page.locator('a[href="#human"]').click()
        top = public_page.locator("#human").evaluate("el => el.getBoundingClientRect().top")
        edge = public_page.locator(".nav").evaluate("el => el.getBoundingClientRect().bottom")
        assert abs(top - edge) <= 1, (language, width, top, edge)


@pytest.mark.parametrize("language", ["ja", "zh-Hans"])
def test_translated_heading_wraps_with_effects(
    public_page: Page, public_site_url: str, language: str
) -> None:
    """Run the real letter effect on a translated line without spaces."""
    public_page.goto(f"{public_site_url}/")
    translations = _edition_labels(public_page, public_site_url, language)
    label = translations["acts on it, and closes a loop."]
    heading = public_page.locator("#sensory-map h2")
    heading.evaluate(
        """(node, label) => {
            const fresh = node.cloneNode(false);
            fresh.textContent = label;
            node.replaceWith(fresh);
        }""",
        label,
    )
    public_page.add_script_tag(url=f"{public_site_url}/js/fx.js")
    assert heading.locator(".sr-only").text_content() == label
    assert heading.locator(".fx-vis").text_content() == label
    for width in (320, 390, 769, 1280):
        _resize_edition(public_page, width)
        assert heading.evaluate(
            """h => {
                const box = h.getBoundingClientRect();
                const chars = [...h.querySelectorAll('.fx-ch')];
                if (box.left < -1 || box.right > innerWidth + 1) return false;
                return chars.length > 0 && chars.every(c => {
                    const r = c.getBoundingClientRect();
                    return r.width > 0 && r.left >= box.left - 1 && r.right <= box.right + 1;
                });
            }"""
        ), (language, width)


@pytest.mark.parametrize("language", ["de", "ru"])
def test_translated_atlas_names_fit_their_columns(
    public_page: Page, public_site_url: str, language: str
) -> None:
    """Keep the structure name and its icon inside the same column."""
    public_page.goto(f"{public_site_url}/human-holonomic-atlas/")
    translations = _edition_labels(public_page, public_site_url, language)
    links = public_page.locator(".atlas-start li a")
    names = [translations[text] for text in links.all_text_contents()]
    assert links.locator("svg").count() == len(names) == 39
    links.evaluate_all(
        "(links, names) => links.forEach((a, i) => { a.lastChild.textContent = names[i]; })", names
    )
    assert links.all_text_contents() == names
    _resize_edition(public_page, 769)
    assert links.evaluate_all(
        """links => links.every(a => a.getBoundingClientRect().right <=
            a.parentElement.getBoundingClientRect().right + 1)"""
    )


@pytest.mark.parametrize(
    ("language", "route", "labels"),
    [
        ("cs", "human-holonomic-atlas/interior.html", "#metric option"),
        ("pl", "human-holonomic-atlas/interior.html", "#metric option"),
        ("ru", "human-holonomic-atlas/interior.html", "#metric option"),
        ("sk", "human-holonomic-atlas/interior.html", "#metric option"),
        ("de", "statistics/", ".statistics-metric dt"),
        ("ru", "statistics/", ".statistics-metric dt"),
    ],
)
def test_translated_controls_fit_a_narrow_viewport(
    public_page: Page, public_site_url: str, language: str, route: str, labels: str
) -> None:
    """Keep units visible in the native profile selector and wrap statistic names at 320 px."""
    browser = public_page.context.browser
    assert browser is not None
    page = browser.new_page(viewport={"width": 320, "height": 800})
    try:
        # Load the Atlas example but keep the statistics reader offline.
        page.route("https://**", lambda request: request.abort())
        page.goto(f"{public_site_url}/{route}")
        translations = _edition_labels(page, public_site_url, language)
        items = page.locator(labels)
        names = [translations[text] for text in items.all_text_contents()]
        assert names
        items.evaluate_all(
            "(items, names) => items.forEach((el, i) => { el.textContent = names[i]; })", names
        )
        assert items.all_text_contents() == names
        assert page.evaluate("document.documentElement.scrollWidth") <= 320
        if route == "statistics/":
            assert items.evaluate_all(
                "terms => terms.every(t => t.clientWidth > 0 && t.scrollWidth <= t.clientWidth)"
            )
        else:
            # A select can fit its column while clipping the active option.
            assert page.locator("#metric").evaluate(
                """select => {
                    const width = select.offsetWidth;
                    select.style.maxWidth = 'none';
                    return width > 0 && select.offsetWidth <= width;
                }"""
            ), (language, names)
    finally:
        page.close()


def test_atlas_validation_command_wraps_when_expanded(
    public_page: Page, public_site_url: str
) -> None:
    """Opening the instructions must keep the full script name readable on a small phone."""
    public_page.set_viewport_size({"width": 320, "height": 800})
    public_page.goto(f"{public_site_url}/human-holonomic-atlas/validation.html")
    details = public_page.locator("details").filter(has_text="scripts/validate_sensory_motion.py")
    details.locator("summary").click()
    command = details.locator("code").filter(has_text="scripts/validate_sensory_motion.py")
    assert command.is_visible()
    assert command.text_content() == "scripts/validate_sensory_motion.py"
    for width in (320, 360, 390):
        public_page.set_viewport_size({"width": width, "height": 800})
        assert command.evaluate(
            """code => {
                const box = code.parentElement.getBoundingClientRect();
                return Array.from(code.getClientRects()).every(r =>
                    r.left >= box.left - 1 && r.right <= box.right + 1);
            }"""
        )
        assert public_page.evaluate("document.documentElement.scrollWidth") <= width


@pytest.mark.parametrize("width", [320, 390, 768, 1280])
def test_programme_spacing_and_evidence_reflow(
    public_page: Page, public_site_url: str, width: int
) -> None:
    """Separate explanatory text from cards and preserve evidence at narrow widths."""
    public_page.set_viewport_size({"width": width, "height": 900})
    public_page.goto(public_site_url + "/programmes/")
    gap = public_page.locator(".offer-grid").evaluate(
        "e => e.nextElementSibling.getBoundingClientRect().top - e.getBoundingClientRect().bottom"
    )
    assert 24 <= gap <= 40
    public_page.goto(public_site_url + "/programmes/instant-calm/")
    paragraphs = public_page.locator(".route-main > section.container > p + p")
    assert paragraphs.count() >= 2
    for paragraph in paragraphs.all():
        gap = paragraph.evaluate(
            "e => e.getBoundingClientRect().top - "
            "e.previousElementSibling.getBoundingClientRect().bottom"
        )
        assert gap >= 16
    table = public_page.locator(".phase-table-scroll")
    assert table.evaluate("e => getComputedStyle(e).overflowX") == "auto"
    for route in EVIDENCE:
        public_page.goto(public_site_url + route)
        assert public_page.evaluate("document.documentElement.scrollWidth") <= width
        assert public_page.locator(".evidence-record-content").is_visible()


def test_shared_navigation_remains_available_without_javascript(
    public_page: Page, public_site_url: str
) -> None:
    """Keep the mobile fallback visible rather than hiding the only navigation."""
    browser = public_page.context.browser
    assert browser is not None
    context = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 900})
    try:
        page = context.new_page()
        for route in ("/", "/programmes/"):
            page.goto(public_site_url + route)
            assert page.locator(".nav-links").is_visible()
            assert page.locator(".nav-links a").first.is_visible()
            assert page.evaluate("document.documentElement.scrollWidth") <= 390
    finally:
        context.close()


@pytest.mark.parametrize(
    ("path", "trigger_name", "width", "height"),
    [
        ("/programmes/", "Play the interactive demo", 390, 844),
        ("/programmes/", "Play the interactive demo", 1280, 900),
        ("/", "Hear a 30-second preview", 320, 740),
    ],
)
def test_public_preview_plays_visualises_and_closes(
    public_origin_page: Page, path: str, trigger_name: str, width: int, height: int
) -> None:
    """Play the sample from each public entry point with the audio controls in reach."""
    public_page = public_origin_page
    public_page.set_viewport_size({"width": width, "height": height})
    public_page.goto("https://fluctara.com" + path)
    audio = public_page.locator("#preview-audio")
    assert audio.get_attribute("src") is None
    assert audio.evaluate("e => e.paused")
    trigger = public_page.get_by_role("button", name=trigger_name, exact=True)
    assert trigger.is_visible()
    trigger.click()
    public_page.wait_for_function(
        """() => {
            const a = document.getElementById('preview-audio');
            return a.readyState >= 3 && a.currentTime > 0.1 && !a.paused;
        }""",
        timeout=120_000,
    )
    assert audio.evaluate("e => e.error") is None
    bounds = audio.bounding_box()
    assert bounds is not None
    assert 0 <= bounds["y"] < bounds["y"] + bounds["height"] <= public_page.evaluate("innerHeight")
    canvas = public_page.locator("#preview-canvas")
    assert canvas.is_visible()
    assert canvas.evaluate("e => e.width > 0 && e.height > 0")
    public_page.wait_for_function(
        """() => {
            const c = document.getElementById('preview-canvas');
            const data = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
            let lit = 0;
            for (let i = 1; i < data.length; i += 4) if (data[i] > 100) lit++;
            return lit > 100;
        }""",
        timeout=120_000,
    )
    spectrum = public_page.get_by_role("group", name="View", exact=True).get_by_role(
        "button", name="Spectrum", exact=True
    )
    spectrum.click()
    assert spectrum.get_attribute("aria-pressed") == "true"
    assert public_page.locator("#preview-dialog").evaluate("e => e.scrollWidth <= e.clientWidth")
    public_page.keyboard.press("Escape")
    assert not public_page.locator("#preview-dialog").is_visible()
    assert audio.evaluate("e => e.paused")
    assert audio.get_attribute("src") is None
    assert trigger.evaluate("e => document.activeElement === e")


def test_public_preview_rechecks_motion_before_a_profile_is_chosen(
    public_origin_page: Page,
) -> None:
    """Changing motion preference refreshes the warning and clears earlier consent."""
    page = public_origin_page
    page.emulate_media(reduced_motion="reduce")
    page.goto("https://fluctara.com/")
    page.get_by_role("button", name="Hear a 30-second preview", exact=True).click()
    page.locator("[data-preview-mode=entrainment]").click()
    consent = page.locator("#preview-consent")
    warning = page.locator("#preview-arm-warning")
    enabled = page.locator("[data-preview-profile]:enabled")
    try:
        assert "reduced motion" in warning.inner_text()
        assert consent.is_disabled() and enabled.count() == 0
        page.emulate_media(reduced_motion="no-preference")
        page.wait_for_function("() => !document.querySelector('#preview-consent').disabled")
        assert "Pulsing light" in warning.inner_text()
        assert not consent.is_checked() and enabled.count() == 0
        consent.check()
        assert enabled.count() == 8
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_function("() => document.querySelector('#preview-consent').disabled")
        assert "reduced motion" in warning.inner_text()
        assert not consent.is_checked() and enabled.count() == 0
        assert not page.locator("#preview-stop").is_visible()
    finally:
        page.emulate_media(reduced_motion="reduce")
        page.keyboard.press("Escape")


@pytest.fixture
def public_origin_page(
    public_page: Page, public_site_url: str, public_preview_url: str
) -> Iterator[Page]:
    """Serve actual local site and source-built media under their published origins.

    The production preview builder renders, encodes and measures the published
    offer's main phase. Its real HTTP server supplies the permitted origin for
    the browser's Web Audio analyser. Hosted media availability and deployed CORS
    remain separate operational checks; this journey needs no production server.
    """

    def local_site(route: Route) -> None:
        path = route.request.url.removeprefix("https://fluctara.com")
        route.fulfill(response=route.fetch(url=public_site_url + path))

    def local_preview(route: Route) -> None:
        route.fulfill(response=route.fetch(url=public_preview_url + "/instant-calm-main-30s.mp3"))

    public_page.route("https://fluctara.com/**", local_site)
    preview = "https://app.fluctara.com/media/preview/instant-calm-main-30s.mp3"
    public_page.route(preview, local_preview)
    try:
        yield public_page
    finally:
        public_page.unroute(preview, local_preview)
        public_page.unroute("https://fluctara.com/**", local_site)


@pytest.fixture(scope="module")
def public_preview_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Build and serve the actual measured offer excerpt without publishing bytes."""
    from tools.build_offer_previews import build, load_offers, main_phase_excerpt

    directory = tmp_path_factory.mktemp("public-offer-preview")
    offer = next(offer for offer in load_offers() if offer["slug"] == "instant-calm")
    manifest = json.loads(
        (SITE.parents[1] / "operations/catalogue/offer_previews.json").read_text()
    )
    published = next(row for row in manifest["previews"] if row["slug"] == "instant-calm")
    measured = build(main_phase_excerpt(offer), offer, destination_dir=directory)
    assert measured["build_sha256"] == published["build_sha256"]
    assert abs(measured["measured_beat_hz"] - published["beat_hz"]) <= 0.01
    assert measured["decoded_peak"] <= 0.99

    class MediaHandler(SimpleHTTPRequestHandler):
        """Serve the actual preview with the public player's cross-origin policy."""

        def end_headers(self) -> None:
            """Permit the published site to analyse the actual decoded media."""
            self.send_header("Access-Control-Allow-Origin", "https://fluctara.com")
            super().end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(MediaHandler, directory=str(directory)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
        assert not thread.is_alive()


def test_landing_display_typography_height_and_explore_hub_layout(
    public_page: Page, public_site_url: str
) -> None:
    """Verify Audiowide headings, trimmed landing height, and 5-category /explore/ hub."""
    browser = public_page.context.browser
    assert browser is not None

    ctx = browser.new_context(
        viewport={"width": 1440, "height": 900}, reduced_motion="no-preference"
    )
    try:
        page = ctx.new_page()
        page.goto(public_site_url + "/", wait_until="networkidle")
        page.evaluate("() => document.fonts.ready")
        assert page.evaluate("() => document.fonts.check('16px \"Audiowide\"')") is True
        assert page.locator(".fx").count() == 5
        for idx in range(5):
            page.locator(".fx").nth(idx).scroll_into_view_if_needed()
            page.wait_for_timeout(120)
        page.wait_for_function(
            "() => document.querySelectorAll('.fx.fx-done').length === 5",
            timeout=120_000,
        )
        assert page.locator("main [style]").count() == 0
        desktop_h = page.evaluate("document.documentElement.scrollHeight")
        assert desktop_h <= 8_000, f"landing desktop height {desktop_h} > 8000"
    finally:
        ctx.close()

    # Reduced motion settles all 5 heading effects immediately with 0 running animations.
    public_page.set_viewport_size({"width": 390, "height": 844})
    public_page.goto(public_site_url + "/", wait_until="networkidle")
    assert public_page.evaluate("document.documentElement.scrollWidth") <= 390
    phone_h = public_page.evaluate("document.documentElement.scrollHeight")
    assert phone_h <= 11_500, f"landing phone height {phone_h} > 11500"
    assert public_page.locator(".fx.fx-done").count() == 5
    assert (
        public_page.evaluate(
            "() => document.getAnimations().filter(a => a.playState === 'running').length"
        )
        == 0
    )

    # /explore/ directory hub: 5 categories, 5 jump chips >=44px on 390px phone, direct legal links.
    public_page.goto(public_site_url + "/explore/", wait_until="networkidle")
    assert public_page.evaluate("document.documentElement.scrollWidth") <= 390
    assert public_page.locator(".topic-explore-section").count() == 5
    chips = public_page.locator(".explore-jump a")
    assert chips.count() == 5
    for idx in range(5):
        box = chips.nth(idx).bounding_box()
        assert box is not None and box["height"] >= 44
    assert public_page.locator('.topic-legal-strip a[href="/terms-of-sale/"]').count() == 1
    assert public_page.locator('.topic-legal-strip a[href="/statutory-rights/"]').count() == 1

    # Topic and /sensory/ breadcrumbs align with h1; /sensory/ targets clear the sticky jump bar.
    for width in (390, 1280):
        public_page.set_viewport_size({"width": width, "height": 900})
        for route in ("/technology/", "/safety/", "/explore/", "/sensory/"):
            public_page.goto(public_site_url + route, wait_until="load")
            crumb_left = public_page.locator(".breadcrumbs ol").evaluate(
                "el => el.getBoundingClientRect().left"
            )
            h1_left = public_page.locator("main h1").evaluate(
                "el => el.getBoundingClientRect().left"
            )
            assert abs(crumb_left - h1_left) <= 1.0, (
                f"{route} @{width}px: breadcrumb left {crumb_left} != h1 left {h1_left}"
            )

    public_page.set_viewport_size({"width": 1280, "height": 900})
    public_page.goto(public_site_url + "/sensory/", wait_until="networkidle")
    public_page.locator("#ecosystem-explorer").evaluate("el => el.scrollIntoView({block: 'start'})")
    jump_bottom = public_page.locator(".sensory-jump").evaluate(
        "el => el.getBoundingClientRect().bottom"
    )
    eco_top = public_page.locator("#eco-heading").evaluate("el => el.getBoundingClientRect().top")
    assert eco_top >= jump_bottom, f"#eco-heading top {eco_top} overlaps jump bar {jump_bottom}"


def test_public_statistics_page_states_zero_cls_and_csp_boundary(
    public_page: Page, public_site_url: str
) -> None:
    """Verify ``/statistics/`` footer entry, stubbed/null/error/no-JS states, zero CLS, and CSP."""
    browser = public_page.context.browser
    assert browser is not None
    endpoint = "https://app.fluctara.com/api/v1/public/statistics"

    def measure_geometry(page: Page) -> dict[str, float]:
        result: dict[str, float] = page.evaluate(
            """() => {
                const card = document.getElementById('public-statistics-card');
                const next = card.nextElementSibling;
                const cardRect = card.getBoundingClientRect();
                const nextRect = next.getBoundingClientRect();
                return {
                    cardTop: cardRect.top,
                    cardHeight: cardRect.height,
                    nextTop: nextRect.top,
                    nextOffset: nextRect.top - cardRect.top,
                    scrollWidth: document.documentElement.scrollWidth,
                };
            }"""
        )
        return result

    cls_init_script = """() => {
        window.__fluctaraCls = 0;
        window.__fluctaraCardCls = 0;
        window.__fluctaraCspViolations = [];
        document.addEventListener('securitypolicyviolation', (event) => {
            window.__fluctaraCspViolations.push({
                directive: event.violatedDirective,
                blockedURI: event.blockedURI,
            });
        });
        if (typeof PerformanceObserver === 'function') {
            try {
                new PerformanceObserver((list) => {
                    const card = document.getElementById('public-statistics-card');
                    for (const entry of list.getEntries()) {
                        if (entry.hadRecentInput) continue;
                        window.__fluctaraCls += entry.value;
                        const touchesCard = (entry.sources || []).some((source) => {
                            const node = source && source.node;
                            return Boolean(card && node && (node === card || card.contains(node)));
                        });
                        if (touchesCard) {
                            window.__fluctaraCardCls += entry.value;
                        }
                    }
                }).observe({ type: 'layout-shift', buffered: true });
            } catch (_err) {
                /* Engines without layout-shift entries still verify exact bounding-box equality. */
            }
        }
    }"""

    # 1. Measure baseline no-JS geometry across 320, 390, and 1280 px viewports.
    no_js_geometry: dict[int, dict[str, float]] = {}
    for width in (320, 390, 1280):
        ctx = browser.new_context(
            java_script_enabled=False, viewport={"width": width, "height": 900}
        )
        try:
            page = ctx.new_page()
            response = page.goto(public_site_url + "/statistics/", wait_until="load")
            assert response is not None and response.status == 200
            assert page.evaluate("document.compatMode") == "CSS1Compat"
            status_text = page.locator("#public-statistics-status").inner_text()
            assert status_text == "Statistics unavailable"
            assert page.locator("#public-statistics-users").inner_text() == "\u2014"
            assert page.locator("#public-statistics-date").inner_text() == "\u2014"
            page.evaluate("() => document.fonts.ready")
            geom = measure_geometry(page)
            assert geom["scrollWidth"] <= width
            no_js_geometry[width] = geom
        finally:
            ctx.close()

    # 2. Verify footer navigation from "/" plus loaded (0 and 42), null, 503, and abort states.
    scenarios: list[tuple[str, str, int | None, dict[str, object] | None, str, str, str]] = [
        (
            "zero-users",
            "loaded",
            200,
            {
                "as_of": "2026-12-04",
                "registered_users": 0,
                "schema": "fluctara.public-statistics.v1",
            },
            "Daily UTC snapshot",
            "0",
            "2026-12-04",
        ),
        (
            "positive-users",
            "loaded",
            200,
            {
                "as_of": "2026-12-05",
                "registered_users": 42,
                "schema": "fluctara.public-statistics.v1",
            },
            "Daily UTC snapshot",
            "42",
            "2026-12-05",
        ),
        (
            "pre-snapshot-null",
            "unavailable",
            200,
            {
                "as_of": None,
                "registered_users": None,
                "schema": "fluctara.public-statistics.v1",
            },
            "Statistics unavailable",
            "\u2014",
            "\u2014",
        ),
        (
            "server-503",
            "unavailable",
            503,
            {"detail": "temporarily unavailable"},
            "Statistics unavailable",
            "\u2014",
            "\u2014",
        ),
        (
            "network-abort",
            "unavailable",
            None,
            None,
            "Statistics unavailable",
            "\u2014",
            "\u2014",
        ),
    ]

    def make_error_recorder(bucket: list[str]) -> Callable[[Error], None]:
        def _record(err: Error) -> None:
            bucket.append(str(err))

        return _record

    def make_stats_handler(
        _status: int | None,
        _body: dict[str, object] | None,
        _headers: list[dict[str, str]],
    ) -> Callable[[Route], None]:
        def _handle(route: Route) -> None:
            _headers.append(dict(route.request.headers))
            if _status is None:
                route.abort("failed")
                return
            route.fulfill(
                status=_status,
                headers={
                    "Content-Type": "application/json",
                    "Access-Control-Allow-Origin": "*",
                },
                body=json.dumps(_body),
            )

        return _handle

    js_baseline_geometry: dict[int, dict[str, float]] = {}
    for width in (320, 390, 1280):
        for label, expected_state, status_code, body, exp_status, exp_users, exp_date in scenarios:
            ctx = browser.new_context(
                viewport={"width": width, "height": 900}, reduced_motion="reduce"
            )
            try:
                page = ctx.new_page()
                page.add_init_script(f"({cls_init_script})();")
                page_errors: list[str] = []
                page.on("pageerror", make_error_recorder(page_errors))
                seen_headers: list[dict[str, str]] = []
                page.route(endpoint, make_stats_handler(status_code, body, seen_headers))
                if width == 1280 and label == "zero-users":
                    page.goto(public_site_url + "/", wait_until="load")
                    stats_link = page.locator('footer a[href="/statistics/"]')
                    assert stats_link.count() == 1
                    stats_link.click()
                    page.wait_for_url("**/statistics/")
                else:
                    page.goto(public_site_url + "/statistics/", wait_until="load")

                page.wait_for_function(
                    """([state, statusText, usersText, dateText]) => {
                        const card = document.getElementById('public-statistics-card');
                        const status = document.getElementById('public-statistics-status');
                        const users = document.getElementById('public-statistics-users');
                        const date = document.getElementById('public-statistics-date');
                        return (
                            card.getAttribute('data-statistics-state') === state &&
                            status.textContent === statusText &&
                            users.textContent === usersText &&
                            date.textContent === dateText
                        );
                    }""",
                    arg=[expected_state, exp_status, exp_users, exp_date],
                    timeout=120_000,
                )
                assert len(seen_headers) == 1, f"{label} @{width}px did not fetch endpoint"
                assert "cookie" not in seen_headers[0]
                assert page_errors == [], f"{label} @{width}px pageerrors: {page_errors}"
                assert ctx.cookies() == []
                assert page.evaluate("localStorage.length + sessionStorage.length") == 0
                page.evaluate("() => document.fonts.ready")
                assert page.evaluate("window.__fluctaraCardCls") == 0
                assert page.evaluate("window.__fluctaraCls") < 0.002
                assert page.evaluate("window.__fluctaraCspViolations") == []
                geom = measure_geometry(page)
                assert geom["scrollWidth"] <= width
                baseline = no_js_geometry[width]
                assert abs(geom["cardHeight"] - baseline["cardHeight"]) <= 0.1, (
                    f"{label} @{width}px card height shifted: "
                    f"{baseline['cardHeight']} -> {geom['cardHeight']}"
                )
                assert abs(geom["nextOffset"] - baseline["nextOffset"]) <= 0.1, (
                    f"{label} @{width}px next section offset from card shifted: "
                    f"{baseline['nextOffset']} -> {geom['nextOffset']}"
                )
                js_base = js_baseline_geometry.setdefault(width, geom)
                assert abs(geom["cardHeight"] - js_base["cardHeight"]) <= 0.1, (
                    f"{label} @{width}px JS card height shifted: "
                    f"{js_base['cardHeight']} -> {geom['cardHeight']}"
                )
                assert abs(geom["cardTop"] - js_base["cardTop"]) <= 0.1, (
                    f"{label} @{width}px JS card top shifted: "
                    f"{js_base['cardTop']} -> {geom['cardTop']}"
                )
                assert abs(geom["nextTop"] - js_base["nextTop"]) <= 0.1, (
                    f"{label} @{width}px JS next section top shifted: "
                    f"{js_base['nextTop']} -> {geom['nextTop']}"
                )
                if width in (390, 1280) and label == "zero-users":
                    crumb_left = page.locator(".breadcrumbs ol").evaluate(
                        "el => el.getBoundingClientRect().left"
                    )
                    h1_left = page.locator("main h1").evaluate(
                        "el => el.getBoundingClientRect().left"
                    )
                    assert abs(crumb_left - h1_left) <= 1.0
            finally:
                ctx.close()

    # 3. Negative control: narrowing /statistics/ CSP to connect-src 'none' blocks the fetch.
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    try:
        page = ctx.new_page()
        page.add_init_script(f"({cls_init_script})();")
        csp_page_errors: list[str] = []
        page.on("pageerror", lambda err: csp_page_errors.append(str(err)))
        original_html = (SITE / "statistics/index.html").read_text(encoding="utf-8")
        tightened_html = original_html.replace(
            "connect-src https://app.fluctara.com", "connect-src 'none'", 1
        )
        assert tightened_html != original_html

        def serve_tightened(route: Route) -> None:
            route.fulfill(
                status=200,
                content_type="text/html; charset=utf-8",
                body=tightened_html,
            )

        page.route(public_site_url + "/statistics/", serve_tightened)
        page.goto(public_site_url + "/statistics/", wait_until="load")
        page.wait_for_function("() => window.__fluctaraCspViolations.length > 0", timeout=120_000)
        violations = page.evaluate("window.__fluctaraCspViolations")
        assert any(
            "connect-src" in v["directive"]
            and urlsplit(v["blockedURI"]).hostname == "app.fluctara.com"
            for v in violations
        ), f"unexpected CSP violations: {violations}"
        assert page.locator("#public-statistics-status").inner_text() == "Statistics unavailable"
        assert (
            page.locator("#public-statistics-card").get_attribute("data-statistics-state")
            == "unavailable"
        )
        assert csp_page_errors == []
    finally:
        ctx.close()


def test_catalogue_duration_link_and_audio_only_sample(
    public_page: Page, public_site_url: str
) -> None:
    """A duration link restores its selection and every listed offer has a native audio path."""
    public_page.goto(public_site_url + "/programmes/?length=short")
    selector = public_page.locator("#session-length")
    assert selector.input_value() == "short"
    for value in ("short", "medium", "long", "all"):
        selector.select_option(value)
        durations = public_page.locator(".offer-card:visible").evaluate_all(
            "(cards) => cards.map(card => Number(card.dataset.minutes))"
        )
        assert durations
        assert len(durations) == int(public_page.locator("#duration-filter output").inner_text())
        assert all(
            {"short": n <= 15, "medium": 15 < n <= 30, "long": n > 30, "all": True}[value]
            for n in durations
        )
    assert len(durations) == 15
    public_page.locator(".offer-card a[href$='/instant-calm/']").first.click()
    public_page.wait_for_url("**/programmes/instant-calm/")
    sample = public_page.get_by_role("link", name="Open the audio sample without visuals")
    assert sample.get_attribute("href") == public_page.locator(
        ".offer-preview .preview-trigger"
    ).get_attribute("data-preview-src")
    assert public_page.locator("#technical-record code").count() == 2
