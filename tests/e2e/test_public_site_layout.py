# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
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

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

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
        thread.join(timeout=5)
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
        timeout=30000,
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
        timeout=5000,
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
        thread.join(timeout=5)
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
            timeout=5000,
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
