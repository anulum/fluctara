# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public journey regression gate
"""Hold every built public route to its response, reflow, sale and motion contract.

`tools/public_site_gate.py` reads the site's bytes. This reads the site the way a
visitor gets it, in a real browser, and carries negative controls: each contract
is proved to fail on a deliberately broken copy of a real page, served from
memory so nothing on disk is touched.

Payment qualification is deliberately not here. Whether a checkout completes is
COM-005's subject; this gate only asks whether the page offers what it says it
offers.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING

import pytest

from tests.e2e.public_journey import (
    CHECKOUT_ENDPOINT,
    LEGACY_LEGAL_ROUTES,
    PROGRAMME_ROUTES,
    PUBLIC_ROUTES,
    SITE,
    UNSHARED_NAVIGATION_ROUTES,
    availability_violations,
    declared_offer_state,
    disable_purchase_controls,
    force_horizontal_overflow,
    hide_purchase_controls,
    project_stale_preview,
    reflow_violations,
    source_path,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import Browser, Page, Route

#: 320 is the narrowest width the accessibility statement commits to, 390 is the
#: common phone, 1280 the desktop the design is drawn at. Three widths across 39
#: routes is bounded work; the card forbids a flaky full-suite default.
GATE_WIDTHS = (320, 390, 1280)
REPO = Path(__file__).resolve().parents[2]


class _QuietHandler(SimpleHTTPRequestHandler):
    """Serve the site without writing a request line per navigation."""

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def journey_site_url() -> Iterator[str]:
    """Serve the built site on an ephemeral loopback port."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=str(SITE)))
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
def journey_browser() -> Iterator[Browser]:
    """Launch one Chromium; the browser CI job rejects optional-extra skips."""
    api = pytest.importorskip("playwright.sync_api", reason="requires the e2e extra")
    with api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--mute-audio"])
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture(scope="module")
def journey_page(journey_browser: Browser) -> Iterator[Page]:
    """Reuse one reduced-motion page for the route sweep."""
    page = journey_browser.new_page(reduced_motion="reduce")
    try:
        yield page
    finally:
        page.close()


@pytest.fixture
def mutated_page(journey_page: Page, journey_site_url: str) -> Iterator[Callable[..., None]]:
    """Serve one route's bytes through a transform, leaving the file untouched.

    Only the document is rewritten; stylesheets, scripts and images still come
    from the loopback server, so the page under a negative control is the real
    page in every respect except the single defect being proved.
    """
    installed: list[str] = []

    def serve(route: str, transform: Callable[[str], str]) -> None:
        url = journey_site_url + route
        original = source_path(route).read_text(encoding="utf-8")
        body = transform(original)

        def handler(intercepted: Route) -> None:
            intercepted.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

        journey_page.route(url, handler)
        installed.append(url)
        journey_page.goto(url)

    try:
        yield serve
    finally:
        for url in installed:
            journey_page.unroute(url)


def test_route_manifest_covers_every_built_public_page() -> None:
    """Keep the stated inventory and the built site in exact agreement.

    A route added to the site and not to the manifest is a page this gate would
    never open; a route removed from the site and left in the manifest is a
    contract nothing enforces. Search-engine verification files are excluded:
    they are not public journey pages and their names are issued by the engine.
    """
    listed = {source_path(route).resolve() for route in PUBLIC_ROUTES}
    built = {path.resolve() for path in SITE.rglob("*.html") if not path.name.startswith("google")}
    assert len(PUBLIC_ROUTES) == len(listed), "the manifest lists a page twice"
    assert sorted(built - listed) == [], "built public pages missing from the route manifest"
    assert sorted(listed - built) == [], "manifest routes that the site does not build"


@pytest.mark.parametrize("width", GATE_WIDTHS)
def test_every_public_route_responds_without_horizontal_overflow(
    journey_page: Page, journey_site_url: str, width: int
) -> None:
    """Open every public route and hold it to 200 and to the viewport width."""
    journey_page.set_viewport_size({"width": width, "height": 900})
    violations: list[str] = []
    for route in PUBLIC_ROUTES:
        response = journey_page.goto(journey_site_url + route)
        if response is None or response.status != 200:
            status = "no response" if response is None else response.status
            violations.append(f"{route}: served {status}")
            continue
        violations.extend(reflow_violations(journey_page, route, width))
        if route not in LEGACY_LEGAL_ROUTES and not journey_page.locator("main").first.is_visible():
            violations.append(f"{route}: has no visible main content region")
    assert violations == []


def test_navigation_and_landmark_gaps_are_exactly_the_pages_that_own_them(
    journey_page: Page, journey_site_url: str
) -> None:
    """Hold each measured navigation gap to exactly the pages it affects.

    Three states, three exact sets, and the assertions fail in both directions.
    A route that loses its landmark, its navigation, or the shared identified
    block is a regression; a page that gains one means the owning card was
    delivered, and the constant describing it must then be deleted rather than
    left describing a site that no longer has the problem.
    """
    journey_page.set_viewport_size({"width": 1280, "height": 900})
    without_landmark: set[str] = set()
    without_any_navigation: set[str] = set()
    without_the_shared_block: set[str] = set()
    for route in PUBLIC_ROUTES:
        journey_page.goto(journey_site_url + route)
        if journey_page.locator("main").count() == 0:
            without_landmark.add(route)
        links = journey_page.locator(".nav-links a")
        if links.count() == 0 or not links.first.is_visible():
            without_any_navigation.add(route)
        if journey_page.locator("ul.nav-links#primary-navigation").count() == 0:
            without_the_shared_block.add(route)
    assert without_landmark == set(LEGACY_LEGAL_ROUTES)
    assert without_any_navigation == set(LEGACY_LEGAL_ROUTES)
    assert without_the_shared_block == set(LEGACY_LEGAL_ROUTES | UNSHARED_NAVIGATION_ROUTES)


@pytest.mark.parametrize("width", [320, 1280])
def test_forced_overflow_is_reported(
    journey_page: Page, mutated_page: Callable[..., None], width: int
) -> None:
    """Negative control: the reflow check must fail on a page that overflows."""
    journey_page.set_viewport_size({"width": width, "height": 900})
    mutated_page("/programmes/", lambda html: force_horizontal_overflow(html, width))
    violations = reflow_violations(journey_page, "/programmes/", width)
    assert violations != [], "a page wider than the viewport passed the reflow check"
    assert "exceeds the viewport" in violations[0]


@pytest.mark.parametrize("width", [390, 1280])
def test_offer_pages_render_the_sale_state_they_declare(
    journey_page: Page, journey_site_url: str, width: int
) -> None:
    """Hold every programme page to the sale state written in its own bytes."""
    journey_page.set_viewport_size({"width": width, "height": 900})
    violations: list[str] = []
    for route in PROGRAMME_ROUTES:
        declared = declared_offer_state(source_path(route).read_text(encoding="utf-8"))
        journey_page.goto(journey_site_url + route)
        violations.extend(availability_violations(journey_page, route, declared))
    assert violations == []


def test_a_hidden_purchase_control_is_reported_as_a_stale_sale(
    journey_page: Page, mutated_page: Callable[..., None]
) -> None:
    """Negative control: an on-sale page showing the visitor nothing must fail."""
    journey_page.set_viewport_size({"width": 1280, "height": 900})
    route = "/programmes/instant-calm/"
    mutated_page(route, hide_purchase_controls)
    violations = availability_violations(journey_page, route, "on_sale")
    assert violations != [], "a sale with no visible purchase control passed"
    assert any("renders 0 visible purchase control" in item for item in violations)


def test_an_inert_purchase_control_is_reported_as_a_stale_sale(
    journey_page: Page, mutated_page: Callable[..., None]
) -> None:
    """Negative control: a control that cannot be pressed is not a sale."""
    journey_page.set_viewport_size({"width": 1280, "height": 900})
    route = "/programmes/instant-calm/"
    mutated_page(route, disable_purchase_controls)
    violations = availability_violations(journey_page, route, "on_sale")
    assert any("rendered disabled while on sale" in item for item in violations)


def test_a_rewound_sale_marker_is_reported_as_a_stale_projection(
    journey_page: Page, mutated_page: Callable[..., None]
) -> None:
    """Negative control: a page that sells while declaring preview must fail."""
    journey_page.set_viewport_size({"width": 1280, "height": 900})
    route = "/programmes/instant-calm/"
    mutated_page(route, project_stale_preview)
    served = project_stale_preview(source_path(route).read_text(encoding="utf-8"))
    violations = availability_violations(journey_page, route, declared_offer_state(served))
    assert violations != [], "a preview page offering a purchase passed"
    assert "declares preview but renders 2 visible purchase control(s)" in violations[0]


def test_a_missing_sale_marker_is_refused_rather_than_assumed(
    journey_page: Page, mutated_page: Callable[..., None]
) -> None:
    """Negative control: a page that lost its state marker is not a preview."""
    journey_page.set_viewport_size({"width": 1280, "height": 900})
    route = "/programmes/instant-calm/"
    stripped = (
        source_path(route)
        .read_text(encoding="utf-8")
        .replace("<!-- fluctara-offer-state: on_sale -->", "")
    )
    mutated_page(route, lambda _: stripped)
    violations = availability_violations(journey_page, route, declared_offer_state(stripped))
    assert violations == [f"{route}: does not declare exactly one sale state"]


def test_purchase_forms_post_only_to_the_public_checkout_endpoint(
    journey_page: Page, journey_site_url: str
) -> None:
    """Keep every rendered purchase form bound to the exact public API endpoint."""
    actions: set[str] = set()
    for route in PROGRAMME_ROUTES:
        journey_page.goto(journey_site_url + route)
        actions.update(
            journey_page.locator("form.purchase-form").evaluate_all(
                "forms => forms.map(form => form.action)"
            )
        )
    assert actions == {CHECKOUT_ENDPOINT}


def test_reduced_motion_stops_the_canvas_and_still_reveals_content(
    journey_browser: Browser, journey_site_url: str
) -> None:
    """Refuse animation under a reduced-motion preference without hiding content.

    Both halves matter. Stopping the animation is the request; revealing the
    fade-in content is what stops that request from turning the page blank,
    because the reveal is otherwise driven by the observer that reduced motion
    switches off.
    """
    page = journey_browser.new_page(
        reduced_motion="reduce", viewport={"width": 1280, "height": 900}
    )
    try:
        page.goto(journey_site_url + "/")
        page.wait_for_timeout(900)
        state = page.evaluate(_CANVAS_PROBE)
        page.wait_for_timeout(900)
        later = page.evaluate(_CANVAS_PROBE)
        assert state["lit"] == 0, "the background canvas drew under reduced motion"
        assert state["signature"] == later["signature"], "the canvas changed under reduced motion"
        assert page.evaluate("document.documentElement.classList.contains('js-motion')") is False
        opacities = page.locator(".fade-in").evaluate_all(
            "els => [...new Set(els.map(el => getComputedStyle(el).opacity))]"
        )
        assert opacities == ["1"], f"reduced motion left fade-in content at {opacities}"
    finally:
        page.close()


def test_motion_runs_without_a_reduced_motion_preference(
    journey_browser: Browser, journey_site_url: str
) -> None:
    """Positive control: the motion checks must be able to see motion happening."""
    page = journey_browser.new_page(
        reduced_motion="no-preference", viewport={"width": 1280, "height": 900}
    )
    try:
        page.goto(journey_site_url + "/")
        page.wait_for_timeout(900)
        state = page.evaluate(_CANVAS_PROBE)
        page.wait_for_timeout(900)
        later = page.evaluate(_CANVAS_PROBE)
        assert state["lit"] > 0, "no visitor preference and the canvas still drew nothing"
        assert state["signature"] != later["signature"], "the canvas did not advance over time"
        assert page.evaluate("document.documentElement.classList.contains('js-motion')") is True
    finally:
        page.close()


def test_gate_reports_its_exact_provenance(
    journey_browser: Browser, pytestconfig: pytest.Config
) -> None:
    """Name the exact revision, browser and viewports this gate measured.

    The card requires the report; a test rather than a printed note, so evidence
    that cannot be resolved fails the gate instead of being quietly omitted.
    """
    head = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    # The tree object of the measured site, not a commit that mentions it. In the
    # depth-1 checkout CI makes by default the tip commit has no parent, so
    # `git log -1 -- docs/site` names that commit whether or not it touched the
    # site — verified against a shallow clone of this repository at `facfab89`,
    # which changed no page and was still reported. The tree id is the identity
    # of the bytes actually opened, and it is the same value in either clone.
    site_tree = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "HEAD:docs/site"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert len(head) == 40
    assert len(site_tree) == 40
    assert journey_browser.version
    report = (
        "public-journey-gate provenance: "
        f"HEAD {head}, docs/site tree {site_tree}, "
        f"chromium {journey_browser.version}, "
        f"viewports {', '.join(f'{width}px' for width in GATE_WIDTHS)}, "
        f"{len(PUBLIC_ROUTES)} routes ({len(PROGRAMME_ROUTES)} offer pages)"
    )
    # Written through the terminal reporter rather than printed: the browser job
    # runs pytest under `-q` with output capture, so a print would appear only if
    # this test failed, which is the one case where the report is not needed.
    terminal = pytestconfig.pluginmanager.get_plugin("terminalreporter")
    if terminal is None:  # only when the reporter plugin is switched off
        print(report)
    else:
        terminal.write_line(report)


#: Measured over the whole canvas rather than a corner: the waves are drawn
#: across the middle, so a small top-left sample reads as still even while the
#: page animates, and the control would prove nothing.
_CANVAS_PROBE = """() => {
    const canvas = document.getElementById('site-canvas')
        || document.getElementById('hero-canvas');
    if (!canvas) return { lit: 0, signature: 'no-canvas' };
    const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    let lit = 0;
    let signature = 7;
    for (let i = 3; i < data.length; i += 4) {
        if (data[i] > 0) {
            lit++;
            signature = (signature * 31 + data[i - 1] * (i % 977)) % 2147483647;
        }
    }
    return { lit, signature: `${canvas.width}x${canvas.height}:${signature}` };
}"""
