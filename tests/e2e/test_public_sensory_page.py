# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public sensory body map browser regressions
"""Verify the shipped ``/sensory/`` page behaviour, CSP, accessibility, and reflow in Chromium."""

from __future__ import annotations

import gzip
import json
import re
import struct
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import combinations
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING, Any, Literal

import pytest
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    LOOP_SPECS,
    MANUFACTURER_DISCLAIMER,
    MANUFACTURER_LINK_HINT,
    MANUFACTURER_LINKS,
    NON_PRODUCT_CATALOG_DEVICES,
    QualificationRecord,
)
from tools.public_sensory_site import build

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus
from tests.e2e.test_public_site_layout import public_page as public_page
from tests.e2e.test_public_site_layout import public_site_url as public_site_url
from tests.unit.sensory_contracts import contract, validate_report

if TYPE_CHECKING:
    from playwright.sync_api import Browser, ConsoleMessage, Locator, Page, Request, Route


def _browser_from_page(page: Page) -> Browser:
    """Return the active Chromium browser backing the shared public-site fixture."""
    browser = page.context.browser
    assert browser is not None
    return browser


def _arm_scroll_end_wait(page: Page) -> None:
    """Listen for the end of a scroll that moves the page away from where it is now.

    A ``scrollend`` that leaves the page where it was is ignored. The late event of an
    earlier instant ``scrollTo`` is such an end, and it must not release the wait before
    the scroll the caller is about to start.
    """
    page.evaluate(
        """() => {
            const start = window.scrollY;
            window.__fluctaraScrollEnded = false;
            const onEnd = () => {
                if (window.scrollY !== start) {
                    window.__fluctaraScrollEnded = true;
                    window.removeEventListener('scrollend', onEnd);
                }
            };
            window.addEventListener('scrollend', onEnd);
        }"""
    )


def _wait_for_scroll_end(page: Page) -> None:
    """Return once the scroll armed by :func:`_arm_scroll_end_wait` has ended."""
    page.wait_for_function("() => window.__fluctaraScrollEnded === true")


def _click_and_wait_for_scroll_end(page: Page, link: Locator) -> None:
    """Click an in-page link and return once the smooth scroll it starts has ended.

    The target can already satisfy a position check before the scroll begins, so waiting on
    that check would let the assertions read the page mid-scroll.
    """
    _arm_scroll_end_wait(page)
    link.click()
    _wait_for_scroll_end(page)


def _jump_bar_bottom_and_loop_list_top(page: Page) -> tuple[float, float]:
    """Read the sticky jump bar's bottom and ``#loop-list``'s top in one layout snapshot."""
    jump_bottom, loop_top = page.evaluate(
        """() => [
            document.querySelector('.sensory-jump').getBoundingClientRect().bottom,
            document.getElementById('loop-list').getBoundingClientRect().top,
        ]"""
    )
    return float(jump_bottom), float(loop_top)


def _open_audited_page(
    browser: Browser,
    origin: str,
    *,
    width: int = 1440,
    height: int = 900,
    reduced_motion: Literal["reduce", "no-preference"] = "no-preference",
) -> tuple[Page, list[str], list[str], list[str]]:
    """Open ``/sensory/`` with CSP, console, pageerror, and off-origin request monitors."""
    context = browser.new_context(
        viewport={"width": width, "height": height},
        reduced_motion=reduced_motion,
    )
    page = context.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    off_origin: list[str] = []

    page.add_init_script(
        """(() => {
            window.__cspViolations = [];
            document.addEventListener('securitypolicyviolation', (e) => {
                window.__cspViolations.push(
                    `${e.violatedDirective}:${e.blockedURI || 'inline'}`
                );
            });
        })();"""
    )

    def _on_console(msg: ConsoleMessage) -> None:
        """Collect browser console errors during the visit."""
        if msg.type == "error":
            console_errors.append(msg.text)

    def _on_request(req: Request) -> None:
        """Record requests outside the site except inline data URLs."""
        url = req.url
        if not url.startswith(origin) and not url.startswith("data:"):
            off_origin.append(url)

    page.on("console", _on_console)
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("request", _on_request)

    response = page.goto(origin + "/sensory/", wait_until="networkidle")
    assert response is not None and response.status == 200
    assert not page.evaluate("document.documentElement.classList.contains('no-js')")
    return page, console_errors, page_errors, off_origin


def _assert_clean_audit(
    page: Page, console_errors: list[str], page_errors: list[str], off_origin: list[str]
) -> None:
    """Assert zero console errors, zero page errors, zero CSP violations, zero external traffic."""
    csp_violations = page.evaluate("window.__cspViolations")
    assert console_errors == [], f"console errors: {console_errors}"
    assert page_errors == [], f"page errors: {page_errors}"
    assert csp_violations == [], f"CSP violations: {csp_violations}"
    assert off_origin == [], f"off-origin requests: {off_origin}"


def test_every_interface_marker_opens_exact_detail_across_front_and_back_views(
    public_page: Page, public_site_url: str
) -> None:
    """Clicking each anterior and posterior marker opens its exact modality and device rows."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url
    )
    try:
        for spec in INTERFACE_SPECS:
            marker = page.locator(f'#markers-layer .site-marker[data-site-id="{spec.id}"]')
            assert marker.count() == 1
            marker.dispatch_event("click")
            assert page.locator("#insp-title").text_content() == spec.modality
            assert spec.site in (page.locator("#insp-site").text_content() or "")
            assert page.locator("#insp-devices li").count() >= 1
            assert marker.get_attribute("aria-pressed") == "true"

        page.locator("#view-back-btn").click()
        assert page.locator("#view-back.is-current").count() == 1
        assert page.locator("#view-front.is-current").count() == 0
        back_ids = [spec.id for spec in INTERFACE_SPECS if spec.back is not None]
        rendered_back_ids = page.locator("#markers-layer .site-marker").evaluate_all(
            "els => els.map(e => e.getAttribute('data-site-id'))"
        )
        assert rendered_back_ids == back_ids

        page.locator("#overlay-toggle-btn").click()
        assert page.locator("#overlay-toggle-btn").get_attribute("aria-pressed") == "false"
        assert page.locator('[data-internal="1"].is-hidden').count() == 2
        page.locator("#overlay-toggle-btn").click()
        assert page.locator('[data-internal="1"].is-hidden').count() == 0

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


_INVENTORY_CHIPS = {
    "works_today": ("✓", "Adapter ready · hardware unverified"),
    "simulated": ("◈", "Simulated"),
    "planned": ("○", "Planned"),
}


def _catalogue_tier(device: DeviceType) -> str:
    """Map each catalogue integration state to its expected inventory filter."""
    integration = DEVICE_CATALOG[device].integration
    if integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
        return "works_today"
    if integration is IntegrationStatus.SIMULATED:
        return "simulated"
    return "planned"


def _inventory_links(page: Page, tier: str | None = None) -> dict[str, str]:
    """Check the filtered summary independently of the unfiltered directory totals."""
    rows = page.locator("#inventory-tbody tr:not([hidden])").evaluate_all(
        """rows => rows.map(row => {
            const a = row.cells[3].querySelector('a[href*="#site-"]');
            return [a.hash.slice('#site-'.length), a.getAttribute('href'), a.textContent,
                    row.cells[4].textContent];
        })"""
    )
    links = {}
    for site, href, text, status in rows:
        spec = next(item for item in INTERFACE_SPECS if item.id == site)
        tiers = [_catalogue_tier(device) for device in spec.catalog_devices]
        tiers.extend(entry.public_status for entry in spec.runtime_devices)
        total = len(tiers)
        assert text == f"{total} {'route' if total == 1 else 'routes'}"
        assert re.fullmatch(r"/sensory/devices/(?:[a-z0-9-]+/)?#site-" + re.escape(site), href)
        assert site not in links
        links[site] = href
        if tier:
            glyph, label = _INVENTORY_CHIPS[tier]
            assert tiers.count(tier) > 0
            assert status == f"{glyph} {tiers.count(tier)} {label.lower()}", site
    return links


def test_direction_and_status_filters_show_exact_expected_markers_and_rows(
    public_page: Page, public_site_url: str
) -> None:
    """Direction and catalogue status filters hide and reveal the exact expected interfaces."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url
    )
    try:
        loop_member_ids = {
            endpoint
            for loop in LOOP_SPECS
            for endpoint in (
                loop.source_id,
                loop.target_id,
                loop.secondary_source_id,
                loop.secondary_target_id,
            )
            if endpoint is not None
        }

        def _visible_marker_ids() -> set[str]:
            """Read the site identifiers that the active filters leave undimmed."""
            return set(
                page.locator("#markers-layer .site-marker:not(.is-dimmed)").evaluate_all(
                    "els => els.map(e => e.getAttribute('data-site-id'))"
                )
            )

        def _visible_row_count() -> int:
            """Count the inventory rows left visible by the current filters."""
            return page.locator("#inventory-tbody tr:not([hidden])").count()

        page.locator('[data-dir="measures"]').click()
        expected_measures = {s.id for s in INTERFACE_SPECS if s.direction == "measures"}
        assert _visible_marker_ids() == expected_measures
        assert _visible_row_count() == len(expected_measures)

        page.locator('[data-dir="acts"]').click()
        expected_acts = {s.id for s in INTERFACE_SPECS if s.direction == "acts"}
        assert _visible_marker_ids() == expected_acts
        assert _visible_row_count() == len(expected_acts)

        page.locator('[data-dir="loop"]').click()
        assert _visible_marker_ids() == loop_member_ids
        assert _visible_row_count() == len(loop_member_ids)

        page.locator('[data-dir="all"]').click()
        assert len(_visible_marker_ids()) == len(INTERFACE_SPECS)

        page.locator('[data-status="simulated"]').click()
        assert _visible_marker_ids() == {"scalp-eeg", "chest-ecg"}
        assert _visible_row_count() == 2
        assert set(_inventory_links(page, "simulated")) == {"scalp-eeg", "chest-ecg"}

        page.locator('[data-status="planned"]').click()
        expected_planned = {
            "surface-emg",
            "scalp-eeg",
            "forehead-fnirs",
            "eyes-gaze",
            "face-expression",
            "chest-ecg",
            "chest-motion",
            "chest-hr",
            "chest-breath",
            "wrist-emotibit",
            "wrist-wearables",
            "arm-glucose",
            "wrist-apollo",
        }
        assert _visible_marker_ids() == expected_planned
        assert _visible_row_count() == len(expected_planned)
        assert set(_inventory_links(page, "planned")) == expected_planned
        chest = page.locator('#markers-layer .site-marker[data-site-id="chest-motion"]')
        chest.dispatch_event("click")
        motion = page.locator("#insp-devices li")
        assert motion.evaluate_all("els => els.map(el => el.dataset.deviceType)") == [
            "movesense_hr2",
            "movesense_flash",
        ]
        for note in motion.all_text_contents():
            assert "GSP browser pairing is unavailable" in note
        eyes = page.locator('#markers-layer .site-marker[data-site-id="eyes-gaze"]')
        eyes.dispatch_event("click")
        optical = page.locator("#insp-devices li")
        assert optical.count() == 1
        assert "Optical gaze and pupil tracking" in optical.inner_text()
        arm = page.locator('#markers-layer .site-marker[data-site-id="wrist-emotibit"]')
        arm.dispatch_event("click")
        held = page.locator("#insp-devices li")
        assert held.count() == 1
        assert held.get_attribute("data-device-type") == "emotibit"
        assert held.get_attribute("data-integration") == "not_integrated"
        assert "Existing recordings can still be played back" in held.inner_text()
        wrist = page.locator('#markers-layer .site-marker[data-site-id="wrist-wearables"]')
        wrist.dispatch_event("click")
        imports = {
            "fitbit": "Google Health",
            "oura_ring": "Oura",
            "whoop_band": "WHOOP",
            "withings": "Withings",
        }
        for kind in imports:
            assert page.locator(f'#insp-devices li[data-device-type="{kind}"]').count() == 0
        assert page.locator('#insp-devices li[data-device-type="garmin"]').count() == 1
        marker = page.locator('#markers-layer .site-marker[data-site-id="surface-emg"]')
        marker.dispatch_event("click")
        devices = page.locator("#insp-devices li")
        assert devices.evaluate_all("els => els.map(el => el.dataset.deviceType)") == [
            "gforce_pro",
            "gforce_dual",
        ]
        for text in devices.all_text_contents():
            assert "raw EMG counts" in text and "Recording and playback are unavailable" in text

        page.locator('[data-status="works_today"]').click()
        pure_planned = {
            "forehead-fnirs",
            "face-expression",
            "arm-glucose",
            "wrist-apollo",
        }
        expected_works = {s.id for s in INTERFACE_SPECS} - pure_planned
        assert _visible_marker_ids() == expected_works
        assert _visible_row_count() == len(expected_works)
        assert set(_inventory_links(page, "works_today")) == expected_works
        eyes.dispatch_event("click")
        assert set(devices.evaluate_all("els => els.map(el => el.dataset.deviceType)")) == {
            "openbci_cyton",
            "openbci_cyton_daisy",
            "openbci_ganglion",
            "openbci_ganglion_native",
        }
        assert all("Raw EOG" in text for text in devices.all_text_contents())
        arm.dispatch_event("click")
        assert page.locator('#insp-devices li[data-device-type="emotibit"]').count() == 0
        assert page.locator('#insp-devices li[data-device-type="shimmer3_gsr_plus"]').count() == 1
        wrist.dispatch_event("click")
        assert devices.count() == len(imports)
        for kind, provider in imports.items():
            item = page.locator(f'#insp-devices li[data-device-type="{kind}"]')
            assert item.get_attribute("data-integration") == "adapter_implemented_unqualified"
            assert f"Settings → Integrations → {provider}" in item.inner_text()
            assert "No live device stream" in item.inner_text()

        page.locator('[data-status="all"]').click()
        assert len(_visible_marker_ids()) == len(INTERFACE_SPECS)
        assert _visible_row_count() == len(INTERFACE_SPECS)

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def _assert_manufacturer_link(row: Locator, dt: DeviceType, muse_s_note: str) -> None:
    """Verify the accessible product link and model note on a catalogue row."""
    mfr = MANUFACTURER_LINKS[dt]
    name = DEVICE_CATALOG[dt].display_name
    label = f"{name} — {mfr.manufacturer} ({MANUFACTURER_LINK_HINT})"
    link = row.get_by_role("link", name=label, exact=True)
    assert link.get_attribute("href") == mfr.url
    assert link.get_attribute("rel") == "noopener"
    assert link.get_attribute("target") == "_blank"
    assert MANUFACTURER_LINK_HINT in link.inner_text()
    if mfr.model_note:
        assert mfr.model_note in row.inner_text()
    if dt is DeviceType.MUSE_S:
        assert muse_s_note in row.inner_text()


def test_manufacturer_links_accessible_names_per_device_status_and_nav_links(
    public_page: Page, public_site_url: str
) -> None:
    """Real-product links carry accessible names, per-device statuses stay exact, nav links work."""
    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(browser, public_site_url)
    try:
        assert MANUFACTURER_DISCLAIMER in (page.locator("#inspector").text_content() or "")
        assert MANUFACTURER_DISCLAIMER in (page.locator(".table-section").text_content() or "")

        # Mixed-site not_integrated devices never claim an available adapter.
        mixed_planned = (
            DeviceType.EMOTIV_EPOC_X,
            DeviceType.EMOTIV_INSIGHT,
            DeviceType.FOCUSCALM,
            DeviceType.LIEF,
            DeviceType.HEARTMATH,
            DeviceType.SPIRE,
        )
        for dt in mixed_planned:
            assert DEVICE_CATALOG[dt].integration is IntegrationStatus.NOT_INTEGRATED

        # Polar Verity Sense carries the optical PMD adapter (implemented, unqualified) without ECG.
        assert (
            DEVICE_CATALOG[DeviceType.POLAR_VERITY].integration
            is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
        )

        imu = page.locator('#markers-layer .site-marker[data-site-id="head-imu"]')
        assert imu.locator(".callout-status").text_content() == "✓ Adapter · unverified"
        assert "hardware unverified" in (imu.locator("title").text_content() or "")

        # Scalp EEG inspector shows plain customer copy and expandable technical identifiers.
        page.locator('#markers-layer .site-marker[data-site-id="scalp-eeg"]').dispatch_event(
            "click"
        )
        scalp_marker = page.locator('#markers-layer .site-marker[data-site-id="scalp-eeg"]')
        visible_label = scalp_marker.locator(".callout-label").text_content()
        visible_status = scalp_marker.locator(".callout-status").text_content()
        assert visible_label and visible_status
        marker_button = page.get_by_role(
            "button", name=f"{visible_label} {visible_status}", exact=True
        )
        assert marker_button.and_(scalp_marker).count() == 1
        description_id = scalp_marker.get_attribute("aria-describedby")
        assert description_id
        assert "24 planned" in (page.locator(f"#{description_id}").text_content() or "")
        pieeg = page.locator('#insp-devices li[data-device-type="pieeg"]')
        assert pieeg.get_attribute("data-public-status") == "planned"
        detail = pieeg.locator(".device-detail").inner_text()
        assert "BrainFlow 5.24.0 loses EEG polarity" in detail
        emotiv_card = page.locator('#insp-devices li[data-device-type="emotiv_epoc_x"]')
        assert emotiv_card.get_attribute("data-public-status") == "planned"
        badge = emotiv_card.locator(".device-cat-status")
        assert badge.text_content() == "○ planned · not integrated yet"
        tech_summary = emotiv_card.locator("details.device-tech summary")
        tech_summary.click()
        assert emotiv_card.locator("details.device-tech").get_attribute("open") is not None
        assert "integration=not_integrated" in (
            emotiv_card.locator("details.device-tech code").text_content() or ""
        )

        # The inspector and directory must both retain the explicit Muse S Athena caveat.
        muse_s_note = "Muse S (Gen 2). Muse S Athena (board 67) supports file playback only."
        muse_s_card = page.locator('#insp-devices li[data-device-type="muse_s"]')
        assert muse_s_note in (muse_s_card.text_content() or "")

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
        links = _inventory_links(page)
        assert set(links) == {spec.id for spec in INTERFACE_SPECS}
        products: set[DeviceType] = set()
        non_products: set[DeviceType] = set()
        for route in sorted({href.split("#")[0] for href in links.values()}):
            response = page.goto(public_site_url + route)
            assert response is not None and response.status == 200
            assert MANUFACTURER_DISCLAIMER in page.locator("main").inner_text()
            for spec in INTERFACE_SPECS:
                if links[spec.id].split("#")[0] != route:
                    continue
                section = page.locator(f"section#site-{spec.id}")
                heading = (
                    f"{spec.site} · {spec.short_label}"
                    if spec.id in {"forehead-fnirs", "forehead-ppg"}
                    else spec.site
                )
                assert section.locator("h2").inner_text() == heading
                rows = section.locator(".dl > span")
                assert rows.count() == len(spec.catalog_devices) + len(spec.runtime_devices)
                for dt in spec.catalog_devices:
                    row = section.locator(f'.dl > span[data-dt="{dt.value}"]')
                    assert row.count() == 1
                    integration = DEVICE_CATALOG[dt].integration.value
                    assert row.get_attribute("data-integration") == integration
                    tier = _catalogue_tier(dt)
                    assert row.get_attribute("data-status") == tier
                    assert row.locator("b.dc").text_content() == " ".join(_INVENTORY_CHIPS[tier])
                    if tier == "planned":
                        assert "Adapter ready" not in (row.text_content() or "")
                    if dt in NON_PRODUCT_CATALOG_DEVICES:
                        non_products.add(dt)
                        if row.get_attribute("id"):
                            assert row.locator("a").get_attribute("href") == (
                                f"/sensory/devices/signals/#{dt.value}"
                            )
                        else:
                            assert row.locator("a").count() == 0
                        continue
                    if not row.get_attribute("id"):
                        assert row.locator("a").get_attribute("href") == f"#{dt.value}"
                        assert page.locator(f".dl > span#{dt.value}").count() == 1
                        continue
                    assert row.get_attribute("id") == dt.value
                    _assert_manufacturer_link(row, dt, muse_s_note)
                    products.add(dt)
                runtime = section.locator(".dl > span:not([data-dt])")
                assert runtime.count() == len(spec.runtime_devices)
                for idx, entry in enumerate(spec.runtime_devices):
                    row = runtime.nth(idx)
                    assert row.get_attribute("data-status") == entry.public_status
                    assert row.get_attribute("data-integration") == entry.integration
                    assert row.locator("b.dc").text_content() == " ".join(
                        _INVENTORY_CHIPS[entry.public_status]
                    )
            _assert_clean_audit(page, console_errors, page_errors, off_origin)
        assert products == set(MANUFACTURER_LINKS)
        assert non_products == NON_PRODUCT_CATALOG_DEVICES

        # Primary navigation and landing section both route cleanly to /sensory/.
        page.goto(public_site_url + "/", wait_until="networkidle")
        page.locator('#primary-navigation a[href="/sensory/"]').click()
        page.wait_for_url("**/sensory/")
        assert (
            page.locator('#primary-navigation a[href="/sensory/"]').get_attribute("aria-current")
            == "page"
        )
        page.goto(public_site_url + "/", wait_until="networkidle")
        page.locator('#sensory-map a[href="/sensory/"]').click()
        page.wait_for_url("**/sensory/")

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_all_five_loops_step_in_order_and_live_preview_states_render(
    public_page: Page, public_site_url: str
) -> None:
    """All 5 loops walk Measure -> Decide -> Act cleanly, and live scenarios show refused states."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url
    )
    try:
        loop_buttons = page.locator("#loop-list .loop-btn")
        assert loop_buttons.count() == len(LOOP_SPECS)

        for idx, loop in enumerate(LOOP_SPECS):
            loop_buttons.nth(idx).click()
            assert not page.locator("#loop-stepper").is_hidden()
            assert page.locator("#stepper-gate").text_content() == loop.gate
            assert page.locator("#loop-layer .ln-title").text_content() == loop.decision_title
            for step_idx, expected_text in enumerate(loop.steps):
                page.locator(f'.step-tab[data-step="{step_idx}"]').click()
                assert page.locator("#stepper-text").text_content() == expected_text
            if loop.id == "rsa-01hz":
                assert page.locator("#loop-tracks-layer path.lt").count() >= 1

        page.locator("#clear-loop-btn").click()
        assert page.locator("#loop-stepper").is_hidden()
        assert page.locator("#loop-layer").inner_html() == ""

        page.locator("#mode-app-btn").click()
        assert not page.locator("#live-bar").is_hidden()
        assert page.locator("#markers-layer .site-marker.live-active").count() == 4

        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        assert page.locator("#markers-layer .site-marker.live-refused").count() == 3
        assert "bluetooth_a2dp_refused" in (page.locator("#insp-note").text_content() or "")
        assert "REFUSED" in (page.locator("#wave-stamp").text_content() or "")

        page.locator('.scenario-btn[data-scenario="sim_demo"]').click()
        sim_eeg = '#markers-layer .site-marker[data-site-id="scalp-eeg"].status-simulated'
        sim_ecg = '#markers-layer .site-marker[data-site-id="chest-ecg"].status-simulated'
        assert page.locator(sim_eeg).count() == 1
        assert page.locator(sim_ecg).count() == 1

        page.locator("#mode-site-btn").click()
        assert page.locator("#live-bar").is_hidden()

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_keyboard_only_navigation_theme_sync_reduced_motion_and_mobile_390(
    public_page: Page, public_site_url: str
) -> None:
    """Keyboard alone operates the map; theme syncs; reduced motion stops animation; 390px fits."""
    browser = _browser_from_page(public_page)

    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900, reduced_motion="no-preference"
    )
    try:
        first_marker = page.locator("#markers-layer .site-marker").first
        first_id = first_marker.get_attribute("data-site-id")
        first_marker.focus()
        page.keyboard.press("Enter")
        assert page.locator("#insp-title").text_content() == INTERFACE_SPECS[0].modality

        page.keyboard.press("ArrowRight")
        active_id = page.evaluate("document.activeElement?.getAttribute('data-site-id')")
        assert active_id == INTERFACE_SPECS[1].id and active_id != first_id
        assert page.locator("#insp-title").text_content() == INTERFACE_SPECS[1].modality

        page.keyboard.press("ArrowLeft")
        assert page.evaluate("document.activeElement?.getAttribute('data-site-id')") == first_id

        loop_btn = page.locator("#loop-list .loop-btn").first
        loop_btn.focus()
        page.keyboard.press("Enter")
        assert not page.locator("#loop-stepper").is_hidden()
        decide_tab = page.locator('.step-tab[data-step="1"]')
        decide_tab.focus()
        page.keyboard.press("Enter")
        assert decide_tab.get_attribute("aria-pressed") == "true"

        read_var = (
            "name => getComputedStyle(document.documentElement).getPropertyValue(name).trim()"
        )
        dark_bg = page.evaluate(read_var, "--bg-primary")
        dark_dir = page.evaluate(read_var, "--dir-measure")
        page.locator(".theme-toggle").click()
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
        light_bg = page.evaluate(read_var, "--bg-primary")
        light_dir = page.evaluate(read_var, "--dir-measure")
        assert light_bg != dark_bg
        assert light_dir != dark_dir

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    rm_page, rm_console, rm_errors, rm_off = _open_audited_page(
        browser, public_site_url, width=1440, height=900, reduced_motion="reduce"
    )
    try:
        assert rm_page.evaluate("document.documentElement.getAttribute('data-motion')") == "reduced"
        rm_page.locator("#mode-app-btn").click()
        pulse_anim = rm_page.locator(".site-marker.live-active .live-pulse").first.evaluate(
            "el => getComputedStyle(el).animationName"
        )
        assert pulse_anim == "none"
        assert rm_page.locator("#loop-layer .pk").count() == 0

        rm_page.locator("#loop-play-btn").click()
        assert rm_page.locator("#loop-play-btn").get_attribute("aria-pressed") == "false"

        _assert_clean_audit(rm_page, rm_console, rm_errors, rm_off)
    finally:
        rm_page.context.close()

    mob_page, mob_console, mob_errors, mob_off = _open_audited_page(
        browser, public_site_url, width=390, height=844, reduced_motion="reduce"
    )
    try:
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        mob_page.locator("#mode-app-btn").click()
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        _assert_clean_audit(mob_page, mob_console, mob_errors, mob_off)
    finally:
        mob_page.context.close()

    nojs_ctx = browser.new_context(
        java_script_enabled=False, viewport={"width": 390, "height": 844}
    )
    try:
        nojs_page = nojs_ctx.new_page()
        nojs_page.goto(public_site_url + "/sensory/", wait_until="load")
        assert nojs_page.locator("#inventory-tbody tr").count() == len(INTERFACE_SPECS)
        assert nojs_page.locator("#polar_h10").count() == 1
        assert nojs_page.locator("#loop-sws-plas").count() == 1
        assert nojs_page.evaluate("document.documentElement.scrollWidth") <= 390
        nojs_page.goto(public_site_url + "/sensory/#polar_h10")
        target = nojs_page.locator(".device-targets > a#polar_h10:target")
        assert target.is_visible()
        href = target.get_attribute("href")
        assert href and href.startswith("/sensory/devices/") and href.endswith("#polar_h10")
        target.press("Enter")
        nojs_page.wait_for_url(public_site_url + href)
        assert nojs_page.locator('.dl > span[data-dt="polar_h10"]:target').is_visible()
        assert nojs_page.evaluate("document.documentElement.scrollWidth") <= 390
    finally:
        nojs_ctx.close()


def _assert_generated_dossier(page: Page, device: str) -> None:
    """Check the visible stage, public reference and metrics for this adapter."""
    row = page.locator(f'#device-cards [data-dossier-device="{device}"]')
    row.locator("summary").click()
    text = row.inner_text()
    assert "Pending physical bench unit" not in text
    assert "null" not in text and "undefined" not in text
    link = row.locator("a")
    if device == "polar_h10":
        assert "jitter 0 ms" in text and "loss 0%" in text
        assert "p50 Not reported" in text and "p99 Not reported" in text
        assert link.get_attribute("href") == "/reliability/#sample"
    elif device == "muse_s":
        assert "Record published" in text
        assert link.get_attribute("href") == "https://example.invalid/bench"
    else:
        assert link.count() == 0
        if device == "muse_2":
            assert "2026-12-02" in text
        elif device == "fitbit":
            assert "Not applicable to saved records" in text


def test_receipts_and_bench_values_in_the_generated_site(public_page: Page, tmp_path: Path) -> None:
    """Render four evidence states through the publisher, HTTP and the real card scripts."""
    site = Path(__file__).resolve().parents[2] / "docs/site"
    records = {
        DeviceType.MUSE_2: QualificationRecord(unit_received_date="2026-12-02"),
        DeviceType.MUSE_S: QualificationRecord(record_url="https://example.invalid/bench"),
        DeviceType.POLAR_H10: QualificationRecord(
            unit_received_date="2026-12-04",
            record_url="/reliability/#sample",
            qualified=True,
            evidence_sha256="a" * 64,
            jitter_ms=0,
            packet_loss_pct=0.0,
        ),
        DeviceType.FITBIT: QualificationRecord(
            unit_received_date="2026-12-04",
            record_url="/reliability/#ignored",
            qualified=True,
            evidence_sha256="b" * 64,
        ),
    }
    build(tmp_path, records=records)
    for folder in ("assets", "css", "fonts"):
        (tmp_path / folder).symlink_to(site / folder, target_is_directory=True)
    for script in (site / "js").iterdir():
        if script.name != "sensory-data.js":
            (tmp_path / "js" / script.name).symlink_to(script, target_is_directory=script.is_dir())

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        page, console, errors, external = _open_audited_page(
            _browser_from_page(public_page),
            f"http://127.0.0.1:{server.server_port}",
            reduced_motion="reduce",
        )
        try:
            for _ in range((len(DEVICE_CATALOG) - 1) // 24):
                page.locator("#dir-more-btn").click()
            dossiers = page.locator("#device-cards details.qual-dossier")
            assert dossiers.count() == len(DEVICE_CATALOG)
            for device in ("muse_2", "muse_s", "polar_h10", "fitbit", "synthetic_eeg"):
                _assert_generated_dossier(page, device)
            _assert_clean_audit(page, console, errors, external)
        finally:
            page.context.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
        assert not thread.is_alive()


def test_device_guide_compatibility_facets_research_role_and_deep_links(
    public_page: Page, public_site_url: str
) -> None:
    """Verify Addendum 4A: compat matrix, goals, 7 facets, ladder, researchers, and deep links."""
    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(browser, public_site_url)
    try:
        # 1. Compatibility matrix sits ABOVE goal selector and shows Safari/iOS No clearly.
        compat_top = page.locator("#compatibility").bounding_box()
        goals_top = page.locator("#device-guide").bounding_box()
        assert compat_top is not None and goals_top is not None
        assert compat_top["y"] < goals_top["y"]
        assert "Safari" in (page.locator("#compatibility").text_content() or "")
        ios_note = page.locator("#compatibility #ios-ble-workaround-note")
        assert ios_note.count() == 1 and ios_note.is_visible()
        ios_note_text = ios_note.text_content() or ""
        assert "Bluefy" in ios_note_text and "WebBLE" in ios_note_text
        assert "neither endorsed nor verified by Fluctara" in ios_note_text
        assert "server macro pacing" in ios_note_text

        # 2. Goal selector recommends ONLY works_today devices across every goal tab.
        goal_btns = page.locator("#goal-tabs .goal-btn")
        assert goal_btns.count() == 5
        for idx in range(goal_btns.count()):
            goal_btns.nth(idx).click()
            rec_statuses = set(
                page.locator("#goal-results .goal-rec-grid .dev-card").evaluate_all(
                    "els => els.map(e => e.getAttribute('data-public-status'))"
                )
            )
            assert rec_statuses <= {"works_today"}
            movesense = '#goal-results .goal-rec-grid [data-device-type^="movesense_"]'
            assert page.locator(movesense).count() == 0

        # 3. Search, 7 facets, qualification ladder, Device -> Loop, and pagination work.
        assert page.locator("#device-cards .dev-card").count() == 24
        page.locator("#dir-more-btn").click()
        assert page.locator("#device-cards .dev-card").count() == 48
        page.locator("#dir-more-btn").click()
        assert page.locator("#device-cards .dev-card").count() == 72
        page.locator("#dir-more-btn").click()
        assert page.locator("#device-cards .dev-card").count() == len(DEVICE_CATALOG) == 82
        for model in (
            "synchroni_trio",
            "synchroni_octo",
            "ob5000max",
            "synchroni_neo",
            "synchroni_uno",
            "ob3000",
        ):
            recording = page.locator(f'#device-cards .dev-card[data-device-type="{model}"]')
            assert recording.get_attribute("data-public-status") == "planned"
            assert "Local file replay only" in recording.inner_text()
            assert "Live connection disabled" in recording.inner_text()
        for model, width in (("neuropawn_knight", 21), ("neuropawn_knight_imu", 57)):
            knight = page.locator(f'#device-cards .dev-card[data-device-type="{model}"]')
            assert knight.get_attribute("data-public-status") == "works_today"
            assert f"{width}-byte" in knight.inner_text()
            assert "125 Hz" in knight.inner_text()
            assert "1/4 · Adapter implemented" in knight.inner_text()
        for model in (
            "mentalab_explore_4",
            "mentalab_explore_8",
            "mentalab_explore_plus_8",
            "mentalab_explore_plus_32",
        ):
            recorder = page.locator(f'#device-cards .dev-card[data-device-type="{model}"]')
            assert recorder.get_attribute("data-public-status") == "works_today"
            assert "250 Hz" in recorder.inner_text()
        for model in ("muse_s_bled", "muse_2_bled"):
            dongle = page.locator(f'#device-cards .dev-card[data-device-type="{model}"]')
            assert dongle.get_attribute("data-public-status") == "works_today"
            assert "BLED112" in dongle.inner_text()
            assert "1/4 · Adapter implemented" in dongle.inner_text()
        assert page.locator("#dir-more-btn").is_hidden()
        eego = page.locator('#device-cards .dev-card[data-device-type^="ant_neuro_ee_"]')
        assert eego.count() == 14
        assert eego.locator(".loop-chip").count() == 0
        for card in eego.all():
            assert card.get_attribute("data-public-status") == "planned"
            assert "volts or ohms" in card.locator(".mn").inner_text()
            repeated = card.get_attribute("data-device-type") in {
                "ant_neuro_ee_215",
                "ant_neuro_ee_225",
            }
            assert ("row 55" in (card.locator(".dev-card-detail").text_content() or "")) == repeated
        pieeg = page.locator('#device-cards .dev-card[data-device-type="pieeg"]')
        assert pieeg.get_attribute("data-public-status") == "planned"
        assert pieeg.locator(".loop-chip").count() == 0
        assert "Recording and playback are unavailable" in pieeg.locator(".mn").inner_text()
        polar_card = page.locator('#device-cards .dev-card[data-device-type="polar_h10"]')
        assert "1/4 · Adapter implemented" in (polar_card.text_content() or "")
        assert "0.1 Hz RSA" in (polar_card.text_content() or "")

        page.locator("#facet-modality").select_option(label="Surface EMG")
        cards = page.locator("#device-cards .dev-card")
        assert set(cards.evaluate_all("els => els.map(el => el.dataset.deviceType)")) == {
            "callibri_emg",
            "gforce_pro",
            "gforce_dual",
        }
        page.locator("#facet-status").select_option("planned")
        page.locator("#facet-platform").select_option(label="Windows (planned)")
        page.locator("#facet-manufacturer").select_option("OYMotion")
        assert cards.count() == 2
        assert cards.locator(".loop-chip").count() == 0
        assert all("raw EMG counts" in text for text in cards.all_text_contents())
        for card in cards.all():
            detail = card.locator(".dev-card-detail").text_content() or ""
            assert ("32-byte" in detail) == (
                card.get_attribute("data-device-type") == "gforce_dual"
            )
        page.locator("#facet-status").select_option("works_today")
        assert cards.count() == 0
        page.locator("#facet-reset").click()

        page.locator("#facet-manufacturer").select_option("Movesense")
        assert set(cards.evaluate_all("els => els.map(el => el.dataset.deviceType)")) == {
            "movesense_hr2",
            "movesense_flash",
        }
        assert cards.locator(".loop-chip").count() == 0
        for card in cards.all():
            assert card.get_attribute("data-public-status") == "planned"
            assert "GSP browser pairing is unavailable" in (card.text_content() or "")
        page.locator("#facet-reset").click()

        page.locator("#facet-status").select_option("works_today")
        assert page.locator("#device-cards .dev-card").count() == 24
        page.locator("#dir-more-btn").click()
        assert page.locator("#device-cards .dev-card").count() == 38
        assert page.locator('#device-cards [data-device-type^="movesense_"]').count() == 0
        assert page.locator('#device-cards [data-device-type="emotibit"]').count() == 0
        for kind, provider in (
            ("fitbit", "Google Health"),
            ("oura_ring", "Oura"),
            ("whoop_band", "WHOOP"),
            ("withings", "Withings"),
        ):
            card = page.locator(f'#device-cards .dev-card[data-device-type="{kind}"]')
            assert f"{provider} (cloud import)" in card.inner_text()
            assert card.locator(".loop-chip").count() == 0
            dossier = card.locator("details.qual-dossier")
            dossier.locator("summary").click()
            assert f"{provider} saved records only. No live signal." in dossier.inner_text()
            assert "Not applicable to saved records." in dossier.inner_text()
            assert "jitter" not in dossier.inner_text()
            assert "Pending physical bench unit" not in dossier.inner_text()
        page.locator("#facet-manufacturer").select_option("OpenBCI")
        assert page.locator("#device-cards .dev-card").count() == 4
        page.locator("#guide-search").fill("cyton")
        assert page.locator("#device-cards .dev-card").count() == 2
        page.locator("#facet-reset").click()
        assert page.locator("#device-cards .dev-card").count() == 24

        # 4. "For researchers" & confirmed "Missing your device?" mailto CTA.
        res_text = page.locator("#for-researchers").text_content() or ""
        assert "BIDS-EEG v1.9.0" in res_text and "LSL" in res_text
        missing_href = page.locator("#missing-device a.cta-btn").get_attribute("href")
        assert missing_href == "mailto:protoscience@anulum.li?subject=Fluctara%20device%20request"

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    # 5. Deep links: #<device-type>, hyphen alias (#polar-h10), and #loop-<id>.
    dl_page, dl_con, dl_err, dl_off = _open_audited_page(browser, public_site_url)
    try:
        dl_page.goto(public_site_url + "/sensory/#polar-h10", wait_until="networkidle")
        assert (
            dl_page.locator(
                '#device-cards .dev-card.is-deep-target[data-device-type="polar_h10"]'
            ).count()
            == 1
        )
        assert "ECG" in (dl_page.locator("#insp-title").text_content() or "")

        dl_page.goto(public_site_url + "/sensory/#loop-sws-plas", wait_until="networkidle")
        assert not dl_page.locator("#loop-stepper").is_hidden()
        gate = dl_page.locator("#stepper-gate").inner_text()
        assert "Sensor to ear ≤ 40 ms" in gate
        assert "acoustic loopback < 40 ms when used" in gate
        assert "Bluetooth A2DP refused" in gate

        _assert_clean_audit(dl_page, dl_con, dl_err, dl_off)
    finally:
        dl_page.context.close()


_EEG_LABEL_AUDIT_JS = r"""() => {
  const svg = document.getElementById('eeg-1020-svg');
  const m = svg.getScreenCTM();
  const scale = Math.sqrt(Math.abs(m.a * m.d - m.b * m.c));
  const labels = [...svg.querySelectorAll('.eeg-node text')];
  const boxes = labels.map(t => [t.getBoundingClientRect(),
                                 t.parentElement.querySelector('circle').getBoundingClientRect()]);
  let outside = 0;
  let overlaps = 0;
  boxes.forEach(([b, disc], i) => {
    if (b.left < disc.left - 0.5 || b.right > disc.right + 0.5) outside += 1;
    boxes.slice(i + 1).forEach(([o]) => {
      const apartX = b.right <= o.left || o.right <= b.left;
      const apartY = b.bottom <= o.top || o.bottom <= b.top;
      if (!apartX && !apartY) overlaps += 1;
    });
  });
  const sizes = labels.map(t => parseFloat(getComputedStyle(t).fontSize) * scale);
  return {count: labels.length, minPx: Math.min(...sizes), outside, overlaps,
          right: svg.getBoundingClientRect().right};
}"""


def _assert_eeg_labels_legible(page: Page, montage: str, viewport_width: int) -> None:
    """Assert that every labelled electrode of ``montage`` reads at 12 px or more.

    The labels sit inside their discs, never overlap each other, and the figure
    stays inside the viewport.
    """
    audit = page.evaluate(_EEG_LABEL_AUDIT_JS)
    assert audit["count"] > 0, f"{montage}: no electrode labels"
    assert audit["minPx"] >= 12.0, f"{montage} at {viewport_width}px: label {audit['minPx']:.2f}px"
    assert audit["outside"] == 0, f"{montage}: {audit['outside']} labels outside their discs"
    assert audit["overlaps"] == 0, f"{montage}: {audit['overlaps']} overlapping labels"
    assert audit["right"] <= viewport_width, f"{montage}: figure ends at {audit['right']}px"


def test_dominant_clinical_anatomy_body_variants_notes_and_eeg_10_20(
    public_page: Page, public_site_url: str
) -> None:
    """Verify Addendum 4B: dominant layout, >=12px callouts, variants, notes, EEG 10-20, 390px."""
    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900
    )
    try:
        # 1. Dominant above-the-fold layout: atlas wider than 1240px text column & above fold.
        atlas_box = page.locator("#body-atlas").bounding_box()
        stage_box = page.locator("#body-atlas .stage-card").bounding_box()
        compat_box = page.locator("#compatibility").bounding_box()
        assert atlas_box is not None and stage_box is not None and compat_box is not None
        assert atlas_box["width"] > 1240, f"expected wide atlas >1240px, got {atlas_box['width']}"
        assert stage_box["y"] < 420, f"expected figure above fold, got y={stage_box['y']}"
        assert stage_box["width"] / atlas_box["width"] >= 0.55
        assert atlas_box["y"] < compat_box["y"]

        # Rendered SVG callout labels must measure >= 12px on desktop.
        label_height = page.locator("#markers-layer .callout-label").first.evaluate(
            "el => el.getBoundingClientRect().height"
        )
        assert label_height >= 12.0, f"callout label rendered height {label_height} < 12px"

        # 2. Visitor-chosen figure & proportion selector + safe localStorage persistence.
        assert page.locator("#body-svg").get_attribute("data-figure") == "neutral"
        neutral_d = page.locator("#body-sil").get_attribute("d")
        page.locator('.fig-btn[data-figure="female"]').click()
        page.locator('.prop-btn[data-proportion="compact"]').click()
        assert page.locator("#body-svg").get_attribute("data-figure") == "female"
        assert page.locator("#body-svg").get_attribute("data-proportion") == "compact"
        assert page.locator("#body-sil").get_attribute("d") != neutral_d
        assert "Inframammary" in (page.locator("#figure-alt-readout").text_content() or "")
        assert "inframammary" in (page.locator("#body-svg").get_attribute("aria-label") or "")
        female_strap = page.locator("#chest-strap-line").get_attribute("d") or ""
        assert "268" in female_strap
        first_place = page.locator("#placement-notes-list li").first.text_content() or ""
        assert "Kligfield" in first_place and "inframammary" in first_place.lower()

        # Reload preserves visitor-chosen localStorage preference cleanly.
        page.reload(wait_until="networkidle")
        assert page.locator("#body-svg").get_attribute("data-figure") == "female"
        assert page.locator("#body-svg").get_attribute("data-proportion") == "compact"

        # Male + broad variant switches cleanly.
        page.locator('.fig-btn[data-figure="male"]').click()
        page.locator('.prop-btn[data-proportion="broad"]').click()
        assert page.locator("#body-svg").get_attribute("data-figure") == "male"
        assert "lower-sternum" in (page.locator("#body-svg").get_attribute("aria-label") or "")

        # 3. Cited physiology notes (notes only) & explicit GDPR Article 9 boundary flag.
        anat_text = page.locator("#anatomy-reference").text_content() or ""
        assert "GDPR Article 9" in anat_text and "no cycle tracking" in anat_text.lower()
        assert "Koenig & Thayer (2016)" in anat_text
        assert "Schmalenberger" in anat_text
        assert "Baker et al. (2020)" in anat_text
        assert "Behan & Wenninger (2008)" in anat_text
        assert "Wunderlin et al. (2021)" in anat_text
        assert "Harlow et al. (2023)" in anat_text
        assert "10.3389/frsle.2023.1082253" in anat_text

        # 4. Per-device manufacturer-cited EEG 10-20 overlays across all 7 headsets.
        expected_montages = {
            "muse_2": {"TP9", "AF7", "AF8", "TP10"},
            "muse_s": {"TP9", "AF7", "AF8", "TP10"},
            "neurosity_crown": {"CP3", "C3", "F5", "PO3", "PO4", "F6", "C4", "CP4"},
            "openbci_cyton": set(DEVICE_CATALOG[DeviceType.OPENBCI_CYTON].channel_map),
            "openbci_cyton_daisy": set(DEVICE_CATALOG[DeviceType.OPENBCI_CYTON_DAISY].channel_map),
            "openbci_ganglion_native": set(
                DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION_NATIVE].channel_map
            ),
            "openbci_ganglion": set(DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION].channel_map),
            "unicorn_hybrid_black": {"Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"},
        }
        for dt_val, expected_sites in expected_montages.items():
            page.locator(f'.eeg-btn[data-montage="{dt_val}"]').click()
            active_sites = set(
                page.locator("#eeg-1020-svg .eeg-node.is-active").evaluate_all(
                    "els => els.map(e => e.getAttribute('data-electrode'))"
                )
            )
            assert active_sites == expected_sites, f"{dt_val}: {active_sites} != {expected_sites}"
            _assert_eeg_labels_legible(page, dt_val, 1440)
        page.locator('.eeg-btn[data-montage="muse_s"]').click()
        assert "Athena has not been tested" in (page.locator("#eeg-meta").text_content() or "")

        # Light theme toggles cleanly alongside new 4B panels.
        page.locator(".theme-toggle").click()
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    # 5. Redesigned mobile 390px layout: cropped figure, mobile site pills, zero overflow.
    mob_page, mob_con, mob_err, mob_off = _open_audited_page(
        browser, public_site_url, width=390, height=844, reduced_motion="reduce"
    )
    try:
        assert mob_page.locator("#body-svg").get_attribute("viewBox") == "24 22 412 714"
        assert mob_page.locator("#mobile-site-strip .mob-site-btn").count() == len(INTERFACE_SPECS)
        mob_page.locator('#mobile-site-strip .mob-site-btn[data-mob-site="scalp-eeg"]').click()
        assert mob_page.locator("#insp-title").text_content() == "EEG"
        mob_page.locator('.fig-btn[data-figure="female"]').click()
        for dt_val in expected_montages:
            mob_page.locator(f'.eeg-btn[data-montage="{dt_val}"]').click()
            _assert_eeg_labels_legible(mob_page, dt_val, 390)
        mob_page.locator('.eeg-btn[data-montage="neurosity_crown"]').click()
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        _assert_clean_audit(mob_page, mob_con, mob_err, mob_off)
    finally:
        mob_page.context.close()


_GEOMETRY_AUDIT_JS = r"""(scaleX) => {
  const svg = document.getElementById('body-svg');
  const sil = document.getElementById('body-sil');
  const toScr = (el, x, y) => {
    const p = new DOMPoint(x, y).matrixTransform(el.getScreenCTM());
    return [p.x, p.y];
  };
  const vis = el => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return false;
    for (let e = el; e && e !== svg; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.2) {
        return false;
      }
    }
    return true;
  };
  const markers = [...document.querySelectorAll('#markers-layer > g.site-marker')]
    .filter(vis)
    .map(g => {
      const line = g.querySelector('.callout-line');
      const pts = line
        ? line.getAttribute('points').trim().split(/\s+/)
            .map(s => s.split(',').map(Number))
            .map(([x, y]) => toScr(line, x, y))
        : [];
      const centers = [...g.querySelectorAll('.marker-hit')].map(h => {
        const cx = parseFloat(h.getAttribute('cx'));
        const cy = parseFloat(h.getAttribute('cy'));
        const localX = 230 + (cx - 230) / scaleX;
        return {
          scr: toScr(h, cx, cy),
          inside: sil ? sil.isPointInFill(new DOMPoint(localX, cy)) : null,
        };
      });
      return {
        id: g.getAttribute('data-site-id'),
        c: centers[0].scr,
        centers,
        pts,
        isHead: g.classList.contains('is-head-marker'),
      };
    });
  const segs = m => m.pts.slice(1).map((p, i) => [m.pts[i], p]);
  const cross = ([a, b], [c, d]) => {
    const o = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    return (o(c, d, a) * o(c, d, b) < 0) && (o(a, b, c) * o(a, b, d) < 0);
  };
  const distSeg = (p, [a, b]) => {
    const dx = b[0] - a[0], dy = b[1] - a[1], len2 = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2));
    return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
  };
  const k = svg.getScreenCTM().a;
  const crossings = [];
  const overMarkers = [];
  for (let i = 0; i < markers.length; i++) {
    for (let j = i + 1; j < markers.length; j++) {
      for (const s of segs(markers[i])) {
        for (const t of segs(markers[j])) {
          if (cross(s, t)) crossings.push([markers[i].id, markers[j].id]);
        }
      }
    }
  }
  for (const m of markers) {
    for (const o of markers) {
      if (o === m) continue;
      const ringPx = (o.isHead ? 11.5 * 0.68 : 11.5) * k + 2;
      for (const oc of o.centers) {
        if (segs(m).some(s => distSeg(oc.scr, s) < ringPx
            && Math.hypot(oc.scr[0] - m.c[0], oc.scr[1] - m.c[1]) > 1)) {
          overMarkers.push([m.id, o.id]);
          break;
        }
      }
    }
  }
  const texts = [...svg.querySelectorAll('text')]
    .filter(vis)
    .filter(t => t.textContent.trim())
    .filter(t => !t.classList.contains('marker-glyph'));
  const boxes = texts.map(t => ({ t: t.textContent.trim(), r: t.getBoundingClientRect() }));
  const overlaps = [];
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i].r, b = boxes[j].r;
      if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1
          && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) {
        overlaps.push([boxes[i].t, boxes[j].t]);
      }
    }
  }
  const sr = svg.getBoundingClientRect();
  return {
    markers: markers.length,
    crossings,
    overMarkers,
    overlaps,
    outside: markers.filter(m => m.centers.some(c => c.inside === false)).map(m => m.id),
    clipped: boxes.filter(b => b.r.left < sr.left - 2 || b.r.right > sr.right + 2).map(b => b.t),
  };
}"""


def test_body_figure_v2_geometry_and_table_semantics_across_all_18_states(
    public_page: Page, public_site_url: str
) -> None:
    """Assert 0 crossings, 0 over-markers, 0 overlaps, 0 outside across all 18 figure states."""
    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900
    )
    try:
        # F4 table semantics: both tables expose captions, col headers, and row headers.
        assert page.locator("#compatibility table caption").count() == 1
        assert page.locator('#compatibility tbody th[scope="row"]').count() == 6
        assert page.locator(".table-section .sensory-table caption").count() == 1
        assert page.locator('#inventory-tbody th[scope="row"]').count() == len(INTERFACE_SPECS)

        # 3 figure variants x 3 frame proportions x 2 anatomical views = 18 combinations.
        for fig_id in ("neutral", "female", "male"):
            page.locator(f'.fig-btn[data-figure="{fig_id}"]').click()
            for prop_id, scale_x in (("standard", 1.0), ("compact", 0.92), ("broad", 1.08)):
                page.locator(f'.prop-btn[data-proportion="{prop_id}"]').click()
                for view_id, expected_count in (("front", 20), ("back", 11)):
                    page.locator(f"#view-{view_id}-btn").click()
                    report = page.evaluate(_GEOMETRY_AUDIT_JS, scale_x)
                    ctx = f"{fig_id}/{prop_id}/{view_id}"
                    assert report["markers"] == expected_count, f"{ctx}: {report}"
                    assert report["crossings"] == [], f"{ctx} crossings: {report['crossings']}"
                    assert report["overMarkers"] == [], f"{ctx} over: {report['overMarkers']}"
                    assert report["overlaps"] == [], f"{ctx} overlaps: {report['overlaps']}"
                    assert report["outside"] == [], f"{ctx} outside: {report['outside']}"
                    assert report["clipped"] == [], f"{ctx} clipped: {report['clipped']}"

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_the_scroll_end_wait_ignores_an_end_that_leaves_the_page_where_it_was(
    public_page: Page, public_site_url: str
) -> None:
    """A stale ``scrollend`` cannot release the wait; the end of a scroll that moves does.

    The page has just been scrolled to 2,200 px, as before the Loops-pill repeat click, and a
    ``scrollend`` arrives while it stays there: the wait must still hold.
    """
    browser = _browser_from_page(public_page)
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        page = context.new_page()
        page.goto(f"{public_site_url}/sensory/", wait_until="load")
        page.evaluate("window.scrollTo({ top: 2200, behavior: 'instant' })")
        _arm_scroll_end_wait(page)
        page.evaluate("window.dispatchEvent(new Event('scrollend'))")
        assert page.evaluate("window.__fluctaraScrollEnded") is False
        page.evaluate("window.scrollTo({ top: 400, behavior: 'smooth' })")
        _wait_for_scroll_end(page)
        assert page.evaluate("window.scrollY") == 400
    finally:
        context.close()


def test_animated_closed_loop_choreography_display_font_and_mobile_ergonomics(
    public_page: Page, public_site_url: str
) -> None:
    """Verify display font, zero-inline heading motion, 5 animated loops, and mobile folds."""
    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900, reduced_motion="no-preference"
    )
    try:
        page.evaluate("() => document.fonts.ready")
        page.wait_for_function(
            "() => document.querySelector('h1.fx')?.classList.contains('fx-done')",
            timeout=120_000,
        )
        assert page.evaluate("() => document.fonts.check('16px \"Audiowide\"')") is True
        assert page.locator("main [style]").count() == 0

        for loop in LOOP_SPECS:
            page.locator(f"#loop-{loop.id}").click()
            # A beat can be between packets. A trailing dot starts transparent
            # and becomes visible only when the animation advances.
            metrics = page.wait_for_function(
                """loopId => {
                    const active = document.getElementById('loop-' + loopId);
                    if (active?.getAttribute('aria-pressed') !== 'true') return false;
                    const dots = [...document.querySelectorAll('#loop-layer .pk-dot:not(.pk-0)')];
                    const maxOp = dots.reduce(
                        (m, d) => Math.max(m, parseFloat(getComputedStyle(d).opacity) || 0), 0
                    );
                    if (maxOp <= 0.05) return false;
                    const tr = document.getElementById('loop-tracks-layer');
                    const mk = document.getElementById('markers-layer');
                    return {
                        tracks: document.querySelectorAll('#loop-tracks-layer path.lt').length,
                        nodes: document.querySelectorAll('#loop-layer .loop-node').length,
                        maxOp,
                        rhythm: (document.getElementById('stepper-rhythm')?.textContent || ''),
                        tracksBeforeMarkers: Boolean(
                            tr && mk && (tr.compareDocumentPosition(mk) & 4)
                        ),
                    };
                }""",
                arg=loop.id,
                timeout=120_000,
            ).json_value()
            assert metrics["tracks"] >= 2, f"{loop.id}: {metrics}"
            assert metrics["nodes"] == 1, f"{loop.id}: {metrics}"
            assert metrics["maxOp"] > 0.05, f"{loop.id}: {metrics}"
            assert metrics["rhythm"].strip(), f"{loop.id}: missing rhythm caption"
            assert metrics["tracksBeforeMarkers"] is True

        # Desktop Loops pill clears sticky jump bar on both first click and repeat click.
        loops_pill = page.locator('#sensory-jump-bar a[href="#loop-list"]')
        _click_and_wait_for_scroll_end(page, loops_pill)
        assert page.evaluate("window.location.hash") == "#loop-list"
        d_jump_bottom, d_loop_top = _jump_bar_bottom_and_loop_list_top(page)
        assert d_jump_bottom - 1 <= d_loop_top < 900, (
            f"desktop #loop-list first click top {d_loop_top} vs jump bar {d_jump_bottom}"
        )
        page.evaluate("window.scrollTo({ top: 2200, behavior: 'instant' })")
        assert page.locator("#loop-list").evaluate("el => el.getBoundingClientRect().top") < 0
        _click_and_wait_for_scroll_end(page, loops_pill)
        d_jump_bottom_repeat, d_loop_top_repeat = _jump_bar_bottom_and_loop_list_top(page)
        assert d_jump_bottom_repeat - 1 <= d_loop_top_repeat < 900, (
            f"desktop #loop-list repeat click top {d_loop_top_repeat} "
            f"vs jump bar {d_jump_bottom_repeat}"
        )

        # Switching figure & proportion keeps active loop rendered without errors.
        page.locator('.fig-btn[data-figure="female"]').click()
        page.locator('.prop-btn[data-proportion="broad"]').click()
        assert page.locator("#loop-tracks-layer path.lt").count() >= 2
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    mob_page, mob_con, mob_err, mob_off = _open_audited_page(
        browser, public_site_url, width=390, height=844, reduced_motion="reduce"
    )
    try:
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        mob_height = mob_page.evaluate("document.documentElement.scrollHeight")
        assert mob_height <= 12_000, f"expected mobile /sensory/ <= 12000px, got {mob_height}"
        assert mob_page.locator("#sensory-jump-bar a").count() == 7
        assert mob_page.locator("#compatibility details.mobile-fold").evaluate("el => el.open") is (
            False
        )
        mob_page.locator('#sensory-jump-bar a[href="#compatibility"]').click()
        assert mob_page.locator("#compatibility details.mobile-fold").evaluate("el => el.open") is (
            True
        )
        assert (
            mob_page.locator("#for-researchers details.mobile-fold").evaluate("el => el.open")
            is False
        )
        eco_jump = mob_page.locator('#sensory-jump-bar a[href="#ecosystem-explorer"]')
        eco_jump.scroll_into_view_if_needed()
        eco_jump.click()
        assert mob_page.evaluate("window.location.hash") == "#ecosystem-explorer"
        assert (
            mob_page.locator("#for-researchers details.mobile-fold").evaluate("el => el.open")
            is True
        )
        jump_bottom = mob_page.locator(".sensory-jump").evaluate(
            "el => el.getBoundingClientRect().bottom"
        )
        eco_top = mob_page.locator("#eco-heading").evaluate("el => el.getBoundingClientRect().top")
        assert eco_top >= jump_bottom - 1, (
            f"mobile #eco-heading top {eco_top} overlaps jump bar {jump_bottom}"
        )
        # Repeat click while hash is already #ecosystem-explorer still re-opens the fold cleanly.
        mob_page.locator("#for-researchers details.mobile-fold").evaluate(
            "el => { el.open = false; }"
        )
        eco_jump.click()
        assert (
            mob_page.locator("#for-researchers details.mobile-fold").evaluate("el => el.open")
            is True
        )
        eco_top_repeat = mob_page.locator("#eco-heading").evaluate(
            "el => el.getBoundingClientRect().top"
        )
        assert eco_top_repeat >= jump_bottom - 1, (
            f"repeat mobile #eco-heading top {eco_top_repeat} overlaps jump bar {jump_bottom}"
        )
        # Loops pill (#loop-list) clears sticky jump bar on first click AND repeat click.
        loops_jump = mob_page.locator('#sensory-jump-bar a[href="#loop-list"]')
        loops_jump.scroll_into_view_if_needed()
        ctrl_not_prevented = loops_jump.evaluate(
            "el => el.dispatchEvent("
            "new MouseEvent('click', {bubbles: true, cancelable: true, button: 0, ctrlKey: true}))"
        )
        assert ctrl_not_prevented is True
        loops_jump.click()
        assert mob_page.evaluate("window.location.hash") == "#loop-list"
        loop_top = mob_page.locator("#loop-list").evaluate("el => el.getBoundingClientRect().top")
        assert jump_bottom - 1 <= loop_top < 844, (
            f"mobile #loop-list first click top {loop_top} vs jump bar {jump_bottom}"
        )
        mob_page.evaluate("window.scrollTo(0, 0)")
        assert mob_page.locator("#loop-list").evaluate("el => el.getBoundingClientRect().top") > 844
        loops_jump.click()
        loop_top_repeat = mob_page.locator("#loop-list").evaluate(
            "el => el.getBoundingClientRect().top"
        )
        assert jump_bottom - 1 <= loop_top_repeat < 844, (
            f"mobile #loop-list repeat click top {loop_top_repeat} vs jump bar {jump_bottom}"
        )
        _assert_clean_audit(mob_page, mob_con, mob_err, mob_off)
    finally:
        mob_page.context.close()


def test_sensory_rig_pathway_combinations(public_page: Page, public_site_url: str) -> None:
    """Exercise every subset of the three independent equipment groups on the actual page."""
    groups = (
        ("screen_visual", "acoustic_breath", "resp_belt_serial"),
        ("polar_h10", "tactile_4ch", "ears_wired_dac", "ears_bt_a2dp"),
        ("openbci_cyton", "pieeg", "ears_wired_dac", "ears_bt_a2dp"),
    )
    plans = [
        list(subset)
        for group in groups
        for size in range(len(group) + 1)
        for subset in combinations(group, size)
    ]
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        results = page.locator("#rig-builder").evaluate(
            """(rig, plans) => plans.map(ids => {
                rig.querySelector('#rig-clear-btn').click();
                for (const id of ids) rig.querySelector('[data-rig-item="' + id + '"]').click();
                return Array.from(rig.querySelectorAll('[data-rig-loop]'))
                    .filter(row => row.textContent.includes('Components match'))
                    .map(row => row.dataset.rigLoop);
            })""",
            plans,
        )
        for plan, matches in zip(plans, results, strict=True):
            wired = "ears_wired_dac" in plan
            breathing = "acoustic_breath" in plan or "resp_belt_serial" in plan
            pacing = "screen_visual" in plan and breathing
            audio = wired or "ears_bt_a2dp" in plan
            phase_lock = wired and "openbci_cyton" in plan
            cardiac = "polar_h10" in plan
            assert ("breath-pacer" in matches) == pacing, plan
            assert ("sws-plas" in matches) == phase_lock, plan
            assert ("theta-gamma" in matches) == phase_lock, plan
            assert ("server-macro" in matches) == (cardiac and audio), plan
            assert ("rsa-01hz" in matches) == (cardiac and wired and "tactile_4ch" in plan), plan
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_sensory_rig_source_alternatives_and_paired_outputs(
    public_page: Page, public_site_url: str
) -> None:
    """Check both breathing inputs, the two RSA outputs and the remaining session gate."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator("#rig-clear-btn").click()
        breath = page.locator('[data-rig-loop="breath-pacer"]')
        screen = page.locator('[data-rig-item="screen_visual"]')
        mic = page.locator('[data-rig-item="acoustic_breath"]')
        reason = breath.locator(".rig-loop-reason")
        assert reason.inner_text() == "Needs (Breath Belt or Acoustic Breath) + Visual Stimuli"
        screen.click()
        assert reason.inner_text() == "Needs Breath Belt or Acoustic Breath"
        mic.press("Space")
        assert "Components match" in reason.inner_text()
        assert "phase only" in page.locator("#rig-warnings").inner_text()
        assert "recording-breathphase" in page.locator("#rig-bids-manifest").inner_text()
        screen.click()
        assert reason.inner_text() == "Needs Visual Stimuli"
        page.locator('[data-rig-item="resp_belt_serial"]').click()
        screen.click()
        assert "one breathing input" in reason.inner_text()
        mic.click()
        assert "Components match" in reason.inner_text()
        assert "recording-breathphase" not in page.locator("#rig-bids-manifest").inner_text()

        page.locator("#rig-clear-btn").click()
        page.locator('[data-rig-item="polar_h10"]').click()
        rsa = page.locator('[data-rig-loop="rsa-01hz"]')
        tactile = page.locator('[data-rig-item="tactile_4ch"]')
        tactile.click()
        assert "Needs wired audio" in rsa.inner_text()
        page.locator('[data-rig-item="ears_bt_a2dp"]').click()
        assert "Needs wired audio" in rsa.inner_text()
        assert "Components match" in page.locator('[data-rig-loop="server-macro"]').inner_text()
        tactile.click()
        page.locator('[data-rig-item="ears_wired_dac"]').click()
        assert "Needs Tactile Stem" in rsa.inner_text()
        tactile.click()
        assert "4/4 somatic screen still required" in rsa.inner_text()
        assert "is-gated" in (rsa.get_attribute("class") or "")
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_sensory_rig_limit_keeps_replacement_modes_available(
    public_page: Page, public_site_url: str
) -> None:
    """A full plan blocks an extra component but permits a Callibri mode change."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator('[data-rig-preset="home_hrv"]').click()
        mode = page.locator('[data-rig-item="callibri_emg"]')
        mode.click()
        selected = page.locator('[data-rig-item][aria-pressed="true"]')
        extra = page.locator('[data-rig-item="acoustic_breath"]')
        status = page.locator("#rig-selection")
        assert selected.count() == 6 and extra.is_disabled()
        assert status.get_attribute("role") == "status"
        assert "Remove a component" in status.inner_text()
        replacement = page.locator('[data-rig-item="callibri_ecg"]')
        replacement.press("Enter")
        assert mode.get_attribute("aria-pressed") == "false"
        assert replacement.get_attribute("aria-pressed") == "true"
        assert selected.count() == 6 and extra.is_disabled()
        replacement.click()
        assert selected.count() == 5 and extra.is_enabled()
        assert "Remove a component" not in status.inner_text()
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_sensory_interactive_lab_all_five_features(public_page: Page, public_site_url: str) -> None:
    """Verify all 5 interactive /sensory/ lab capabilities, strict CSP, and mobile height."""
    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900, reduced_motion="no-preference"
    )
    try:
        # 1. Interactive Closed-Loop Simulator + fail-closed A2DP and quality gates.
        page.locator("#loop-sws-plas").click()
        assert page.locator("#loop-sim-box").is_visible()
        for caption in ("#stepper-text", "#stepper-gate", "#stepper-rhythm", ".sim-disclaimer"):
            assert page.locator(caption).get_attribute("lang") == "en"
            assert page.locator(caption).get_attribute("translate") == "no"
        page.locator("#sim-a2dp-btn").click()
        for caption in ("#stepper-text", "#stepper-gate"):
            assert page.locator(caption).get_attribute("lang") is None
            assert page.locator(caption).get_attribute("translate") is None
        verdict = page.locator("#sim-verdict").text_content() or ""
        assert "REFUSED" in verdict and "bluetooth_a2dp_refused" in verdict
        assert "REFUSED" in (page.locator("#wave-stamp").text_content() or "")
        assert page.locator("#loop-layer .ln-box.is-refused").count() == 1

        page.locator("#sim-a2dp-btn").click()
        assert "ADMIT" in page.locator("#sim-verdict").inner_text()
        assert "REFUSED" not in page.locator("#wave-stamp").inner_text()
        assert page.locator("#loop-layer .ln-box.is-refused").count() == 0
        page.locator("#sim-quality").fill("40")
        page.locator("#sim-quality").dispatch_event("input")
        assert "REFUSED" in (page.locator("#sim-verdict").text_content() or "")

        assert "40% < 55%" in page.locator("#sim-verdict").inner_text()
        assert "REFUSED" in page.locator("#wave-stamp").inner_text()
        page.locator("#sim-quality").fill("55")
        page.locator("#sim-noise").fill("80")
        assert "ADMIT" in page.locator("#sim-verdict").inner_text()
        assert "REFUSED" not in page.locator("#wave-stamp").inner_text()
        assert "does not affect this result" in page.locator(".sim-disclaimer").inner_text()
        assert page.locator("#stepper-gate").get_attribute("lang") == "en"
        assert page.locator("#stepper-text").get_attribute("translate") == "no"

        page.locator("#sim-quality").fill("90")
        page.locator("#sim-quality").dispatch_event("input")
        assert "ADMIT" in (page.locator("#sim-verdict").text_content() or "")
        page.locator("#sim-reset-btn").click()

        # 2. Expanded Cranial Views: fNIRS optodes, in-ear EEG, impedance map & 10-20 restore.
        page.locator('[data-cranial-mode="fnirs_optodes"]').click()
        assert page.locator("#eeg-1020-svg .fnirs-src").count() == 2
        assert page.locator("#eeg-1020-svg .fnirs-det").count() == 3
        assert "Scholkmann" in (page.locator("#eeg-meta").text_content() or "")

        page.locator('[data-cranial-mode="in_ear_eeg"]').click()
        assert page.locator("#eeg-1020-svg [data-ear-electrode]").count() == 6
        assert "Looney" in (page.locator("#eeg-meta").text_content() or "")

        page.locator('[data-cranial-mode="eeg_10_20"]').click()
        page.locator('.eeg-btn[data-montage="muse_2"]').click()
        active_sites = set(
            page.locator("#eeg-1020-svg .eeg-node.is-active").evaluate_all(
                "els => els.map(e => e.getAttribute('data-electrode'))"
            )
        )
        assert active_sites == {"TP9", "AF7", "AF8", "TP10"}

        page.locator('[data-imp-preset="leadoff"]').click()
        assert page.locator("#eeg-1020-svg .eeg-node.imp-bad").count() >= 1
        assert "REFUSED · simulated loss of contact" in page.locator("#imp-readout").inner_text()
        assert page.locator("#imp-readout").get_attribute("lang") == "en"
        page.locator('[data-imp-preset="off"]').click()

        # 3. Expandable Qualification Dossiers on inspector and directory cards.
        insp_dossier = page.locator("#insp-devices details.qual-dossier").first
        assert insp_dossier.count() == 1
        insp_dossier.locator("summary").click()
        dossier_text = insp_dossier.text_content() or ""
        assert "Pending physical bench unit" in dossier_text
        assert "Goldsack" in dossier_text
        assert page.locator("#device-cards details.qual-dossier").count() >= 1

        page.locator("#rig-clear-btn").click()
        for model in ("gforce_pro", "gforce_dual"):
            item = page.locator(f'[data-rig-item="{model}"]')
            assert item.get_attribute("data-rig-status") == "planned"
            item.click()
        assert "recording-emg" in page.locator("#rig-bids-manifest").inner_text()
        assert page.locator(".rig-loop-row.is-unlocked").count() == 0
        page.locator("#rig-clear-btn").click()
        emotibit = page.locator('[data-rig-item="emotibit"]')
        assert emotibit.get_attribute("data-rig-status") == "planned"
        emotibit.click()
        assert "live connection disabled" in page.locator("#rig-host-out").inner_text()
        assert "eda-ppg" in page.locator("#rig-bids-manifest").inner_text()
        assert page.locator(".rig-loop-row.is-unlocked").count() == 0
        page.locator("#rig-clear-btn").click()
        pieeg = page.locator('[data-rig-item="pieeg"]')
        assert pieeg.get_attribute("data-rig-status") == "planned"
        pieeg.click()
        page.locator('[data-rig-item="ears_wired_dac"]').click()
        assert "PiEEG is Planned" in page.locator("#rig-warnings").inner_text()
        assert page.locator(".rig-loop-row.is-unlocked").count() == 0
        page.locator("#rig-clear-btn").click()
        for mode in ("eeg", "emg", "ecg"):
            page.locator(f'[data-rig-item="callibri_{mode}"]').click()
            selected = page.locator('[data-rig-item^="callibri_"][aria-pressed="true"]')
            assert selected.count() == 1
            assert selected.get_attribute("data-rig-item") == f"callibri_{mode}"
        assert "recording-ecg" in page.locator("#rig-bids-manifest").inner_text()
        assert page.locator(".rig-loop-row.is-unlocked").count() == 0

        # 4. Interactive Multi-Sensor Rig Builder + simultaneous body-map highlight + BIDS manifest.
        page.locator('[data-rig-preset="multimodal_bids"]').click()
        assert emotibit.get_attribute("aria-pressed") == "false"
        assert "EmotiBit" not in page.locator("#rig-bids-manifest").inner_text()
        page.locator("#rig-highlight-btn").click()
        assert page.locator("#markers-layer .site-marker.in-rig").count() >= 4
        manifest = page.locator("#rig-bids-manifest").text_content() or ""
        assert "sub-01/ses-01/" in manifest and "eeg.edf" in manifest
        page.locator('[data-rig-item="ears_bt_a2dp"]').click()
        assert "Bluetooth A2DP" in (page.locator("#rig-warnings").text_content() or "")
        page.locator("#rig-highlight-btn").click()

        # 5. Somatic Mechanoreceptor Bands & Fail-Closed Physiological Safety Supervisor.
        page.locator('[data-mech-band="pacinian_pc"]').click()
        mech_text = page.locator("#mech-detail").text_content() or ""
        assert "60–300 Hz" in mech_text and "Bolanowski" in mech_text
        assert page.locator("#safety-supervisor-grid .safety-rule-card").count() == 6
        safety_text = page.locator("#safety-supervisor-grid").text_content() or ""
        visual = page.locator('[data-safety-rule="visual_photosensitivity"]').inner_text()
        cap = MAXIMUM_VISUAL_BRIGHTNESS
        assert f"Max brightness {cap:.0%} ({cap:g})" in visual
        assert "EU MDR" in safety_text and "taVNS" in safety_text
        tactile_safety_link = page.locator(
            '#safety-supervisor-grid [data-safety-rule="tactile_safe_zero"] a[href="/safety/"]'
        )
        assert tactile_safety_link.count() == 1 and tactile_safety_link.is_visible()

        # Strict CSP & zero inline styles across all 5 lab panels.
        assert page.locator("main [style]").count() == 0
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    # Mobile 390x844 ergonomics: folds keep total height <= 12,000 px and zero horizontal overflow.
    mob_page, mob_con, mob_err, mob_off = _open_audited_page(
        browser, public_site_url, width=390, height=844, reduced_motion="reduce"
    )
    try:
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        mob_height = mob_page.evaluate("document.documentElement.scrollHeight")
        assert mob_height <= 12_000, f"expected mobile /sensory/ <= 12000px, got {mob_height}"
        assert mob_page.locator("main [style]").count() == 0
        _assert_clean_audit(mob_page, mob_con, mob_err, mob_off)
    finally:
        mob_page.context.close()


def test_anatomical_atlas_five_physiological_layers_posterior_silhouette_and_organ_dynamics(
    public_page: Page, public_site_url: str
) -> None:
    """Verify distinct posterior silhouette, relief contours, 5 physiological layers & dynamics."""
    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900, reduced_motion="no-preference"
    )
    try:
        # 1. Above-the-fold geometry stays intact with layer bar mounted below .svg-stage.
        stage_box = page.locator("#body-atlas .stage-card").bounding_box()
        assert stage_box is not None and stage_box["y"] < 420
        assert page.locator("#anatomy-layer-bar .layer-btn").count() == 7

        # 2. Distinct posterior silhouette & always-on anatomical relief across all 3 variants.
        for fig_id in ("neutral", "female", "male"):
            page.locator(f'.fig-btn[data-figure="{fig_id}"]').click()
            page.locator("#view-front-btn").click()
            front_d = page.locator("#body-sil").get_attribute("d")
            assert front_d
            page.locator("#view-back-btn").click()
            back_d = page.locator("#body-sil").get_attribute("d")
            assert back_d and back_d != front_d, f"{fig_id} posterior silhouette must differ"
            relief_back = page.locator("#anatomy-relief-back").get_attribute("d") or ""
            assert len(relief_back) > 40
            page.wait_for_function(
                """() => {
                  const back = document.querySelector('#view-back use[href$="#posterior"]');
                  return back && back.getBBox().height >= 760;
                }"""
            )
        page.locator('.fig-btn[data-figure="neutral"]').click()
        page.locator("#view-front-btn").click()

        # Relief remains visible even when Internal overlay is toggled off.
        page.locator("#overlay-toggle-btn").click()
        assert page.locator('[data-internal="1"].is-hidden').count() == 2
        assert len(page.locator("#anatomy-relief-front").get_attribute("d") or "") > 40

        # Selecting a physiological layer re-enables Internal overlay cleanly.
        expected_citations = {
            "cutaneous": "Vallbo",
            "nervous": "Berthoud",
            "cardiovascular": "Mukkamala",
            "muscular": "Hermens",
            "skeletal": "Jasper",
            "all": "Vallbo",
            "composite": "Standring",
        }
        for mode_id, cite_author in expected_citations.items():
            page.locator(f'#anatomy-layer-bar .layer-btn[data-layer-mode="{mode_id}"]').click()
            assert page.locator("#body-svg").get_attribute("data-layer-mode") == mode_id
            assert page.locator('[data-internal="1"].is-hidden').count() == 0
            readout = page.locator("#anatomy-layer-readout").text_content() or ""
            assert cite_author in readout, f"{mode_id}: missing citation {cite_author}"

        # 3. Live diaphragm breathing & arterial PTT wave animation + simulator cadence sync.
        page.locator('#anatomy-layer-bar .layer-btn[data-layer-mode="cardiovascular"]').click()
        page.wait_for_timeout(240)
        assert page.evaluate("() => window.FLUCTARA_LAYERS_CONTROLLER.isAnimating()") is True
        diaphragm_tx = page.locator("#physio-diaphragm-front").get_attribute("transform") or ""
        assert diaphragm_tx.startswith("translate(0 ") and diaphragm_tx != "translate(0 0)"
        pulse_ops = page.locator("#physio-ptt-waves .ptt-pulse-dot").evaluate_all(
            "els => els.map(e => parseFloat(e.getAttribute('opacity') || '0'))"
        )
        assert len(pulse_ops) >= 2 and max(pulse_ops) > 0.02

        # Breath cadence slider updates organ motion readout live.
        page.locator("#loop-rsa-01hz").click()
        page.locator("#sim-breath").fill("12")
        page.locator("#sim-breath").dispatch_event("input")
        assert "12.0 bpm" in (page.locator("#physio-cadence-badge").text_content() or "")
        page.locator("#sim-reset-btn").click()

        # Toggling Reduced Motion freezes organ animation immediately with zero inline styles.
        page.locator("#motion-toggle").click()
        assert page.evaluate("() => window.FLUCTARA_LAYERS_CONTROLLER.isAnimating()") is False
        assert (
            page.locator("#physio-diaphragm-front").get_attribute("transform") == "translate(0 0)"
        )
        assert "paused" in (page.locator("#physio-cadence-badge").text_content() or "").lower()
        assert page.locator("main [style]").count() == 0

        # Light theme preserves clean audit alongside all 5 physiological layers.
        page.locator(".theme-toggle").click()
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    # 4. OS prefers-reduced-motion starts cleanly paused on mobile 390px with zero overflow.
    mob_page, mob_con, mob_err, mob_off = _open_audited_page(
        browser, public_site_url, width=390, height=844, reduced_motion="reduce"
    )
    try:
        assert mob_page.evaluate("() => window.FLUCTARA_LAYERS_CONTROLLER.isAnimating()") is False
        assert (
            mob_page.locator("#physio-diaphragm-front").get_attribute("transform")
            == "translate(0 0)"
        )
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        assert mob_page.evaluate("document.documentElement.scrollHeight") <= 12_000
        assert mob_page.locator("main [style]").count() == 0
        _assert_clean_audit(mob_page, mob_con, mob_err, mob_off)
    finally:
        mob_page.context.close()

    _verify_regional_zoom_insets_and_32_sites(browser, public_site_url)
    _verify_universal_ecosystem_descriptive_explorer(browser, public_site_url)


@pytest.mark.parametrize(("preference", "animating"), [("reduce", False), ("no-preference", True)])
def test_atlas_motion_follows_the_os_preference_without_the_sensory_map(
    public_page: Page,
    public_site_url: str,
    preference: Literal["reduce", "no-preference"],
    animating: bool,
) -> None:
    """Without ``sensory-map.js``, the layers script follows the OS motion preference itself.

    Nothing sets ``data-motion`` then. With the map loaded, the map writes that attribute
    from the same preference first, so the layers script's media-query fallback is never
    consulted; this runs the fallback alone.
    """
    browser = _browser_from_page(public_page)
    context = browser.new_context(
        viewport={"width": 1440, "height": 900}, reduced_motion=preference
    )
    try:
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.route("**/js/sensory-map.js", lambda route: route.abort())
        page.goto(f"{public_site_url}/sensory/", wait_until="load")
        page.wait_for_function("() => Boolean(window.FLUCTARA_LAYERS_CONTROLLER)")
        # Two frames, so a started animation has moved the diaphragm before it is read.
        page.evaluate(
            "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )

        assert page.evaluate("document.documentElement.getAttribute('data-motion')") is None
        assert page.evaluate("() => window.FLUCTARA_LAYERS_CONTROLLER.isAnimating()") is animating
        diaphragm = page.locator("#physio-diaphragm-front").get_attribute("transform")
        assert (diaphragm == "translate(0 0)") is not animating, diaphragm
        assert page_errors == []
    finally:
        context.close()


def _verify_regional_zoom_insets_and_32_sites(browser: Browser, public_site_url: str) -> None:
    """Verify all 3 regional zoom plates, 0 label overlaps, 33 sites, Esc focus & deep links."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900, reduced_motion="no-preference"
    )
    try:
        stage_box = page.locator("#body-atlas .stage-card").bounding_box()
        assert stage_box is not None and stage_box["y"] < 420
        assert page.locator("#regional-zoom-bar .inset-open-btn").count() == 3
        assert page.locator("#regional-zoom-drawer").is_hidden()

        # Open each of the 3 regional zoom plates and verify pin counts + 0 text overlaps/clipping.
        expected_plates = (
            ("cranial-auricular", 14, "ear-eeg", "In-Ear & Circum-Auricular EEG", "Looney"),
            ("thorax-epigastrium", 8, "epigastrium-egg", "Electrogastrography", "Wolpert"),
            ("distal-ambient", 11, "room-sleep-field", "BCG & 60 GHz Radar", "Pino"),
        )
        total_pins = 0
        for plate_id, expected_count, sample_site, expected_title, expected_cite in expected_plates:
            trigger = page.locator(f'.inset-open-btn[data-inset-open="{plate_id}"]')
            trigger.evaluate("el => el.scrollIntoView({block: 'center'})")
            trigger.click()
            assert page.locator("#regional-zoom-drawer").is_visible()
            assert page.locator("#regional-zoom-svg .inset-pin").count() == expected_count
            total_pins += expected_count

            audit = page.evaluate(
                """() => {
                    const svg = document.getElementById('regional-zoom-svg');
                    const sr = svg.getBoundingClientRect();
                    const boxes = [...svg.querySelectorAll('text')].map(t => ({
                        t: t.textContent.trim(),
                        r: t.getBoundingClientRect(),
                    }));
                    const overlaps = [];
                    for (let i = 0; i < boxes.length; i++) {
                        for (let j = i + 1; j < boxes.length; j++) {
                            const a = boxes[i].r, b = boxes[j].r;
                            if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1
                                && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) {
                                overlaps.push([boxes[i].t, boxes[j].t]);
                            }
                        }
                    }
                    const clipped = boxes
                        .filter(b => b.r.left < sr.left - 2 || b.r.right > sr.right + 2)
                        .map(b => b.t);
                    return { count: boxes.length, overlaps, clipped };
                }"""
            )
            assert audit["count"] == expected_count, f"{plate_id}: {audit}"
            assert audit["overlaps"] == [], f"{plate_id} overlaps: {audit['overlaps']}"
            assert audit["clipped"] == [], f"{plate_id} clipped: {audit['clipped']}"

            if plate_id == "cranial-auricular":
                page.locator('[data-zoom-pill="nose-capnography"]').click()
                summary = page.locator("#insp-desc").inner_text()
                assert "below the default threshold of 30 mmHg" in summary
                assert "does not control a device or prevent hyperventilation" in summary
                assert (
                    "not a clinical capnograph or medical alarm"
                    in page.locator("#insp-note").inner_text()
                )
                assert page.locator('#insp-devices li[data-public-status="planned"]').count() == 1

            # Selecting a specialized regional/ambient site populates #inspector honestly.
            pin_hit = page.locator(
                f'#regional-zoom-svg .inset-pin[data-inset-site="{sample_site}"] .inset-hit'
            )
            pin_hit.evaluate("el => el.scrollIntoView({block: 'center'})")
            pin_hit.click()
            assert expected_title in (page.locator("#insp-title").text_content() or "")
            assert expected_cite in (page.locator("#zoom-pin-readout").text_content() or "")
            statuses = set(
                page.locator("#insp-devices li").evaluate_all(
                    "els => els.map(e => e.getAttribute('data-public-status'))"
                )
            )
            assert statuses == {"planned"}, f"{sample_site} must stay planned, got {statuses}"

        assert total_pins == 33

        # Pressing Escape closes the zoom drawer and restores focus to the trigger button.
        page.keyboard.press("Escape")
        assert page.locator("#regional-zoom-drawer").is_hidden()
        focused_plate = page.evaluate(
            "() => document.activeElement && document.activeElement.getAttribute('data-inset-open')"
        )
        assert focused_plate == "distal-ambient"

        # Strict CSP & zero inline styles.
        assert page.locator("main [style]").count() == 0
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    # Deep links to regional/ambient sites open the matching zoom plate & inspector card.
    dl_page, dl_con, dl_err, dl_off = _open_audited_page(browser, public_site_url)
    try:
        dl_page.goto(public_site_url + "/sensory/#epigastrium-egg", wait_until="networkidle")
        assert dl_page.locator("#regional-zoom-drawer").is_visible()
        assert (
            dl_page.locator("#regional-zoom-drawer").get_attribute("data-active-plate")
            == "thorax-epigastrium"
        )
        assert "Electrogastrography" in (dl_page.locator("#insp-title").text_content() or "")

        dl_page.goto(public_site_url + "/sensory/#feet-baropodometry", wait_until="networkidle")
        assert (
            dl_page.locator("#regional-zoom-drawer").get_attribute("data-active-plate")
            == "distal-ambient"
        )
        assert "Baropodometry" in (dl_page.locator("#insp-title").text_content() or "")
        _assert_clean_audit(dl_page, dl_con, dl_err, dl_off)
    finally:
        dl_page.context.close()

    # Mobile 390x844 ergonomics: zero horizontal overflow and total height <= 12,000 px.
    mob_page, mob_con, mob_err, mob_off = _open_audited_page(
        browser, public_site_url, width=390, height=844, reduced_motion="reduce"
    )
    try:
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        assert mob_page.evaluate("document.documentElement.scrollHeight") <= 12_000
        assert mob_page.locator("main [style]").count() == 0
        _assert_clean_audit(mob_page, mob_con, mob_err, mob_off)
    finally:
        mob_page.context.close()


def test_search_distinguishes_recordings_from_live_headsets(
    public_page: Page, public_site_url: str
) -> None:
    """Manufacturer search identifies the offline board without granting a live connection."""
    public_page.goto(public_site_url + "/sensory/")
    for model, vendor, board in (("Galea", "openbci", 3), ("Athena", "interaxon-muse", 67)):
        public_page.locator("#eco-search").fill(model)
        card = public_page.locator(f'#eco-cards [data-eco-mfr="{vendor}"]')
        note = card.locator(".eco-qual").inner_text()
        assert f"board {board}" in note and "file playback only" in note
        assert "live" in note.lower()


def test_notion_search_explains_why_only_crown_has_a_connection(
    public_page: Page, public_site_url: str
) -> None:
    """Both Notion models remain searchable without promising a working adapter."""
    public_page.goto(public_site_url + "/sensory/")
    card = public_page.locator('#eco-cards [data-eco-mfr="neurosity"]')
    for model in ("Notion 1", "Notion 2"):
        public_page.locator("#eco-search").fill(model)
        assert card.locator(".eco-models").inner_text() == "Crown"
        note = card.locator(".eco-qual").inner_text()
        assert model in note and "cannot reliably select" in note
        assert card.locator(".eco-cat-link").get_attribute("href") == "#neurosity_crown"


def _verify_universal_ecosystem_descriptive_explorer(
    browser: Browser, public_site_url: str
) -> None:
    """Verify descriptive 154-vendor explorer, 34/10 modality matrix, and zero Wall-2 claims."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        browser, public_site_url, width=1440, height=900, reduced_motion="no-preference"
    )
    try:
        assert page.locator("#two-wall-governance").count() == 0
        main_text = page.locator("main").text_content() or ""
        assert "Wall 2" not in main_text
        assert "BIDS-iEEG" not in main_text

        eco_count = page.locator("#eco-count").text_content() or ""
        assert "total manufacturers" in eco_count
        assert page.locator("#eco-cards .eco-card").count() == 12
        assert page.locator("#eco-more-btn").is_visible()

        # Search excluded neuromodulation vendor and verify honest out-of-scope boundary badge.
        page.locator("#eco-search").fill("OYMotion")
        oy = page.locator('#eco-cards [data-eco-mfr="oymotion"]')
        assert oy.get_attribute("data-eco-tier") == "planned_sdk_oauth"
        assert oy.locator("[data-eco-locate]").get_attribute("data-eco-locate") == "surface-emg"
        links = oy.locator("a.eco-cat-link")
        assert links.count() == 8
        assert set(links.evaluate_all("items => items.map(a => a.getAttribute('href'))")) == {
            "#gforce_pro",
            "#gforce_dual",
            "#synchroni_trio",
            "#synchroni_octo",
            "#ob5000max",
            "#synchroni_neo",
            "#synchroni_uno",
            "#ob3000",
        }
        assert all("Planned" in label for label in oy.locator("a.eco-cat-link").all_text_contents())
        page.locator("#eco-search").fill("PiEEG")
        vendor = page.locator('#eco-cards [data-eco-mfr="pieeg"]')
        assert "PiEEG · Planned" in (vendor.locator('a[href="#pieeg"]').text_content() or "")
        iron = vendor.locator('a[href="#ironbci_32"]')
        assert "Planned" not in (iron.text_content() or "")
        page.locator("#eco-search").fill("MagVenture")
        assert page.locator("#eco-cards .eco-card").count() == 1
        mag_card = page.locator('#eco-cards .eco-card[data-eco-mfr="magventure"]')
        assert mag_card.get_attribute("data-eco-tier") == "excluded_boundary"
        mag_text = mag_card.text_content() or ""
        assert "Out of scope" in mag_text and "not integrated" in mag_text.lower()

        # Search Open Ephys & Artinis to verify excluded boundary vs Open Research Bridge.
        page.locator("#eco-search").fill("Open Ephys")
        assert (
            page.locator('#eco-cards .eco-card[data-eco-mfr="open-ephys"]').get_attribute(
                "data-eco-tier"
            )
            == "excluded_boundary"
        )

        page.locator("#eco-search").fill("Artinis")
        artinis = page.locator('#eco-cards .eco-card[data-eco-mfr="artinis-nirx"]')
        assert artinis.get_attribute("data-eco-tier") == "open_bridge"

        # Reset and filter excluded_boundary pill + modality taxonomy matrix (34 sensing / 10 act).
        page.locator("#eco-reset").click()
        page.locator('.eco-tier-btn[data-eco-tier="excluded_boundary"]').click()
        excl_cards = page.locator("#eco-cards .eco-card")
        assert excl_cards.count() == 12
        tier_attrs = set(
            excl_cards.evaluate_all("els => els.map(e => e.getAttribute('data-eco-tier'))")
        )
        assert tier_attrs == {"excluded_boundary"}

        page.locator("#eco-modality-matrix > summary").click()
        assert page.locator("#eco-mod-tbody tr").count() == 34
        page.locator('.eco-mod-tab[data-eco-mod-tab="actuation"]').click()
        assert page.locator("#eco-mod-tbody tr").count() == 10

        # Locate on body map from an Ear-EEG vendor opens the matching regional zoom plate.
        page.locator("#eco-reset").click()
        page.locator("#eco-search").fill("IDUN")
        loc_btn = page.locator(
            '#eco-cards .eco-card[data-eco-mfr="idun-technologies"] .eco-loc-btn'
        )
        loc_btn.evaluate("el => el.scrollIntoView({block: 'center'})")
        loc_btn.click()
        assert page.locator("#regional-zoom-drawer").is_visible()
        assert (
            page.locator("#regional-zoom-drawer").get_attribute("data-active-plate")
            == "cranial-auricular"
        )
        assert "In-Ear" in (page.locator("#insp-title").text_content() or "")

        # Light theme + zero inline styles.
        page.locator(".theme-toggle").click()
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
        assert page.locator("main [style]").count() == 0
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()

    # Mobile 390x844 ergonomics: folded #for-researchers keeps total height <= 12,000 px.
    mob_page, mob_con, mob_err, mob_off = _open_audited_page(
        browser, public_site_url, width=390, height=844, reduced_motion="reduce"
    )
    try:
        assert mob_page.evaluate("document.documentElement.scrollWidth") <= 390
        mob_height = mob_page.evaluate("document.documentElement.scrollHeight")
        assert mob_height <= 12_000, f"expected mobile /sensory/ <= 12000px, got {mob_height}"
        assert mob_page.locator("main [style]").count() == 0
        _assert_clean_audit(mob_page, mob_con, mob_err, mob_off)
    finally:
        mob_page.context.close()


_NARROW_MONTAGES: tuple[str, ...] = (
    "muse_2",
    "muse_s",
    "neurosity_crown",
    "openbci_cyton",
    "openbci_cyton_daisy",
    "openbci_ganglion",
    "openbci_ganglion_native",
)
_NARROW_CRANIAL_MODES: tuple[str, ...] = ("eeg_10_20", "fnirs_optodes", "in_ear_eeg")
_SENSORY_SITE_ROOT = Path(__file__).resolve().parents[2] / "docs" / "site"

_EEG_NARROW_AND_CRANIAL_AUDIT_JS = r"""() => {
  const svg = document.getElementById('eeg-1020-svg');
  const band = document.getElementById('anatomy-reference');
  const svgRect = svg.getBoundingClientRect();
  const bandRect = band.getBoundingClientRect();
  const m = svg.getScreenCTM();
  const scale = Math.sqrt(Math.abs(m.a * m.d - m.b * m.c));
  const labels = [...svg.querySelectorAll('.eeg-node text, .fnirs-node text')];
  const entries = labels.map(t => {
    const shape = t.parentElement.querySelector('circle, rect');
    return [t.getBoundingClientRect(), shape ? shape.getBoundingClientRect() : null];
  });
  let outsideHorizontal = 0;
  let outsideVertical = 0;
  let overlaps = 0;
  entries.forEach(([b, shape], i) => {
    if (shape) {
      if (b.left < shape.left - 0.5 || b.right > shape.right + 0.5) {
        outsideHorizontal += 1;
      }
      if (b.top < shape.top - 0.5 || b.bottom > shape.bottom + 0.5) {
        outsideVertical += 1;
      }
    }
    entries.slice(i + 1).forEach(([o]) => {
      const apartX = b.right <= o.left || o.right <= b.left;
      const apartY = b.bottom <= o.top || o.bottom <= b.top;
      if (!apartX && !apartY) overlaps += 1;
    });
  });
  const sizes = labels.map(t => parseFloat(getComputedStyle(t).fontSize) * scale);
  return {
    childCount: svg.children.length,
    count: labels.length,
    minPx: sizes.length ? Math.min(...sizes) : 0,
    outsideHorizontal,
    outsideVertical,
    overlaps,
    svgLeft: svgRect.left,
    svgRight: svgRect.right,
    bandLeft: bandRect.left,
    bandRight: bandRect.right,
    scrollWidth: document.documentElement.scrollWidth,
  };
}"""


def _measure_narrow_montage_audit(page: Page) -> dict[str, Any]:
    """Measure rendered EEG and cranial node label metrics and card containment bounds."""
    result: dict[str, Any] = page.evaluate(_EEG_NARROW_AND_CRANIAL_AUDIT_JS)
    return result


def test_eeg_montage_and_cranial_labels_legible_down_to_360px(
    public_page: Page, public_site_url: str
) -> None:
    """Verify EEG 10–20 montages and cranial modes stay legible at 360–1440 px and safe at 320 px.

    Checks axis-aligned horizontal and vertical node-box containment (``±0.5 px`` against
    each electrode ``<circle>`` or optode ``<rect>`` bounding box), card-border containment,
    and zero horizontal overflow across dark and light themes, plus pairwise non-overlap on
    every rendered EEG 10–20 montage and on ``in_ear_eeg``.
    """
    browser = _browser_from_page(public_page)

    for theme in ("dark", "light"):
        for width in (360, 375, 390, 1440):
            page, console_errors, page_errors, off_origin = _open_audited_page(
                browser, public_site_url, width=width, height=844, reduced_motion="reduce"
            )
            try:
                if theme == "light":
                    page.evaluate(
                        "() => document.documentElement.setAttribute('data-theme', 'light')"
                    )
                else:
                    page.evaluate("() => document.documentElement.removeAttribute('data-theme')")

                rendered_montages: list[str] = page.locator(".eeg-btn[data-montage]").evaluate_all(
                    "els => els.map(e => e.getAttribute('data-montage') || '')"
                )
                assert set(_NARROW_MONTAGES).issubset(rendered_montages), (
                    f"{theme} {width}px: missing expected montages {rendered_montages}"
                )

                for montage in rendered_montages:
                    page.locator(f'.eeg-btn[data-montage="{montage}"]').click()
                    audit = _measure_narrow_montage_audit(page)
                    assert audit["count"] > 0, f"{theme} {width}px {montage}: no labels"
                    assert audit["minPx"] >= 12.0, (
                        f"{theme} {width}px {montage}: "
                        f"rendered label {audit['minPx']:.2f}px < 12.0px"
                    )
                    assert audit["outsideHorizontal"] == 0, (
                        f"{theme} {width}px {montage}: labels outside node horizontal bounds"
                    )
                    assert audit["outsideVertical"] == 0, (
                        f"{theme} {width}px {montage}: labels outside node vertical bounds"
                    )
                    assert audit["overlaps"] == 0, (
                        f"{theme} {width}px {montage}: overlapping labels"
                    )
                    assert audit["svgLeft"] >= audit["bandLeft"] >= 0.0, (
                        f"{theme} {width}px {montage}: left card-border overhang"
                    )
                    assert audit["svgRight"] <= audit["bandRight"] <= width, (
                        f"{theme} {width}px {montage}: right card-border overhang"
                    )
                    assert audit["scrollWidth"] <= width, (
                        f"{theme} {width}px {montage}: "
                        f"horizontal overflow {audit['scrollWidth']} > {width}"
                    )

                for mode in _NARROW_CRANIAL_MODES:
                    page.locator(f'[data-cranial-mode="{mode}"]').click()
                    audit = _measure_narrow_montage_audit(page)
                    assert audit["childCount"] > 0, f"{theme} {width}px {mode}: empty SVG"
                    assert audit["count"] > 0, f"{theme} {width}px {mode}: no node labels"
                    assert audit["minPx"] >= 12.0, (
                        f"{theme} {width}px {mode}: rendered label {audit['minPx']:.2f}px < 12.0px"
                    )
                    assert audit["outsideHorizontal"] == 0, (
                        f"{theme} {width}px {mode}: labels outside node horizontal bounds"
                    )
                    assert audit["outsideVertical"] == 0, (
                        f"{theme} {width}px {mode}: labels outside node vertical bounds"
                    )
                    if mode != "fnirs_optodes":
                        # Prefrontal fNIRS places the 8 mm short-separation detector SS1 at
                        # (126, 64) next to source S1 at (116, 58) across all viewports (11.66
                        # SVG units apart), so pairwise non-overlap is asserted on EEG modes only.
                        assert audit["overlaps"] == 0, (
                            f"{theme} {width}px {mode}: overlapping labels"
                        )
                    assert audit["svgLeft"] >= audit["bandLeft"] >= 0.0, (
                        f"{theme} {width}px {mode}: left card-border overhang"
                    )
                    assert audit["svgRight"] <= audit["bandRight"] <= width, (
                        f"{theme} {width}px {mode}: right card-border overhang"
                    )
                    assert audit["scrollWidth"] <= width, (
                        f"{theme} {width}px {mode}: "
                        f"horizontal overflow {audit['scrollWidth']} > {width}"
                    )

                _assert_clean_audit(page, console_errors, page_errors, off_origin)
            finally:
                page.context.close()

    # 320 px narrowest supported viewport: clean card containment and zero horizontal overflow
    # (below the 360 px legibility threshold; no >= 12 px claim is made at 320 px).
    min_page, min_con, min_err, min_off = _open_audited_page(
        browser, public_site_url, width=320, height=844, reduced_motion="reduce"
    )
    try:
        audit = _measure_narrow_montage_audit(min_page)
        assert audit["count"] > 0
        assert audit["svgLeft"] >= audit["bandLeft"] >= 0.0
        assert audit["svgRight"] <= audit["bandRight"] <= 320.0
        assert audit["scrollWidth"] <= 320
        _assert_clean_audit(min_page, min_con, min_err, min_off)
    finally:
        min_page.context.close()


def test_eeg_montage_narrow_negative_control_without_420px_rule(
    public_page: Page, public_site_url: str
) -> None:
    """Verify removing ``@media (max-width: 420px)`` drops 360 px and 375 px below 12 px."""
    browser = _browser_from_page(public_page)
    original_css = (_SENSORY_SITE_ROOT / "css" / "sensory.css").read_text(encoding="utf-8")
    stripped_css, replacements = re.subn(
        r"@media\s*\(max-width:\s*420px\)\s*\{.*?\n\}\n",
        "",
        original_css,
        count=1,
        flags=re.DOTALL,
    )
    assert replacements == 1, "expected @media (max-width: 420px) block in sensory.css"

    for width in (360, 375):
        ctx = browser.new_context(viewport={"width": width, "height": 844}, reduced_motion="reduce")
        try:
            page = ctx.new_page()

            def serve_without_narrow_rule(route: Route) -> None:
                """Serve the stylesheet with the narrow layout rule removed."""
                route.fulfill(
                    status=200,
                    content_type="text/css; charset=utf-8",
                    body=stripped_css,
                )

            page.route("**/css/sensory.css", serve_without_narrow_rule)
            response = page.goto(public_site_url + "/sensory/", wait_until="networkidle")
            assert response is not None and response.status == 200
            audit = _measure_narrow_montage_audit(page)
            assert audit["count"] > 0
            assert audit["minPx"] < 12.0, (
                f"negative control expected < 12.0 px at {width} px without "
                f"@media (max-width: 420px), got {audit['minPx']:.2f}px"
            )
        finally:
            ctx.close()


@pytest.mark.parametrize(("width", "minimum"), [(320, 8.5), (1024, 9.5)])
def test_feedback_controller_text(
    public_page: Page, public_site_url: str, width: int, minimum: float
) -> None:
    """Keep both lines legible and inside the controller after SVG scaling."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, width=width, height=940
    )
    try:
        selector = page.get_by_label("Trace a feedback loop")
        for pathway in [loop.id for loop in LOOP_SPECS] + ["blocked"]:
            if pathway == "blocked":
                selector.select_option("sws-plas")
                # Keep the real click clear of the sticky section navigation.
                route = page.locator("#sim-a2dp-btn")
                route.evaluate(
                    "el => scrollBy(0, el.getBoundingClientRect().top - innerHeight / 2)"
                )
                route.click()
                assert page.locator("#body-svg").get_attribute("data-blocked") == "yes"
            else:
                selector.select_option(pathway)
            metrics = page.locator(".loop-node").evaluate(
                """node => {
                    const [box, title, sub] = [".ln-box", ".ln-title", ".ln-sub"]
                        .map(sel => node.querySelector(sel).getBoundingClientRect());
                    return {
                        height: Math.min(title.height, sub.height),
                        gap: sub.top - title.bottom,
                        inset: Math.min(title.left - box.left, sub.left - box.left,
                            box.right - title.right, box.right - sub.right,
                            title.top - box.top, box.bottom - sub.bottom)
                    };
                }"""
            )
            assert metrics["height"] >= minimum, (pathway, metrics)
            assert metrics["gap"] >= 0, (pathway, metrics)
            assert metrics["inset"] >= 1, (pathway, metrics)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_breath_pacer_uses_one_selected_input_per_cue(
    public_page: Page, public_site_url: str
) -> None:
    """Trace a real animated pass from the alternative sensor to the single visual cue."""
    page, console, errors, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url
    )
    try:
        pathway = page.locator("#atlas-pathway")
        pathway.select_option("breath-pacer")
        inputs = page.get_by_label("Illustrative measurement input")
        assert inputs.input_value() == "chest-breath"
        page.evaluate(
            """() => {
                const pass = {sources: [], cues: 0};
                window.breathPass = pass;
                const track = new MutationObserver(events => {
                    for (const event of events) {
                        for (const el of event.addedNodes) {
                            if (el.matches?.('.pk-meas') && (pass.sources.length ||
                                el.dataset.source === 'mouth-breath')) {
                                pass.sources.push(el.dataset.source);
                            }
                            if (pass.sources.length && el.matches?.('.pk-act')) pass.cues++;
                        }
                    }
                    if (pass.cues) track.disconnect();
                });
                track.observe(document.querySelector('#loop-layer'), {childList: true});
            }"""
        )
        inputs.select_option("mouth-breath")
        page.wait_for_function("() => window.breathPass.cues > 0")
        assert page.evaluate("window.breathPass") == {"sources": ["mouth-breath"], "cues": 1}
        page.emulate_media(reduced_motion="reduce")
        page.locator('.trace-phase[data-phase="0"]').click()
        assert page.locator(".pk").count() == 0
        assert inputs.input_value() == "mouth-breath"
        page.locator(".volume-toggle").click()
        page.get_by_role("button", name="Expand 3D").click()
        measurement = page.locator(".volume-flow button").first
        assert measurement.is_visible()
        assert "Acoustic Breath" in (measurement.text_content() or "")
        page.keyboard.press("Escape")
        inputs.select_option("chest-breath")
        page.get_by_role("button", name="Expand 3D").click()
        assert "Breath Belt" in (measurement.text_content() or "")
        page.keyboard.press("Escape")
        pathway.select_option("rsa-01hz")
        assert inputs.is_hidden()
        assert " + " in (page.locator('.trace-phase[data-phase="2"]').text_content() or "")
        _assert_clean_audit(page, console, errors, external)
    finally:
        page.context.close()


def test_docked_breath_inputs_stay_separate_without_motion(
    public_page: Page, public_site_url: str
) -> None:
    """Keep both inputs visible on a phone and preserve the chosen source across figures."""
    page, console, errors, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator("#atlas-pathway").select_option("breath-pacer")
        page.locator("#atlas-input").select_option("mouth-breath")
        for figure in ("female", "male", "neutral"):
            page.locator(f'.fig-btn[data-figure="{figure}"]').click()
            for proportion in ("broad", "compact", "standard"):
                page.locator(f'.prop-btn[data-proportion="{proportion}"]').click()
                tracks = page.locator("#loop-tracks-layer path.lt")
                assert tracks.count() == 3
                assert tracks.evaluate_all(
                    """paths => {
                        const ports = paths.map(path => path.getPointAtLength(
                            path.dataset.stage === '0' ? path.getTotalLength() : 0
                        ));
                        return ports[2].x < ports[0].x && ports[0].x < ports[1].x;
                    }"""
                )
                active = page.locator("path.lt-measure.is-active")
                assert active.count() == 1 and active.get_attribute("data-source") == "mouth-breath"
                assert page.locator(".pk").count() == 0
        page.locator('.trace-phase[data-phase="2"]').click()
        assert page.locator("#body-svg").get_attribute("data-phase") == "2"
        page.locator('.site-marker[data-site-id="chest-breath"]').press("Enter")
        assert page.locator("#atlas-input").input_value() == "chest-breath"
        assert page.locator("#body-svg").get_attribute("data-phase") == "0"
        active = page.locator("path.lt-measure.is-active")
        assert active.count() == 1 and active.get_attribute("data-source") == "chest-breath"
        for site in ("mouth-breath", "chest-breath"):
            page.locator("#atlas-pathway").select_option("")
            page.locator(f'.site-marker[data-site-id="{site}"]').press("Enter")
            page.locator("#atlas-pathway").select_option("breath-pacer")
            assert page.locator("#atlas-input").input_value() == site
            assert active.get_attribute("data-source") == site
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        _assert_clean_audit(page, console, errors, external)
    finally:
        page.context.close()


def test_map_jump_keeps_the_figure_and_pathway_together(
    public_page: Page, public_site_url: str
) -> None:
    """Check the reader's view after following Map, including a two-output pathway."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.evaluate("document.fonts.ready")
        jump = page.locator('.sensory-jump a[href="#body-atlas"]')
        for width, height, loop in (
            (1440, 930, "breath-pacer"),
            (1366, 768, "rsa-01hz"),
            (981, 900, "breath-pacer"),
            (501, 790, "rsa-01hz"),
            (390, 844, "breath-pacer"),
            (320, 568, "rsa-01hz"),
            (320, 568, "breath-pacer"),
        ):
            page.set_viewport_size({"width": width, "height": height})
            page.locator("#atlas-pathway").select_option(loop)
            jump.click()
            layout = page.locator("#body-svg").evaluate(
                """async svg => {
                    await new Promise(done => requestAnimationFrame(() =>
                        requestAnimationFrame(done)));
                    const phases = [...document.querySelectorAll('.trace-phase')];
                    const boxes = phases.map(button => button.getBoundingClientRect());
                    const labels = [...svg.querySelectorAll('.site-marker:not(.in-loop)')];
                    return {
                        rows: new Set(boxes.map(box => box.top)).size,
                        visible: boxes.filter(({x, y, width, height}, i) =>
                            phases[i].contains(document.elementFromPoint(x + width/2, y + height/2))
                        ).length,
                        bottom: svg.getBoundingClientRect().bottom,
                        controller: svg.querySelector('.ln-sub').getBoundingClientRect().height,
                        labels: labels.length,
                        faded: labels.some(g => Number(getComputedStyle(g).opacity) < 1),
                        overflow: document.documentElement.scrollWidth - innerWidth
                    };
                }"""
            )
            assert layout["rows"] == 1 and layout["visible"] == 3, (width, loop, layout)
            assert layout["bottom"] <= height and layout["overflow"] <= 0, (width, loop, layout)
            assert layout["controller"] >= 8.5, (width, loop, layout)
            if width > 640:
                assert layout["labels"] > 0 and not layout["faded"], (width, loop, layout)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_on_figure_pathway_controls_and_refusal(public_page: Page, public_site_url: str) -> None:
    """Trace the shipped mobile diagram with manual stepping and blocked preview output."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url, width=390, height=844
    )
    try:
        stage = page.locator("#body-svg")
        assert stage.locator(".surface-relief").count() == 2
        assert stage.evaluate("svg => svg.getBoundingClientRect().top") < 680
        framing = page.get_by_label("Anatomical detail")
        for crop, expected in (("head", "130 25 200 155"), ("chest", "100 126 260 234")):
            framing.select_option(crop)
            assert stage.get_attribute("viewBox") == expected
        selector = page.get_by_label("Trace a feedback loop")
        for loop in LOOP_SPECS:
            selector.select_option(loop.id)
            assert framing.is_hidden()
            assert stage.get_attribute("viewBox") == "0 14 460 730"
            assert stage.locator(".ln-box").evaluate(
                "node => { const r = node.getBoundingClientRect(); "
                "return r.left >= 0 && r.right <= innerWidth; }"
            )
            assert stage.get_attribute("data-frame") == "body"
            assert page.locator(f"#loop-{loop.id}").get_attribute("aria-pressed") == "true"
            for index, description in enumerate(loop.steps):
                step = page.locator(f'.trace-phase[data-phase="{index}"]')
                step.click()
                assert step.get_attribute("aria-pressed") == "true"
                assert page.locator("#stepper-text").text_content() == description
                assert stage.get_attribute("data-phase") == str(index)
                assert page.locator(".pk-dot").count() == 0
        selector.select_option("")
        assert page.locator("#loop-layer").inner_html() == ""
        page.locator("#mode-app-btn").click()
        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        assert stage.get_attribute("data-blocked") == "yes"
        assert page.locator(".trace-caption").inner_text() == "Output blocked"
        assert page.locator(".trace-play").is_hidden()
        assert page.locator("#loop-play-btn").is_disabled()
        assert page.locator(".pk-dot").count() == 0
        for route in ("theta-gamma", "server-macro", "rsa-01hz"):
            selector.select_option(route)
            assert stage.get_attribute("data-blocked") == "yes"
            assert stage.get_attribute("data-phase") == "1"
            assert page.locator("#loop-play-btn").is_disabled()
            assert page.locator(".trace-phase:visible, .pk-dot").count() == 0
        assert " + " in (page.locator('.trace-phase[data-phase="2"]').text_content() or "")
        selector.select_option("breath-pacer")
        assert stage.get_attribute("data-blocked") == "no"
        assert page.locator("#loop-play-btn").is_enabled()
        source = page.locator("#atlas-input")
        assert source.is_enabled()
        assert source.locator("option").count() == 2
        source.select_option("mouth-breath")
        assert page.locator('.trace-phase[data-phase="0"]').text_content() == "Acoustic Breath"
        assert stage.locator('path.lt-measure[data-selected="true"]').count() == 1
        selector.select_option("sws-plas")
        assert stage.get_attribute("data-blocked") == "yes"
        page.locator("#mode-site-btn").click()
        assert stage.get_attribute("data-blocked") == "no"
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_uploaded_density_field(public_page: Page, public_site_url: str) -> None:
    """Read all 72 RGBA slices, including the skin filter boundaries and internal anatomy."""
    public_page.goto(public_site_url + "/sensory/")
    public_page.locator(".volume-toggle").click()
    canvas = public_page.locator(".volume-scene canvas").first
    digest = canvas.evaluate(
        """async canvas => {
            const gl = canvas.getContext('webgl2');
            const volume = gl.getParameter(gl.TEXTURE_BINDING_3D);
            const target = gl.createFramebuffer();
            const prior = gl.getParameter(gl.READ_FRAMEBUFFER_BINDING);
            const slice = 192 * 384 * 4;
            const pixels = new Uint8Array(slice * 72);
            gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target);
            try {
                for (let z = 0; z < 72; z++) {
                    gl.framebufferTextureLayer(
                        gl.READ_FRAMEBUFFER, gl.COLOR_ATTACHMENT0, volume, 0, z
                    );
                    gl.readPixels(0, 0, 192, 384, gl.RGBA, gl.UNSIGNED_BYTE, pixels, z * slice);
                }
            } finally {
                gl.bindFramebuffer(gl.READ_FRAMEBUFFER, prior);
                gl.deleteFramebuffer(target);
            }
            if (gl.getError() !== gl.NO_ERROR) throw Error('Cannot read density slices');
            const hash = await crypto.subtle.digest('SHA-256', pixels);
            return Array.from(new Uint8Array(hash), v => v.toString(16).padStart(2, '0')).join('');
        }"""
    )
    # Reference texture from the original three full-volume passes, in increasing Z order.
    assert digest == "b92db05f656516cd85dbb106ad49f4b7fe96f18db5d5cfb5499a915f228292ee"


def test_skin_alone_is_drawn_more_opaque(public_page: Page, public_site_url: str) -> None:
    """Draw the skin as a solid body on its own and let the inner layers show through it."""
    public_page.goto(public_site_url + "/sensory/")
    public_page.locator(".volume-toggle").click()
    canvas = public_page.locator(".volume-scene canvas").first
    canvas.scroll_into_view_if_needed()
    layer = public_page.get_by_label("Volume layers")

    def thigh(preset: str) -> float:
        """Return the median opacity across the thighs, away from the lungs and the heart."""
        opacity = layer.evaluate(
            """async (select, preset) => {
                const canvas = document.querySelector('.volume-scene canvas');
                const gl = canvas.getContext('webgl2');
                const deadline = performance.now() + 6000;
                do {
                    select.value = preset;
                    select.dispatchEvent(new Event('change', {bubbles: true}));
                    // The page paints in the next frame; read the same frame after it.
                    await new Promise(done => requestAnimationFrame(done));
                    const row = new Uint8Array(canvas.width * 4);
                    gl.readPixels(0, Math.round(canvas.height * .32), canvas.width, 1,
                                  gl.RGBA, gl.UNSIGNED_BYTE, row);
                    const body = [...row].filter((v, i) => i % 4 === 3 && v > 60);
                    body.sort((a, b) => a - b);
                    if (body.length > 8) return body[body.length >> 1] / 255;
                } while (performance.now() < deadline);
                throw Error('The body was not drawn');
            }""",
            preset,
        )
        assert isinstance(opacity, float)
        return opacity

    assert thigh("skin") > 0.75
    assert thigh("combined") < 0.65


def test_sensory_volume_rotation_and_context_loss(public_page: Page, public_site_url: str) -> None:
    """Render the volume, rotate projected sites and retain selection after GPU loss."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        scene = page.locator(".volume-scene")
        assert scene.count() == 0
        page.locator(".volume-toggle").click()
        scene.wait_for()
        sites = page.get_by_label("Inspect sensory site")
        assert sites.locator("option").count() == 20
        sites.select_option("chest-ecg")
        page.get_by_label("Volume layers").select_option("neural")
        page.get_by_label("Volume framing").select_option("torso")
        overlay = scene.locator("canvas").last
        overlay.scroll_into_view_if_needed()

        # IntersectionObserver may deliver visibility after the first two frames.
        # Require painted pixels, then a distinct non-empty image after rotation.
        def rendered_sites(previous: str = "") -> str:
            """Wait for a painted overlay distinct from the preceding view."""
            image = overlay.evaluate(
                """async (canvas, previous) => {
                    const deadline = performance.now() + 6000;
                    const context = canvas.getContext('2d');
                    do {
                        await new Promise(done => requestAnimationFrame(done));
                        if (!canvas.width || !canvas.height) continue;
                        const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
                        if (!pixels.some((v, i) => i % 4 === 3 && v)) continue;
                        const image = canvas.toDataURL();
                        if (image !== previous) return image;
                    } while (performance.now() < deadline);
                    throw Error(previous ? 'Site overlay did not rotate' : 'Empty site overlay');
                }""",
                previous,
            )

            assert isinstance(image, str) and image.startswith("data:image/png")
            return image

        original = rendered_sites()
        overlay.press("ArrowRight")
        assert rendered_sites(original) != original
        assert scene.evaluate("e => e.getBoundingClientRect().right <= innerWidth")
        scene.locator("canvas").first.evaluate(
            "c => c.getContext('webgl2').getExtension('WEBGL_lose_context').loseContext()"
        )
        page.locator(".volume-error").wait_for()
        assert page.locator("#body-svg").is_visible()
        assert page.locator('.site-marker[data-site-id="chest-ecg"]').first.evaluate(
            "e => e.classList.contains('is-selected')"
        )
        retry = page.locator(".volume-toggle")
        assert retry.evaluate("button => document.activeElement === button")
        page.keyboard.press("Enter")
        scene.wait_for()
        assert sites.input_value() == "chest-ecg"
        selector = page.locator("#atlas-pathway")
        selector.focus()
        scene.locator("canvas").first.evaluate(
            "c => c.getContext('webgl2').getExtension('WEBGL_lose_context').loseContext()"
        )
        page.locator(".volume-error").wait_for()
        assert selector.evaluate("field => document.activeElement === field")
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_thorax_atlas_is_local_optional_and_preserves_gates(
    public_page: Page, public_site_url: str
) -> None:
    """Switch projections in a real mobile WebGL context without changing route admission."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        requests: list[str] = []
        page.on("request", lambda request: requests.append(request.url))
        page.locator(".volume-toggle").click()
        toggle = page.get_by_role("button", name="Thorax atlas")
        toggle.wait_for()
        assert not any("sensory-thorax" in url for url in requests)
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        toggle.click()
        structures = page.get_by_label("Thorax structures")
        structures.wait_for()
        assert toggle.get_attribute("aria-pressed") == "true"
        assert sum("sensory-thorax-data.js" in url for url in requests) == 1
        assert page.locator(".thorax-credit").is_visible()
        assert page.locator(".thorax-layers input[type=checkbox]").count() == 9
        scene = page.locator(".volume-scene")
        scene.scroll_into_view_if_needed()
        assert scene.evaluate("el=>el.getBoundingClientRect().right<=innerWidth")
        full = scene.screenshot()
        structures.select_option("heart")
        assert scene.screenshot() != full
        page.locator("#mode-app-btn").click()
        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        assert page.locator(".trace-caption").inner_text() == "Output blocked"
        assert page.locator("#loop-play-btn").is_disabled()
        assert toggle.get_attribute("aria-pressed") == "true"
        page.locator("#atlas-pathway").select_option("breath-pacer")
        assert page.locator("#body-svg").get_attribute("data-blocked") == "no"
        page.get_by_label("Inspect sensory site").select_option("scalp-eeg")
        assert toggle.get_attribute("aria-pressed") == "false"
        assert page.get_by_label("Volume layers").is_visible()
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_thorax_missing_asset_keeps_volume_usable(public_page: Page, public_site_url: str) -> None:
    """An interrupted optional download must preserve the illustration and selected interface."""
    page, _, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.route("**/sensory-thorax-data.js", lambda route: route.abort())
        page.locator(".volume-toggle").click()
        sites = page.get_by_label("Inspect sensory site")
        sites.select_option("chest-ecg")
        toggle = page.get_by_role("button", name="Thorax atlas")
        toggle.click()
        page.get_by_text("Reference anatomy unavailable.", exact=False).wait_for()
        assert toggle.is_enabled()
        assert toggle.get_attribute("aria-pressed") == "false"
        assert sites.input_value() == "chest-ecg"
        page.get_by_label("Volume layers").select_option("neural")
        assert page.locator(".volume-scene").is_visible()
        assert page_errors == []
        assert off_origin == []
    finally:
        page.context.close()


def test_whole_body_landmarks_and_gates(public_page: Page, public_site_url: str) -> None:
    """Check registered markers, independent downloads and refusal across the atlas views."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        requests: list[str] = []
        page.on("request", lambda request: requests.append(request.url))
        page.locator(".volume-toggle").click()
        page.get_by_role("button", name="Thorax atlas").click()
        page.get_by_label("Thorax structures").wait_for()
        assert not any("sensory-head-data" in url or "sensory-body-data" in url for url in requests)
        atlas = page.get_by_role("button", name="Body atlas")
        atlas.click()
        structures = page.get_by_label("Body structures")
        structures.wait_for()
        for pack in ("thorax", "head", "nerves", "body"):
            assert sum(f"sensory-{pack}-data.js" in url for url in requests) == 1
        assert page.locator(".thorax-layers input[type=checkbox]").count() == 39
        region = page.get_by_label("Atlas region")
        structures.select_option("peripheral")
        assert region.input_value() == "arm"
        for preset, count in (("arm", 6), ("legs", 6), ("limbs", 20)):
            structures.select_option(preset)
            assert page.locator(".thorax-layers input:checked").count() == count
        structures.select_option("peripheral")
        assert page.locator(".thorax-layers input:checked").count() == 8
        structures.select_option("neural")
        assert region.input_value() == "head"
        cut = page.get_by_label("Cut depth from the front")
        cut.press("Home")
        region.select_option("left")
        assert structures.input_value() == "all"
        assert cut.input_value() == "24"
        sites = page.get_by_label("Inspect sensory site")
        ids = sites.locator("option").evaluate_all("opts=>opts.map(o=>o.value)")
        assert len(ids) == 20
        scene = page.locator(".volume-scene")
        scene.scroll_into_view_if_needed()
        assert scene.evaluate("e=>e.getBoundingClientRect().right<=innerWidth")
        for site in ids:
            sites.select_option(site)
            assert region.input_value() == "selected"
            assert sites.input_value() == site
            assert scene.locator("canvas").last.evaluate("""async c=>{
              await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
              return c.getContext('2d').getImageData(c.width/2,c.height/2,1,1).data[3]>0;
            }"""), site
        page.locator("#mode-app-btn").click()
        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        for route in ("server-macro", "theta-gamma", "rsa-01hz", "sws-plas", "breath-pacer"):
            page.locator("#atlas-pathway").select_option(route)
            structures.select_option("ocular")
            blocked = route != "breath-pacer"
            assert page.locator("#loop-play-btn").is_disabled() == blocked
            assert page.locator("#body-svg").get_attribute("data-blocked") == (
                "yes" if blocked else "no"
            )
            assert atlas.get_attribute("aria-pressed") == "true"
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_whole_body_failure_retains_thorax(public_page: Page, public_site_url: str) -> None:
    """A missing head pack leaves the previously rendered atlas usable."""
    page, _, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.route("**/sensory-head-data.js", lambda route: route.abort())
        page.locator(".volume-toggle").click()
        page.get_by_role("button", name="Thorax atlas").click()
        structures = page.get_by_label("Thorax structures")
        structures.wait_for()
        page.get_by_role("button", name="Body atlas").click()
        page.get_by_text("Previous atlas retained.", exact=False).wait_for()
        structures.select_option("heart")
        assert page.locator(".thorax-layers input:checked").count() == 1
        assert not exceptions and not external
    finally:
        page.context.close()


def test_whole_body_dispose_during_download(public_page: Page, public_site_url: str) -> None:
    """A delayed download must never replace a newly mounted viewer."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        toggle = page.locator(".volume-toggle")
        toggle.click()
        button = page.get_by_role("button", name="Body atlas")

        def unmount_before_delivery(route: Route) -> None:
            """Close the volume viewer before releasing the pending atlas response."""
            toggle.click()
            assert page.locator(".volume-scene").count() == 0
            route.continue_()

        page.route("**/sensory-body-data.js", unmount_before_delivery, times=1)
        with page.expect_response("**/sensory-body-data.js"):
            button.click()
        toggle.click()
        button.click()
        page.get_by_label("Body structures").wait_for()
        assert page.locator(".thorax-credit").count() == 1
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_reference_surface_light(public_page: Page, public_site_url: str) -> None:
    """Read the translucent wrist directly after rendering, before compositing."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=1360,
        height=940,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        scene = page.locator(".volume-scene")
        for variant in ("female", "male"):
            ref.select_option(variant)
            page.wait_for_function(
                """() => !document.querySelector('[aria-label="Reference anatomy"]').disabled"""
            )
            assert ref.input_value() == variant
            scene.scroll_into_view_if_needed()
            count, bright, edges = page.get_by_label("Atlas region").evaluate(
                """async region => {
                    const c = document.querySelector(".volume-scene canvas");
                    const gl = c.getContext("webgl2");
                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                    region.value = "left";
                    region.dispatchEvent(new Event("change"));
                    await new Promise(requestAnimationFrame);
                    const pixels = new Uint8Array(c.width * c.height * 4);
                    gl.readPixels(0, 0, c.width, c.height, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
                    let count = 0, bright = 0, edges = 0;
                    for (let i = 0; i < pixels.length; i += 4) {
                        // Half coverage at the silhouette, then the full 22 percent layer.
                        if (Math.abs(pixels[i+3] - 28) <= 1) edges++;
                        if (Math.abs(pixels[i+3] - 56) > 1) continue;
                        count++;
                        if (pixels[i] >= 31 && pixels[i+1] >= 46 && pixels[i+2] >= 47) bright++;
                    }
                    return [count, bright, edges];
                }"""
            )
            assert count > 1000
            assert bright > 0.06 * count, (variant, count, bright)
            assert edges > 30, (variant, edges)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_reference_wrist_framing(public_page: Page, public_site_url: str) -> None:
    """The default wrist camera includes the distal hand at every rotation."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        scene = page.locator(".volume-scene")
        # Distal skin vertices from each shipped mesh in chest-relative cm.
        for variant, tips in (
            ("female", ((41.406, 50.319, 4.675), (-42.838, 50.162, 4.538))),
            ("male", ((44.819, 52.919, 4.281), (-44.731, 52.206, 3.769))),
            ("bp3d", ((27.869, 57.875, 10.844), (-28.012, 57.875, 11.006))),
        ):
            ref.select_option(variant)
            page.wait_for_function(
                """() => !document.querySelector('[aria-label="Reference anatomy"]').disabled"""
            )
            assert ref.input_value() == variant
            for side, tip in zip(("left", "right"), tips, strict=True):
                page.get_by_label("Atlas region").select_option(side)
                scene.scroll_into_view_if_needed()
                radius = scene.locator("canvas").first.evaluate(
                    """async (canvas, tip) => {
                        await new Promise(r => requestAnimationFrame(
                            () => requestAnimationFrame(r)));
                        const gl = canvas.getContext("webgl2");
                        const program = gl.getParameter(gl.CURRENT_PROGRAM);
                        const uniform = key => gl.getUniform(
                            program, gl.getUniformLocation(program, key));
                        const centre = uniform("origin");
                        const scale = uniform("scale");
                        const distance = Math.hypot(...tip.map((v, i) => v - centre[i]));
                        return distance * Math.max(Math.abs(scale[0]), Math.abs(scale[1]));
                    }""",
                    list(tip),
                )
                assert 0.5 < radius < 0.95, (variant, side, radius)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_reference_anatomy_and_depth(public_page: Page, public_site_url: str) -> None:
    """Exercise reference-specific landmarks and the depth probe with a refused feedback path."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        urls: list[str] = []
        page.on("request", lambda req: urls.append(req.url))
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        scene = page.locator(".volume-scene")
        overlay = scene.locator("canvas").last
        sites = page.get_by_label("Inspect sensory site")
        for variant, count in (("female", 16), ("male", 15)):
            ref.select_option(variant)
            page.locator(".thorax-credit").get_by_text(
                f"Human Reference Atlas · {variant.title()}", exact=False
            ).wait_for()
            assert page.locator(".thorax-layers input[type=checkbox]").count() == count
            if variant == "female":
                assert not any("sensory-male-data" in url for url in urls)
            assert not any("sensory-thorax-data" in url for url in urls)
            ids = sites.locator("option").evaluate_all("opts=>opts.map(o=>o.value)")
            assert len(ids) == 20
            scene.scroll_into_view_if_needed()
            for site in ids:
                sites.select_option(site)
                assert page.get_by_label("Atlas region").input_value() == "selected"
                assert overlay.evaluate("""async c=>{
                  await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
                  return c.getContext('2d').getImageData(c.width/2,c.height/2,1,1).data[3]>0;
                }"""), site
            structures = page.get_by_label("Body structures")
            structures.select_option("pelvic")
            assert page.get_by_label("Atlas region").input_value() == "pelvis"
            assert page.locator(".thorax-layers input:checked").count() == (
                3 if variant == "female" else 2
            )
            structures.select_option("surface")
            page.get_by_label("Atlas region").select_option("chest")
            page.get_by_role("button", name="Inspect depth").click()
            report = page.locator(".atlas-depth")
            report.get_by_text("Skin", exact=False).wait_for()
            assert scene.evaluate("""node => {
              const box = node.getBoundingClientRect();
              const centre = box.top + box.height / 2;
              return centre > 0 && centre < innerHeight;
            }""")
            overlay.click(position={"x": 3, "y": 3})
            report.get_by_text("No enabled structure", exact=False).wait_for()
            overlay.press("Escape")
            assert report.is_hidden()
            assert sites.input_value() == ids[-1]
        page.locator("#mode-app-btn").click()
        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        for variant in ("female", "male", "bp3d"):
            ref.select_option(variant)
            page.wait_for_function(
                "()=>!document.querySelector('[aria-label=\"Reference anatomy\"]').disabled"
            )
            assert ref.input_value() == variant
            for route in ("server-macro", "theta-gamma", "rsa-01hz", "sws-plas", "breath-pacer"):
                page.locator("#atlas-pathway").select_option(route)
                assert page.locator("#loop-play-btn").is_disabled() == (route != "breath-pacer")
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_reference_anatomy_rollback(public_page: Page, public_site_url: str) -> None:
    """A failed switch preserves the active reference, selection and attribution."""
    page, _, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.route("**/sensory-male-data.js", lambda route: route.abort())
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        ref.select_option("female")
        page.get_by_label("Body structures").wait_for()
        sites = page.get_by_label("Inspect sensory site")
        sites.select_option("chest-ecg")
        ref.select_option("male")
        page.get_by_text("Previous atlas retained.", exact=False).wait_for()
        assert ref.input_value() == "female"
        assert "Female" in page.locator(".thorax-credit").inner_text()
        assert sites.input_value() == "chest-ecg"
        assert not exceptions and not external
    finally:
        page.context.close()


def test_reference_comparison_preserves_probe_and_refusal(
    public_page: Page, public_site_url: str
) -> None:
    """Compare a refused route and verify custom layer fallbacks."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator("#mode-app-btn").click()
        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        ref.select_option("female")
        structures = page.get_by_label("Body structures")
        structures.select_option("pelvic")
        scene = page.locator(".volume-scene")
        overlay = scene.locator("canvas").last
        overlay.press("ArrowLeft")
        page.locator(".thorax-layers summary").click()
        zoom = page.get_by_label("Atlas zoom")
        zoom.press("End")
        cut = page.get_by_label("Cut depth from the front")
        cut.press("ArrowLeft")
        page.get_by_role("button", name="Inspect depth").click()
        overlay.press("Shift+ArrowLeft")
        for target in ("male", "female"):
            page.get_by_role("button", name=f"Compare {target}").click()
            page.wait_for_function(
                "v=>document.querySelector('[aria-label=\"Reference anatomy\"]').value===v",
                arg=target,
            )
            assert page.get_by_label("Atlas region").input_value() == "pelvis"
            assert structures.input_value() == "pelvic"
            assert zoom.is_visible() and zoom.input_value() == "200"
            assert cut.input_value() == "23"
            assert page.locator(".atlas-depth").is_visible()
            assert page.locator("#loop-play-btn").is_disabled()
            assert page.locator("#body-svg").get_attribute("data-blocked") == "yes"
            assert scene.evaluate("e=>e.getBoundingClientRect().right<=innerWidth")
        overlay.press("Escape")
        page.get_by_role("checkbox", name="Ovaries").uncheck()
        assert structures.input_value() == "custom"
        page.get_by_role("button", name="Compare male").click()
        page.get_by_text("No selected layers in this reference.", exact=False).wait_for()
        assert structures.input_value() == "all"
        structures.select_option("pelvic")
        page.get_by_role("checkbox", name="Urinary bladder").check()
        page.get_by_role("button", name="Compare female").click()
        page.get_by_text("Showing shared layers only.", exact=False).wait_for()
        assert page.locator(".thorax-layers input:checked").count() == 1
        assert page.get_by_role("checkbox", name="Urinary bladder").is_checked()
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_depth_isolation_and_drag(public_page: Page, public_site_url: str) -> None:
    """Keep the probe independent of the layer mask, refusal and selected sensor."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator("#mode-app-btn").click()
        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        ref.select_option("female")
        page.get_by_label("Atlas region").select_option("chest")
        sites = page.get_by_label("Inspect sensory site")
        before = sites.input_value()
        scene = page.locator(".volume-scene")
        page.get_by_role("button", name="Inspect depth").click()
        report = page.locator(".atlas-depth")
        report.get_by_text("Skin", exact=False).wait_for()
        isolate = page.get_by_label("Isolate probed layer")
        scene.scroll_into_view_if_needed()
        full = scene.screenshot()
        isolate.select_option("skin")
        assert scene.screenshot() != full
        assert page.locator(".thorax-layers input:checked").count() == 16
        page.get_by_role("button", name="Compare male").click()
        page.get_by_role("button", name="Compare female").wait_for()
        assert isolate.input_value() == "skin"
        assert page.locator("#loop-play-btn").is_disabled()
        canvas = scene.locator("canvas").last
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        assert box
        pose = page.locator(".camera-angles").inner_text()
        assert "Yaw" in pose
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] + 2, box["y"] + 2, steps=6)
        page.mouse.up()
        report.get_by_text("No enabled structure", exact=False).wait_for()
        assert page.locator(".camera-angles").inner_text() == pose
        assert isolate.input_value() == ""
        assert page.get_by_role("button", name="Place on skin").is_disabled()
        assert sites.input_value() == before
        assert page.locator("#body-svg").get_attribute("data-blocked") == "yes"
        canvas.press("Escape")
        assert isolate.is_hidden()
        assert page.locator(".thorax-layers input:checked").count() == 15
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_depth_crosshair_stays_on_a_phone_screen(public_page: Page, public_site_url: str) -> None:
    """The first readout wraps and moves the body down; the crosshair returns to the screen."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    centre = """() => {
      const { top, height } = document.querySelector('.volume-scene').getBoundingClientRect();
      return top + height / 2;
    }"""
    # The browser may move the page when its height changes, so measure from the button above.
    below_toggle = f"""() => ({centre})()
      - document.querySelector('.volume-toggle').getBoundingClientRect().top"""
    try:
        page.locator(".volume-toggle").click()
        reference = page.get_by_label("Reference anatomy")
        probe = page.get_by_role("button", name="Inspect depth")
        readout = page.get_by_text("Near to far", exact=False)
        reference.select_option("male")
        page.wait_for_function(
            "() => !document.querySelector('[aria-label=\"Reference anatomy\"]').disabled"
        )
        probe.evaluate("button => button.click()")
        readout.wait_for()
        text = readout.evaluate("""node => {
          const lines = document.createRange();
          lines.selectNodeContents(node);
          return lines.getBoundingClientRect().height;
        }""")
        opened = page.evaluate(below_toggle)
        probe.evaluate("button => button.click()")
        grown = opened - page.evaluate(below_toggle)
        assert grown > text > 0

        # A new reference starts with an empty readout. Leave room for the controls that open
        # with the click and for half of its text.
        reference.select_option("female")
        page.wait_for_function(
            "() => !document.querySelector('[aria-label=\"Reference anatomy\"]').disabled"
        )
        page.evaluate(
            "room => scrollBy(0, room - innerHeight)",
            page.evaluate(centre) + grown - text / 2,
        )
        assert 844 < page.evaluate(centre) + grown < 844 + text
        probe.evaluate("button => button.click()")
        readout.wait_for()
        page.wait_for_function(
            f"() => {{ const y = ({centre})(); return 0 < y && y < innerHeight; }}", timeout=120_000
        )
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_long_device_lists_fold_on_phones(public_page: Page, public_site_url: str) -> None:
    """A phone shows the first devices of a site; the others open on request and stay open."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        rows = page.locator("#insp-devices li.device-row")
        fold = page.locator("#insp-devices details.mobile-fold")
        total = rows.count()
        assert total > 6

        def visible() -> int:
            """Count visible device rows in the mobile inspector."""
            return sum(row.is_visible() for row in rows.all())

        assert visible() == 5
        summary = fold.locator("summary.mobile-fold-summary")
        assert f"Show {total - 5} more devices" in summary.inner_text()
        box = summary.bounding_box()
        assert box is not None and box["height"] >= 44
        summary.press("Enter")
        assert visible() == total

        # Another site has its own list, and the first one stays open for the reader.
        page.locator('.site-marker[data-site-id="forehead-ppg"]').dispatch_event("click")
        assert fold.count() == 0
        assert visible() == rows.count()
        page.locator('.site-marker[data-site-id="chest-ecg"]').dispatch_event("click")
        assert visible() == total

        # A wide window lists every device without a control.
        summary.press("Enter")
        assert visible() == 5
        page.set_viewport_size({"width": 1280, "height": 900})
        page.wait_for_function("!document.querySelector('#insp-devices details.mobile-fold')")
        assert visible() == total
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_surface_section_tracks_registered_sites(public_page: Page, public_site_url: str) -> None:
    """Verify the skin intersection, visible hit target and section share model coordinates."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        cut = page.get_by_label("Cut depth from the front")
        sites = page.get_by_label("Inspect sensory site")
        overlay = page.locator(".volume-scene canvas").last
        probe = page.get_by_role("button", name="Inspect depth")
        report = page.locator(".atlas-depth")
        for variant in ("female", "male", "bp3d"):
            ref.select_option(variant)
            page.wait_for_function(
                "v=>document.querySelector('[aria-label=\"Reference anatomy\"]').value===v",
                arg=variant,
            )
            sites.select_option("chest-ecg")
            overlay.scroll_into_view_if_needed()
            probe.click()
            report.get_by_text("Skin", exact=False).wait_for()
            cut.press("Home")
            report.get_by_text("No enabled structure", exact=False).wait_for()
            assert cut.get_attribute("aria-valuetext") == "Z -18 cm · Selected site outside cut"
            overlay.press("Escape")
            overlay.press("ArrowLeft")
            assert overlay.evaluate("""async c=>{
              await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
              return c.getContext('2d').getImageData(c.width/2,c.height/2,1,1).data[3]===0;
            }""")
            assert sites.input_value() == "chest-ecg"
            cut.press("End")
            assert overlay.evaluate("""async c=>{
              await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
              return c.getContext('2d').getImageData(c.width/2,c.height/2,1,1).data[3]>0;
            }""")
            assert cut.get_attribute("aria-valuetext") == "Full view"
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_skin_visibility_during_rotation(public_page: Page, public_site_url: str) -> None:
    """Keep the far chest marked behind skin on both moving and settled frames."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        page.get_by_label("Reference anatomy").select_option("female")
        page.get_by_label("Atlas region").select_option("full")
        page.get_by_label("Inspect sensory site").select_option("chest-ecg")
        page.get_by_role("button", name="Turn 180°").click()
        status = page.get_by_text("Selected site behind skin", exact=False)
        scene = page.locator(".volume-scene")
        scene.scroll_into_view_if_needed()
        status.wait_for()
        frames = status.evaluate("""async status => {
            const [body, overlay] = document.querySelectorAll('.volume-scene canvas');
            const frames = [];
            const observer = new MutationObserver(() => frames.push([
                body.height, !status.hidden && status.textContent.includes('behind skin')
            ]));
            observer.observe(body, {attributes: true, attributeFilter: ['height']});
            try {
                overlay.dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowRight'}));
                const end = performance.now() + 5000;
                while (frames.length < 2 && performance.now() < end) {
                    await new Promise(requestAnimationFrame);
                }
                return frames;
            } finally {
                observer.disconnect();
            }
        }""")
        assert len(frames) == 2 and frames[0][0] < frames[1][0], frames
        assert all(behind for _, behind in frames), frames
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_skin_occlusion_follows_camera_and_layers(public_page: Page, public_site_url: str) -> None:
    """A chest marker remains registered but lies behind the skin in the reverse view."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        ref = page.get_by_label("Reference anatomy")
        sites = page.get_by_label("Inspect sensory site")
        turn = page.get_by_role("button", name="Turn 180°")
        message = page.get_by_text("Selected site behind skin", exact=False)
        for variant in ("female", "male", "bp3d"):
            ref.select_option(variant)
            page.wait_for_function(
                "v=>document.querySelector('[aria-label=\"Reference anatomy\"]').value===v",
                arg=variant,
            )
            sites.select_option("chest-ecg")
            page.locator(".volume-scene").scroll_into_view_if_needed()
            page.locator(".thorax-layers summary").click()
            skin = page.get_by_role("checkbox", name="Skin", exact=True)
            assert skin.is_checked()
            turn.click()
            message.wait_for()
            skin.uncheck()
            message.wait_for(state="hidden")
            skin.check()
            message.wait_for()
            turn.click()
            message.wait_for(state="hidden")
            assert sites.input_value() == "chest-ecg"
            assert page.get_by_label("Atlas region").input_value() == "selected"
            page.locator(".thorax-layers summary").click()
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_calibrate_skin_site(public_page: Page, public_site_url: str) -> None:
    """The placement follows only this sensor on this specimen."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        page.get_by_role("button", name="Body atlas").click()
        page.get_by_label("Body structures").wait_for()
        sites = page.get_by_label("Inspect sensory site")
        sites.select_option("chest-ecg")
        page.get_by_role("button", name="Inspect depth").click()
        canvas = page.locator(".volume-scene canvas").last
        canvas.press("Shift+ArrowRight")
        page.get_by_role("button", name="Place on skin").click(timeout=120_000)
        info = page.locator(".atlas-calibration")
        info.get_by_text("mm offset", exact=False).wait_for(timeout=120_000)
        sites.select_option("chest-hr")
        canvas.scroll_into_view_if_needed()
        info.get_by_text("Reference", exact=False).wait_for(timeout=120_000)
        sites.select_option("chest-ecg")
        canvas.scroll_into_view_if_needed()
        info.get_by_text("mm offset", exact=False).wait_for(timeout=120_000)
        page.get_by_role("button", name="Reset site").click()
        info.get_by_text("Reference", exact=False).wait_for(timeout=120_000)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_private_surface_profile(public_page: Page, public_site_url: str) -> None:
    """Exercise file import, placement and restoration without network transfer."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        writes: list[str] = []
        page.on("request", lambda r: writes.append(r.url) if r.method != "GET" else None)
        scan = page.get_by_label("Body scan OBJ")
        sample = b"v -330 415 140\nv 330 415 140\nv 330 -1305 140\nv -330 -1305 140\n"
        sample += b"v 0 0 -140\nf 1 2 3\nf 1 3 4\nf 3 4 5\n"
        scan.set_input_files({"name": "fragment.obj", "mimeType": "text/plain", "buffer": sample})
        page.get_by_text("Missing surface bands", exact=False).wait_for()
        # Exercise the actual reference surface in centimetres, including an unused outlier.
        from fluctara.sensory_atlas import reference_pack

        header, payload = reference_pack("body").split(b"\n", 1)
        skin = json.loads(header)["layers"][-1]
        assert skin["title"] == "Skin"
        mesh = gzip.decompress(payload)
        end = len(mesh) - 2 * skin["indices"]
        vertices = mesh[end - 6 * skin["vertices"] : end]
        lines = [
            f"v {x / 160} {-y / 160} {z / 160}" for x, y, z in struct.iter_unpack("<hhh", vertices)
        ]
        lines.extend(
            f"f {a + 1} {b + 1} {c + 1}" for a, b, c in struct.iter_unpack("<HHH", mesh[end:])
        )
        lines.extend(["v 900 900 900", "f -1 -1 -1"])
        data = "\n".join(lines).encode()
        scan.set_input_files({"name": "body.obj", "mimeType": "text/plain", "buffer": data})
        page.get_by_text("1719 mm tall · OBJ units cm", exact=False).wait_for()
        page.get_by_label("Inspect sensory site").select_option("chest-ecg")
        page.get_by_role("button", name="Inspect depth").click()
        page.locator(".volume-scene canvas").last.press("Shift+ArrowRight")
        page.get_by_role("button", name="Place on skin").click()
        with page.expect_download() as event:
            page.get_by_role("button", name="Save calibration").click()
        path = event.value.path()
        assert path
        saved = json.loads(path.read_bytes())
        validate_report("sensory-calibration", saved)
        assert list(saved["sites"]) == ["chest-ecg"]
        # Reset in the same event turn, after the real File read has started.
        profile = page.get_by_label("Calibration file")
        profile.evaluate(
            """input => input.addEventListener('change', () => {
              const box = input.closest('.atlas-calibration');
              [...box.querySelectorAll('button')].find(b => b.textContent === 'Reset site').click();
            }, {once:true})"""
        )
        profile.set_input_files(path)
        info = page.locator(".atlas-calibration")
        info.get_by_text("Reference", exact=False).wait_for(timeout=120_000)
        page.get_by_role("button", name="Save calibration").click()
        info.get_by_text("Place a sensor first").wait_for(timeout=120_000)
        profile.set_input_files(path)
        page.get_by_text("Restored sites", exact=False).wait_for()
        repeated = json.dumps(saved).replace(
            '"chest-ecg":', '"chest-\\u0065cg":[1,2,3],"chest-ecg":'
        )
        profile.set_input_files(
            {"name": "repeated.json", "mimeType": "application/json", "buffer": repeated.encode()}
        )
        page.get_by_text("No changes", exact=False).wait_for()
        with page.expect_download() as after:
            page.get_by_role("button", name="Save calibration").click()
        assert json.loads(after.value.path().read_bytes()) == saved
        profile.set_input_files(
            {
                "name": "unexpected.json",
                "mimeType": "application/json",
                "buffer": json.dumps(dict(saved, patient_id="unexpected")).encode(),
            }
        )
        page.get_by_text("No changes", exact=False).wait_for()
        assert page.get_by_role("button", name="Reset site").is_enabled()
        profile.set_input_files(
            {"name": "invalid.json", "mimeType": "application/json", "buffer": b"{}"}
        )
        page.get_by_text("No changes", exact=False).wait_for()
        assert page.get_by_role("button", name="Reset site").is_enabled()
        assert writes == []
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_registered_organ_surface(public_page: Page, public_site_url: str) -> None:
    """Reimport the actual heart and skin in one frame and reject out-of-frame changes."""
    from fluctara.sensory_atlas import reference_pack

    rows = ["o FLUCTARA-Region"]
    offset = 0
    for name, index in (("body", -1), ("thorax", 0)):
        header, payload = reference_pack(name).split(b"\n", 1)
        layer = json.loads(header)["layers"][index]
        mesh = gzip.decompress(payload)
        if name == "thorax":
            rows.append("o FLUCTARA-Heart")
        size = layer["vertices"] * 6 + layer["indices"] * 2
        part = mesh[:size] if index == 0 else mesh[-size:]
        pivot = layer["vertices"] * 6
        rows.extend(
            f"v {x / 16} {-y / 16} {z / 16}" for x, y, z in struct.iter_unpack("<hhh", part[:pivot])
        )
        rows.extend(
            f"f {a + offset + 1} {b + offset + 1} {c + offset + 1}"
            for a, b, c in struct.iter_unpack("<HHH", part[pivot:])
        )
        offset += layer["vertices"]
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        scan = page.get_by_label("Body scan OBJ")
        scan.set_input_files(
            {"name": "organs.obj", "mimeType": "text/plain", "buffer": "\n".join(rows).encode()}
        )
        page.get_by_text("Regional scan", exact=False).wait_for()
        assert page.get_by_label("Inspect sensory site").is_disabled()
        page.locator(".thorax-layers summary").click()
        page.get_by_label("Heart", exact=True).uncheck()
        assert page.locator(".thorax-layers input:checked").count() == 1
        page.get_by_role("button", name="Inspect depth").click()
        assert page.get_by_role("button", name="Place on skin").count() == 0

        # Use separate, unequal surfaces within the actual registered body frame.
        def bilateral(left_x: float, right_x: float) -> bytes:
            """Place the left and right kidney meshes at independent OBJ coordinates."""
            parts = rows.copy()
            for i, (side, x) in enumerate((("Left", left_x), ("Right", right_x))):
                j = offset + 3 * i
                parts.extend(
                    [
                        f"o FLUCTARA-{side}Kidney",
                        f"v {x} 0 0",
                        f"v {x} {3 + i} 0",
                        f"v {x} 0 3",
                        f"f {j + 1} {j + 2} {j + 3}",
                    ]
                )
            return "\n".join(parts).encode()

        scan.set_input_files(
            {"name": "swapped.obj", "mimeType": "text/plain", "buffer": bilateral(-2, 3)}
        )
        page.get_by_text("Check left/right labels", exact=False).wait_for()
        assert page.locator(".thorax-layers input:checked").count() == 1
        assert page.get_by_label("Inspect sensory site").is_disabled()
        scan.set_input_files(
            {"name": "paired.obj", "mimeType": "text/plain", "buffer": bilateral(2, -3)}
        )
        page.get_by_label("LeftKidney", exact=True).wait_for(state="attached")
        assert page.get_by_label("RightKidney", exact=True).count() == 1
        if not page.get_by_label("Heart", exact=True).is_visible():
            page.locator(".thorax-layers summary").click()
        page.get_by_label("Heart", exact=True).uncheck()
        motion = ["o FLUCTARA-Motion50", *rows[1:]]
        rows[rows.index("o FLUCTARA-Heart") + 1] = "v 1000 0 0"
        scan.set_input_files(
            {"name": "invalid.obj", "mimeType": "text/plain", "buffer": "\n".join(rows).encode()}
        )
        page.get_by_text("Organ outside skin bounds", exact=False).wait_for()
        assert page.locator(".thorax-layers input:checked").count() == 3
        scan.set_input_files(
            {"name": "phase.obj", "mimeType": "text/plain", "buffer": "\n".join(motion).encode()}
        )
        page.get_by_text("Predicted phase 50", exact=False).wait_for()
        assert page.get_by_label("Inspect sensory site").is_disabled()
        assert page.get_by_role("button", name="Place on skin").count() == 0
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_volume_camera_presets(public_page: Page, public_site_url: str) -> None:
    """Switch anatomical sides without resetting the layer, cut, framing or selection."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        page.get_by_label("Inspect sensory site").select_option("chest-ecg")
        page.get_by_label("Volume layers").select_option("neural")
        page.get_by_label("Volume framing").select_option("torso")
        cut = page.get_by_label("Cut depth from the front")
        cut.fill("8")
        panel = page.get_by_role("group", name="Anatomical camera")
        for yaw, name in [(90, "Right"), (180, "Back"), (270, "Left"), (0, "Front")]:
            button = panel.get_by_role("button", name=f"{name} camera view")
            button.click()
            panel.get_by_text(f"Yaw {yaw}° · Tilt 0°", exact=True).wait_for()
            assert button.get_attribute("aria-pressed") == "true"
            assert panel.locator('[aria-pressed="true"]').count() == 1
            assert page.get_by_label("Volume framing").input_value() == "torso"
            assert page.get_by_label("Volume layers").input_value() == "neural"
            assert page.get_by_label("Inspect sensory site").input_value() == "chest-ecg"
            assert cut.input_value() == "8"
        page.locator(".volume-scene canvas").last.press("ArrowUp")
        panel.get_by_text("Yaw 0° · Tilt 9°", exact=True).wait_for()
        assert not panel.locator('[aria-pressed="true"]').count()
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_camera_theme_keeps_anatomical_view(public_page: Page, public_site_url: str) -> None:
    """Change the control palette without changing the anatomy, angle or sensor."""
    from playwright.sync_api import expect

    page = public_page
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(public_site_url + "/sensory/")
    page.locator(".volume-toggle").click()
    page.get_by_label("Inspect sensory site").select_option("chest-ecg")
    side = page.get_by_role("button", name="Right camera view")
    side.click()
    scene = page.locator(".volume-scene")
    background = "e => getComputedStyle(e).background"
    original = scene.evaluate(background)
    expect(side).to_have_css("background-color", "rgb(16, 40, 47)")
    toggle = page.locator(".theme-toggle")
    toggle.click()
    expect(side).to_have_css("background-color", "rgb(0, 108, 123)")
    assert scene.evaluate(background) == original
    assert side.get_attribute("aria-pressed") == "true"
    assert page.get_by_label("Inspect sensory site").input_value() == "chest-ecg"
    toggle.click()
    expect(side).to_have_css("background-color", "rgb(16, 40, 47)")


def test_open_matching_reference_section(public_page: Page, public_site_url: str) -> None:
    """Open only the original HRA plane, retaining the site and camera in Sensory."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        launch = page.get_by_role("button", name="Open reference section")
        assert launch.count() == 0
        sites = page.get_by_label("Inspect sensory site")
        sites.select_option("chest-ecg")
        ref = page.get_by_label("Reference anatomy")
        for model, height, expected in (
            ("female", 4252, "Section 43 / 165"),
            ("male", 4451, "Section 45 / 182"),
        ):
            ref.select_option(model)
            page.locator(".thorax-credit").get_by_text(
                f"Human Reference Atlas · {model.title()}", exact=False
            ).wait_for()
            side = page.get_by_role("button", name="Right camera view")
            side.click()
            with page.context.expect_page() as opened:
                launch.click()
            viewer = opened.value
            viewer.locator("#wi").filter(has_text=expected).wait_for()
            assert (
                viewer.url
                == f"{public_site_url}/human-holonomic-atlas/body.html#hra1/{model}/{height}"
            )
            contract("sensory-section-link").validate(viewer.evaluate("location.hash"))
            assert viewer.evaluate("window.opener === null && document.referrer === ''")
            assert viewer.locator("#ws").input_value() == model
            assert viewer.locator("#wo").input_value() == "skin"
            assert "Local calibration is excluded" in viewer.locator("#woriginText").inner_text()
            viewer.locator("#ws").select_option("male" if model == "female" else "female")
            viewer.locator("#wo").select_option("heart")
            viewer.locator("#wreturn").click()
            assert viewer.locator("#wi").inner_text() == expected
            assert viewer.locator("#ws").input_value() == model
            viewer.close()
            assert sites.input_value() == "chest-ecg"
            assert side.get_attribute("aria-pressed") == "true"
        page.get_by_role("button", name="Thorax atlas").click()
        page.locator(".thorax-credit").get_by_text("BodyParts3D", exact=False).first.wait_for()
        assert launch.count() == 0
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [320, 1360])
def test_device_pair_across_filters(public_page: Page, public_site_url: str, width: int) -> None:
    """Compare two catalogue records without losing filters, keyboard focus or technical detail."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=width,
        height=844,
        reduced_motion="reduce",
    )
    try:
        if width == 320:
            fold = page.locator("#device-directory summary.mobile-fold-summary")
            assert f"all {len(DEVICE_CATALOG)} catalogued devices" in fold.inner_text()
            fold.click()
        shown = 6 if width == 320 else 24
        assert (
            f"showing {shown} of {len(DEVICE_CATALOG)}"
            in page.locator("#dir-count").inner_text().lower()
        )
        search = page.locator("#guide-search")
        cyton = page.get_by_role("button", name="Compare OpenBCI Cyton", exact=True)
        cyton.press("Space")
        tray = page.locator(".compare-tray")
        compare = tray.get_by_role("button", name="Compare")
        assert compare.is_disabled()
        search.fill("polar")
        polar = page.get_by_role("button", name="Compare Polar H10", exact=True)
        polar.click()
        assert compare.is_enabled()
        search.fill("no matching adapter")
        assert page.locator(".dir-empty").is_visible()
        compare.press("Enter")
        panel = page.get_by_role("dialog", name="Device comparison")
        assert panel.locator("thead th").all_text_contents() == ["OpenBCI Cyton", "Polar H10"]
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        cells = panel.locator("tbody td").all_text_contents()
        for column, title in enumerate(["OpenBCI Cyton", "Polar H10"]):
            record = page.evaluate(
                "name => window.FLUCTARA_BODY_MAP.guide.device_directory"
                ".find(d => d.display_name === name)",
                title,
            )
            values = cells[column::2]
            assert record["qualification"]["label"] == values[1]
            assert record["price_label"] == values[4]
            assert ", ".join(record["platforms"]) == values[6]
            assert all(item["requirement"] in values[7] for item in record["loops"])
            assert values[8] == record["detail"]
        page.keyboard.press("Escape")
        assert compare.evaluate("el => document.activeElement === el")
        page.locator("#facet-reset").click()
        assert cyton.get_attribute("aria-pressed") == "true"
        assert page.locator(".compare-toggle").first.is_disabled()
        cyton.click()
        assert compare.is_disabled()
        cyton.click()
        compare.click()
        panel.get_by_role("button", name="Close").click()
        tray.get_by_role("button", name="Clear").click()
        assert tray.is_hidden()
        assert search.evaluate("el => document.activeElement === el")
        assert page.locator(".compare-toggle:disabled").count() == 0
        first = page.locator("#device-cards .dev-card").first
        first.get_by_text("Integration details", exact=True).click()
        assert first.locator(".dev-card-detail").is_visible()
        assert first.locator("details.qual-dossier").count() == 1
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_mobile_inventory_routes_and_keyboard(public_page: Page, public_site_url: str) -> None:
    """Keep all five fields on screen and distinguish directory links from row activation."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=320,
        height=844,
        reduced_motion="reduce",
    )
    try:
        fold = page.locator(".table-section summary.mobile-fold-summary")
        assert f"{len(INTERFACE_SPECS)}-site" in fold.inner_text()
        fold.click()
        wrap = page.locator(".table-section .table-wrap")
        assert wrap.evaluate("el => el.scrollWidth <= el.clientWidth")
        rows = page.locator("#inventory-tbody tr:not([hidden])")
        assert rows.count() == len(INTERFACE_SPECS)
        assert rows.evaluate_all(
            """rows => rows.every(row => row.cells.length === 5 &&
                [...row.cells].every(cell => cell.getBoundingClientRect().right <= innerWidth &&
                    cell.scrollWidth <= cell.clientWidth + 1))"""
        )
        target = rows.nth(1)
        name = target.locator("th").inner_text()
        target.press("Enter")
        assert page.locator("#inventory-tbody tr.is-selected:focus th").inner_text() == name
        link = rows.first.locator('a[href*="#site-"]')
        # The row handler must leave Enter on a nested link alone.
        assert link.evaluate(
            """link => link.dispatchEvent(new KeyboardEvent('keydown',
                {key:'Enter', bubbles:true, cancelable:true}))"""
        )
        assert page.locator("#inventory-tbody tr.is-selected th").inner_text() == name
        href = link.get_attribute("href")
        assert href
        _assert_clean_audit(page, errors, exceptions, external)
        link.press("Enter")
        page.wait_for_url(public_site_url + href)
        assert page.locator("section:target").get_attribute("id") == href.split("#")[1]
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_device_guides_without_scripts(public_page: Page, public_site_url: str) -> None:
    """Traverse a file-only model in both directions and reflow each guide."""
    context = _browser_from_page(public_page).new_context(
        java_script_enabled=False, reduced_motion="reduce", viewport={"width": 320, "height": 844}
    )
    try:
        page = context.new_page()
        base = public_site_url + "/sensory/devices/"
        page.goto(base)
        guides = page.locator(".ref-links a").evaluate_all("els => els.map(a => a.href)")
        assert set(guides) == {
            base + route + "/" for route in ("boards", "signals", "accounts", "recordings")
        }
        for url in guides:
            response = page.goto(url)
            assert response is not None and response.status == 200
            active = page.locator('.ref-links a[aria-current="page"]')
            assert active.evaluate("a => a.href") == url
            for width in (320, 390, 768, 1360):
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth") <= width, url
                assert page.locator(
                    ".ref-links a, article, .ref-boards li, .ref-sources a"
                ).evaluate_all(
                    """els => els.every(el => {
                        const box = el.getBoundingClientRect();
                        return box.height >= 24 && box.left >= -1 && box.right <= innerWidth + 1 &&
                            el.scrollWidth <= el.clientWidth + 1;
                    })"""
                ), (url, width)

        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(base + "sensors/#emotibit")
        model = page.locator(".dl > span:target").get_by_role("link", name="EmotiBit", exact=True)
        model.press("Enter")
        page.wait_for_url(base + "boards/#emotibit")
        assert page.locator(".ref-models li:target:focus small").inner_text() == (
            "Local file only · no live connection"
        )
        page.keyboard.press("Tab")
        assert page.locator("a:focus").inner_text() == "ID 47"
        page.keyboard.press("Enter")
        page.wait_for_url(base + "recordings/#board-47")
        assert page.locator(".ref-boards li:target:focus small").inner_text() == "File replay only"
        for board in (3, 4, 5, 6, 67):
            row = page.locator(f"#board-{board}")
            assert row.locator("small").inner_text() == "File replay only"
            assert row.locator("a").count() == 0
        page.keyboard.press("Tab")
        assert page.locator("a:focus").inner_text() == "EmotiBit"
        page.keyboard.press("Enter")
        page.wait_for_url(base + "boards/#emotibit")
        assert page.locator(".ref-models li:target:focus").is_visible()
    finally:
        context.close()


def test_sensory_inventory_reflow_without_scripts(public_page: Page, public_site_url: str) -> None:
    """Follow static inventory links to every directory page on narrow and wide screens."""
    context = _browser_from_page(public_page).new_context(java_script_enabled=False)
    try:
        page = context.new_page()
        page.goto(public_site_url + "/sensory/")
        links = _inventory_links(page)
        assert set(links) == {spec.id for spec in INTERFACE_SPECS}
        routes = {"/sensory/devices/"} | {href.split("#")[0] for href in links.values()}
        for route in sorted(routes):
            response = page.goto(public_site_url + route)
            assert response is not None and response.status == 200
            for site, href in links.items():
                if href.split("#")[0] == route:
                    assert page.locator(f"section#site-{site} .dl > span").first.is_visible()
            for width in (320, 390, 768, 1360):
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth") <= width, route
                assert page.locator("main .dl > span, main .dl a, #sites a").evaluate_all(
                    """els => els.length > 0 && els.every(el => {
                        const box = el.getBoundingClientRect();
                        return box.width > 0 && box.left >= -1 && box.right <= innerWidth + 1 &&
                            el.scrollWidth <= el.clientWidth + 1;
                    })"""
                ), (route, width)
    finally:
        context.close()


def test_directory_to_atlas_round_trip(public_page: Page, public_site_url: str) -> None:
    """Follow a second site, change anatomy views and get back to the filtered catalogue."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator('[data-dir="acts"]').click()
        page.locator('[data-status="planned"]').click()
        page.locator("#device-directory summary.mobile-fold-summary").click()
        search = page.locator("#guide-search")
        search.fill("muse")
        card = page.locator('#device-cards [data-device-type="muse_2"]').first
        card.locator(".compare-toggle").click()
        launch = card.get_by_role("button", name="Show Forehead on map for Muse 2")
        launch.press("Enter")
        preview = page.locator(".device-preview")
        assert preview.is_visible()
        assert preview.locator("[data-preview-site]:focus").get_attribute("aria-pressed") == "true"
        assert "temporarily widened" in preview.inner_text()
        assert page.locator('.site-marker.is-selected[data-site-id="forehead-ppg"]').count() == 1
        assert (
            page.locator("#insp-devices .is-preview-device").get_attribute("data-device-type")
            == "muse_2"
        )
        assert page.locator(".sensory-volume").count() == 0
        page.locator(".volume-toggle").click()
        picker = page.get_by_label("Inspect sensory site")
        assert picker.input_value() == "forehead-ppg"
        preview.locator('[data-preview-site="scalp-eeg"]').click()
        assert picker.input_value() == "scalp-eeg"
        # The phone folds a long device list; the previewed device opens it.
        assert page.locator("#insp-devices .is-preview-device").is_visible()
        routes = page.locator("#atlas-pathway")
        assert routes.locator("option", has_text="This site").count() == 2
        assert routes.input_value() == ""
        routes.select_option("sws-plas")
        page.get_by_label("Reference anatomy").select_option("male")
        region = page.get_by_label("Atlas region")
        region.select_option("chest")
        preview.locator('[data-preview-site="head-imu"]').click()
        assert picker.input_value() == "head-imu"
        assert region.input_value() == "selected"
        page.locator('[aria-label="Left camera view"][aria-pressed="true"]').wait_for()
        assert (
            page.get_by_label("Cut depth from the front").get_attribute("aria-valuetext")
            == "Full view"
        )
        assert routes.input_value() == "sws-plas"
        assert routes.locator("option", has_text="This site").count() == 0
        preview.get_by_role("button", name="Back to device").click()
        assert launch.evaluate("el => document.activeElement === el")
        assert search.input_value() == "muse"
        assert card.locator(".compare-toggle").get_attribute("aria-pressed") == "true"
        assert page.locator('[data-dir="acts"]').get_attribute("aria-pressed") == "true"
        assert page.locator('[data-status="planned"]').get_attribute("aria-pressed") == "true"
        assert page.locator(".device-preview").count() == 0
        assert page.locator(".volume-toggle").get_attribute("aria-pressed") == "true"
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def _calibration_points_in_memory(page: Page, xyz: list[float]) -> int:
    """Count copies of one synthetic triple without keeping the observed arrays alive."""
    page.request_gc()
    session = page.context.new_cdp_session(page)
    group = "calibration-reference"
    try:
        prototype = session.send(
            "Runtime.evaluate", {"expression": "Array.prototype", "objectGroup": group}
        )["result"]
        objects = session.send(
            "Runtime.queryObjects",
            {"prototypeObjectId": prototype["objectId"], "objectGroup": group},
        )["objects"]
        result = session.send(
            "Runtime.callFunctionOn",
            {
                "objectId": objects["objectId"],
                "objectGroup": group,
                "functionDeclaration": """function (x, y, z) {
                    return this.filter(p => Array.isArray(p) && p.length === 3 &&
                        p[0] === x && p[1] === y && p[2] === z).length;
                }""",
                "arguments": [{"value": coordinate} for coordinate in xyz],
                "returnByValue": True,
            },
        )
        assert "exceptionDetails" not in result
        return int(result["result"]["value"])
    finally:
        try:
            session.send("Runtime.releaseObjectGroup", {"objectGroup": group})
        finally:
            session.detach()


def test_replaced_and_rejected_calibration_points(public_page: Page, public_site_url: str) -> None:
    """An open skin must not pin the previous profile or a partly checked import."""
    path = Path(__file__).resolve().parents[2] / "tests/fixtures/sensory/calibration-v1.json"
    full = json.loads(path.read_bytes())["bp3d"]
    legacy = {**full, "sites": dict(full["sites"])}
    point = legacy["sites"].pop("surface-emg")
    validate_report("sensory-calibration", legacy)
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        page.get_by_label("Reference anatomy").select_option("bp3d")
        page.get_by_role("button", name="Inspect depth").click()
        info = page.locator(".atlas-calibration")

        def load(data: dict[str, object], status: str) -> None:
            """Select a calibration file and wait for its expected status in the viewer."""
            page.get_by_label("Calibration file").set_input_files(
                {
                    "name": "reference.json",
                    "mimeType": "application/json",
                    "buffer": json.dumps(data).encode(),
                }
            )
            info.get_by_text(status, exact=True).wait_for()

        load(legacy, "Restored sites · 19")
        initial = _calibration_points_in_memory(page, point)
        load(full, "Restored sites · 20")
        assert _calibration_points_in_memory(page, point) > initial
        load(legacy, "Restored sites · 19")
        assert _calibration_points_in_memory(page, point) == initial
        # The valid point reaches the surface before the unknown site rejects the file.
        invalid = {**full, "sites": {"surface-emg": point, "unknown": point}}
        load(invalid, "Invalid calibration or different reference. No changes.")
        assert _calibration_points_in_memory(page, point) == initial
        with page.expect_download() as event:
            info.get_by_role("button", name="Save calibration").click()
        saved = event.value.path()
        assert saved and json.loads(saved.read_bytes()) == legacy
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_concurrent_atlas_reads(public_page: Page, public_site_url: str) -> None:
    """Share decoded stock meshes without sharing addresses, aborts or a later view."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        results = page.evaluate(
            """async () => {
                const url = new URL('../js/sensory-thorax.js', location.href);
                const {loadStructure, unpackAtlas} = await import(url.href);
                const cache = new Map();
                const old = new AbortController();
                const {signal} = new AbortController();
                const pending = loadStructure('#structure/female/uterus', old.signal, cache);
                old.abort();
                const [cancelled, first, next] = await Promise.all([
                    pending,
                    loadStructure('#structure/female/kidneys', signal, cache),
                    loadStructure('#structure/female/uterus', signal, cache),
                ]);
                const [chest, body] = await Promise.all([
                    unpackAtlas(false, 'bp3d', cache),
                    unpackAtlas(true, 'bp3d', cache),
                ]);
                const finishing = unpackAtlas(true, 'male', cache);
                cache.clear();
                const retired = await finishing;
                return {
                    cancelled,
                    addresses: [first.key, next.key],
                    shared: first.geometry.every((mesh, i) => mesh === next.geometry[i]),
                    chest: chest.length > 0 && chest.every((mesh, i) => mesh === body[i]),
                    layers: [first.geometry.length, retired.length, body.length],
                    remaining: cache.size,
                };
            }"""
        )
        assert results == {
            "cancelled": None,
            "addresses": ["kidneys", "uterus"],
            "shared": True,
            "chest": True,
            "layers": [16, 15, 39],
            "remaining": 0,
        }
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_calibration_interoperability(public_page: Page, public_site_url: str) -> None:
    """Check all imported coordinates through the public inspector and actual download."""
    path = Path(__file__).resolve().parents[2] / "tests/fixtures/sensory/calibration-v1.json"
    profiles = json.loads(path.read_bytes())
    assert sorted(profiles) == ["bp3d", "female", "male"]
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, reduced_motion="reduce"
    )
    try:
        page.locator(".volume-toggle").click()
        reference = page.get_by_label("Reference anatomy")
        sites = page.get_by_label("Inspect sensory site")
        inspect = page.get_by_role("button", name="Inspect depth")
        info = page.locator(".atlas-calibration")
        profile = page.get_by_label("Calibration file")
        canvas = page.locator(".volume-scene canvas").last
        for model, data in profiles.items():
            validate_report("sensory-calibration", data)
            assert data["identity"] == model + "-v1"
            assert set(data["sites"]) == {site.id for site in INTERFACE_SPECS}
            reference.select_option(model)
            page.wait_for_function(
                "id => document.querySelector('[aria-label=\"Reference anatomy\"]').value === id",
                arg=model,
            )
            if inspect.get_attribute("aria-pressed") != "true":
                inspect.click()
            profile.set_input_files(
                {
                    "name": "calibration.json",
                    "mimeType": "application/json",
                    "buffer": json.dumps(data).encode(),
                }
            )
            info.get_by_text("Restored sites · 20").wait_for()
            for site in data["sites"]:
                sites.select_option(site)
                label = sites.locator("option:checked").inner_text()
                canvas.scroll_into_view_if_needed()
                info.get_by_text(re.compile(rf"^{re.escape(label)} · [0-9.]+ mm offset")).wait_for(
                    timeout=120_000
                )
                assert info.get_by_role("button", name="Reset site").is_enabled()
            wrong = profiles["female" if model == "male" else "male"]
            profile.set_input_files(
                {
                    "name": "different.json",
                    "mimeType": "application/json",
                    "buffer": json.dumps(wrong).encode(),
                }
            )
            info.get_by_text("No changes", exact=False).wait_for()
            with page.expect_download() as event:
                info.get_by_role("button", name="Save calibration").click()
            exported = event.value.path()
            assert exported and json.loads(exported.read_bytes()) == data
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_sensory_expanded_anatomy(public_page: Page, public_site_url: str) -> None:
    """Keep a single live scene across phone rotation, probing and context loss."""
    page, console_errors, page_errors, off_origin = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.get_by_label("Reference anatomy").select_option("female")
        page.get_by_role("button", name="Compare male").wait_for()
        expand = page.get_by_role("button", name="Expand 3D")
        dialog = page.get_by_role("dialog", name="Expanded anatomy")
        canvas = page.locator(".volume-scene canvas").last
        original = canvas.element_handle()
        assert original is not None
        expand.click()
        dialog.wait_for()
        assert canvas.evaluate("c => c === document.activeElement")
        assert dialog.get_by_text("Female · Human Reference Atlas").is_visible()
        for width, height in [(390, 844), (844, 390), (568, 320), (544, 320), (320, 568)]:
            page.set_viewport_size({"width": width, "height": height})
            assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
            rect = canvas.bounding_box()
            assert rect and rect["height"] > height * 0.5
            assert 0 <= rect["y"] < rect["y"] + rect["height"] <= height
            for side in ("Front", "Right", "Back", "Left"):
                button = dialog.get_by_role("button", name=f"{side} camera view")
                bounds = button.bounding_box()
                assert bounds and bounds["height"] >= 44 and bounds["y"] < rect["y"]
            zoom = dialog.get_by_label("Atlas zoom").bounding_box()
            assert zoom and rect["y"] + rect["height"] <= zoom["y"] <= height - zoom["height"]
        dialog.get_by_label("Inspect sensory site").select_option("chest-ecg")
        dialog.get_by_role("button", name="Right camera view").click()
        dialog.get_by_text("Yaw 90° · Tilt 0°").wait_for()
        dialog.get_by_label("Atlas zoom").press("End")
        dialog.get_by_role("button", name="Front camera view").click()
        dialog.get_by_text("Yaw 0° · Tilt 0°").wait_for()
        assert dialog.get_by_label("Atlas zoom").input_value() == "200"
        dialog.get_by_label("Cut depth from the front").press("ArrowLeft")
        canvas.press("ArrowRight")
        canvas.press("Escape")
        dialog.wait_for(state="hidden")
        assert expand.evaluate("b => document.activeElement === b")
        assert canvas.evaluate("(c, old) => c === old", original)
        assert page.get_by_label("Inspect sensory site").input_value() == "chest-ecg"
        assert page.get_by_label("Cut depth from the front").input_value() == "23"
        page.get_by_text("Yaw 10° · Tilt 0°").wait_for()
        assert page.get_by_label("Atlas zoom").input_value() == "200"
        assert page.locator(".thorax-layers").get_by_label("Atlas zoom").count() == 1
        page.get_by_role("button", name="Inspect depth").click()
        expand.click()
        dialog.locator(".atlas-depth").wait_for()
        canvas.press("Escape")
        assert dialog.is_visible() and not dialog.locator(".atlas-depth").is_visible()
        dialog.get_by_role("button", name="Close view").click()
        assert page.locator(".volume-scene").count() == 1
        expand.click()
        dialog.locator("canvas").first.evaluate(
            "c => c.getContext('webgl2').getExtension('WEBGL_lose_context').loseContext()"
        )
        page.locator(".volume-error").wait_for()
        assert page.locator("#body-svg").is_visible()
        assert not page.locator("dialog[open]").count()
        assert page.locator(".volume-toggle").evaluate("b => document.activeElement === b")
        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [320, 390, 500, 501, 640, 641, 1360])
def test_sensory_section_and_filter_reflow(
    public_page: Page, public_site_url: str, width: int
) -> None:
    """Expose every section and filter without horizontal scrolling inside the toolbar."""
    page, console, errors, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, width=width, reduced_motion="reduce"
    )
    try:
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        assert page.locator(".honesty-strip").evaluate("el => el.scrollWidth <= el.clientWidth")
        links = page.locator(".sensory-jump a")
        controls = page.locator(".sensory-toolbar button")
        assert links.count() == 7
        assert controls.count() == 11
        for items in (links, controls):
            assert items.evaluate_all(
                """els => els.every(el => {
                    const box = el.getBoundingClientRect();
                    return box.left >= 0 && box.right <= innerWidth &&
                        box.height >= (innerWidth <= 640 ? 44 : 34) &&
                        el.scrollWidth <= el.clientWidth;
                })"""
            )
        if width <= 640:
            assert (
                links.evaluate_all(
                    "els => new Set(els.map(link => link.getBoundingClientRect().top)).size"
                )
                <= 2
            )
            assert (
                controls.evaluate_all(
                    "els => new Set(els.map(btn => btn.getBoundingClientRect().top)).size"
                )
                == 3
            )
        _click_and_wait_for_scroll_end(page, page.locator('.sensory-jump a[href="#loop-list"]'))
        bottom, top = _jump_bar_bottom_and_loop_list_top(page)
        assert 0 <= top - bottom <= 16, (width, bottom, top)
        _assert_clean_audit(page, console, errors, external)
    finally:
        page.context.close()


@pytest.mark.parametrize(
    "width,height", [(320, 568), (390, 844), (568, 320), (844, 390), (1360, 900)]
)
def test_inline_volume_fits_on_open(
    public_page: Page, public_site_url: str, width: int, height: int
) -> None:
    """Reveal the live canvas on entry without a manual scroll or an expanded dialog."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=width,
        height=height,
        reduced_motion="reduce",
    )
    try:
        page.locator('.sensory-jump a[href="#body-atlas"]').click()
        toggle = page.locator(".volume-toggle")
        keyboard = width == 390
        if keyboard:
            toggle.press("Enter")
        else:
            toggle.click()
        scene = page.locator(".sensory-volume > .volume-scene")
        canvas = scene.locator("canvas").last
        canvas.wait_for()
        page.get_by_text("Yaw 0° · Tilt 0°", exact=True).wait_for()
        rect = scene.bounding_box()
        jump = page.locator(".sensory-jump").bounding_box()
        assert rect and jump
        top = max(64, jump["y"] + jump["height"])
        assert rect["y"] >= top
        assert rect["y"] + rect["height"] <= height
        assert rect["height"] >= min(430, height * 0.52)
        if height >= 720:
            expand = page.get_by_role("button", name="Expand 3D").bounding_box()
            assert expand and expand["y"] >= top
        if keyboard:
            assert canvas.evaluate("el => el === document.activeElement")
            page.keyboard.press("ArrowRight")
            page.get_by_text("Yaw 10° · Tilt 0°", exact=True).wait_for()
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_inline_volume_respects_navigation_during_import(
    public_page: Page, public_site_url: str
) -> None:
    """Keep the chosen section in view when the real volume module arrives late."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:

        def read_inventory(route: Route) -> None:
            """Jump to the inventory before allowing the volume module to load."""
            page.locator('.sensory-jump a[href="#table-heading"]').click()
            route.continue_()

        page.route("**/sensory-volume.js", read_inventory, times=1)
        page.locator(".volume-toggle").click()
        page.locator(".volume-scene canvas").last.wait_for()
        assert page.url.endswith("#table-heading")
        heading = page.locator("#table-heading").bounding_box()
        assert heading and 0 <= heading["y"] < 844
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_nerve_detail_preserves_thin_edges(public_page: Page, public_site_url: str) -> None:
    """The real skin guide must leave opaque nerves and their fine edges intact."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.get_by_role("button", name="Body atlas", exact=True).click()
        structures = page.get_by_label("Body structures")
        structures.wait_for()
        canvas = page.locator(".volume-scene canvas").first
        canvas.scroll_into_view_if_needed()
        observe = """canvas => {
            window.nerveFrame = null;
            const gl = canvas.getContext('webgl2');
            const observer = new MutationObserver(() => {
                const { width, height } = canvas;
                if (height <= 1.5 * canvas.clientHeight) return;
                const pixels = new Uint8Array(width * height * 4);
                gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
                let solid = 0, edges = 0, contour = 0, changed = 0;
                const bare = window.bareNerves;
                for (let i = 3; i < pixels.length; i += 4) {
                    if (pixels[i] === 255) solid++;
                    else if (pixels[i]) edges++;
                    if (pixels[i] && pixels[i] < 255 && pixels[i-1] > pixels[i-3]) contour++;
                    if (bare?.[i] === 255 && (
                        pixels[i] !== 255 || pixels[i-1] !== bare[i-1] ||
                        pixels[i-2] !== bare[i-2] || pixels[i-3] !== bare[i-3]
                    )) changed++;
                }
                if (!bare) window.bareNerves = pixels;
                window.nerveFrame = {solid, edges, contour, changed, error: gl.getError()};
                observer.disconnect();
            });
            observer.observe(canvas, {attributes: true, attributeFilter: ['width']});
        }"""
        structures.select_option("limbs")
        guide = page.get_by_role("button", name="Body outline")
        assert guide.get_attribute("aria-pressed") == "true"
        assert page.locator(".thorax-layers input:checked").count() == 20
        assert page.locator(".thorax-layers label svg circle[fill]").count() == 39
        assert "BodyParts3D" in page.locator(".nerve-guide").inner_text()
        assert "Z-Anatomy" in page.locator(".nerve-guide").inner_text()
        canvas.scroll_into_view_if_needed()
        page.wait_for_function(
            """() => {
              const c = document.querySelector('.volume-scene canvas');
              return c.height > 1.5 * c.clientHeight;
            }"""
        )
        canvas.evaluate(observe)
        guide.click()
        page.wait_for_function("() => window.nerveFrame")
        frame = page.evaluate("window.nerveFrame")
        assert frame["solid"] > 0 and frame["edges"] > 0 and frame["error"] == 0, frame
        canvas.evaluate(observe)
        guide.click()
        page.wait_for_function("() => window.nerveFrame")
        guided = page.evaluate("window.nerveFrame")
        assert guided["changed"] == guided["error"] == 0, guided
        assert guided["contour"] > frame["contour"] + frame["solid"], guided
        probe = page.get_by_role("button", name="Inspect depth")
        probe.click()
        assert guide.is_disabled() and guide.get_attribute("aria-pressed") == "false"
        probe.click()
        assert guide.is_enabled() and guide.get_attribute("aria-pressed") == "true"
        structures.select_option("all")
        assert page.locator(".nerve-guide").is_hidden()
        assert page.locator(".thorax-layers input:checked").count() == 27
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_expanded_feedback_gate(public_page: Page, public_site_url: str) -> None:
    """Keep expanded phase labels, keyboard selection and the decision gate in sync."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=320,
        height=568,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        expand = page.get_by_role("button", name="Expand 3D")
        dialog = page.get_by_role("dialog", name="Expanded anatomy")
        flow = dialog.get_by_role("region", name="Illustrative feedback path")
        selector = page.locator("#atlas-pathway")
        for value in selector.locator("option").evaluate_all(
            "items=>items.map(i=>i.value).filter(Boolean)"
        ):
            selector.select_option(value)
            expected = page.locator(".trace-phase").all_text_contents()
            expand.click()
            flow.wait_for()
            assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth")
            assert flow.locator("span").all_text_contents() == expected
            for index in (0, 1, 2):
                button = flow.get_by_role("button").nth(index)
                button.press("Enter")
                assert button.get_attribute("aria-pressed") == "true"
                assert button.evaluate("b=>b===document.activeElement")
            page.keyboard.press("Escape")
            assert page.locator(".trace-phase").last.get_attribute("aria-pressed") == "true"
        page.locator("#mode-app-btn").click()
        page.locator('.scenario-btn[data-scenario="refusal"]').click()
        selector.select_option("rsa-01hz")
        expand.click()
        assert flow.get_by_text("Output blocked").is_visible()
        assert flow.locator("button:disabled").count() == 3
        assert flow.get_by_role("button").nth(1).get_attribute("aria-pressed") == "true"
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_reference_decodes_from_links_and_buttons(public_page: Page, public_site_url: str) -> None:
    """Count real decodes while following structure links and comparing the two references."""
    from playwright.sync_api import expect

    with _browser_from_page(public_page).new_context(reduced_motion="reduce") as context:
        page = context.new_page()
        page.set_default_timeout(120_000)
        page.goto(public_site_url + "/sensory/")
        toggle = page.locator(".volume-toggle")
        toggle.wait_for()
        ref = page.get_by_label("Reference anatomy")
        region = page.get_by_label("Atlas region")
        session = context.new_cdp_session(page)
        session.send("Profiler.enable")
        session.send("Profiler.startPreciseCoverage", {"callCount": True})

        def decodes() -> int:
            """Count atlas unpack calls since the last browser coverage sample."""
            # A cached module can still be inflated twice. Network counts miss that work.
            scripts = session.send("Profiler.takePreciseCoverage")["result"]
            return sum(
                int(function["ranges"][0]["count"])
                for script in scripts
                if script["url"].split("?")[0].endswith("/sensory-thorax.js")
                for function in script["functions"]
                if function["functionName"] == "unpack"
            )

        try:
            page.evaluate("location.hash='structure/female/uterus'")
            expect(ref).to_have_value("female", timeout=120_000)
            expect(region).to_have_value("structure", timeout=120_000)
            page.get_by_role("button", name="Compare male").click()
            expect(ref).to_have_value("male", timeout=120_000)
            page.evaluate("location.hash='structure/male/kidneys'")
            page.get_by_role("link", name="Kidneys · Human Holonomic Atlas").wait_for()
            page.get_by_role("button", name="Compare female").click()
            expect(ref).to_have_value("female", timeout=120_000)
            assert decodes() == 2

            toggle.click()
            expect(ref).to_have_count(0, timeout=120_000)
            page.evaluate("location.hash='structure/female/uterus'")
            expect(ref).to_have_value("female", timeout=120_000)
            expect(region).to_have_value("structure", timeout=120_000)
            assert decodes() == 1
        finally:
            session.send("Profiler.stopPreciseCoverage")
            session.send("Profiler.disable")
            session.detach()


def test_volume_structure_address(public_page: Page, public_site_url: str) -> None:
    """A stock structure address selects a layer without replacing a sensor or a route."""
    from playwright.sync_api import expect

    with _browser_from_page(public_page).new_context(reduced_motion="reduce") as context:
        page = context.new_page()
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(public_site_url + "/sensory/#structure/female/uterus")
        ref = page.get_by_label("Reference anatomy")
        expect(ref).to_have_value("female", timeout=120_000)
        expect(page.get_by_label("Atlas region")).to_have_value("structure")
        checked = page.locator(".thorax-layers input[type=checkbox]:checked")
        expect(checked).to_have_count(1)
        expect(checked.locator("..")).to_have_text("Uterus and cervix")
        expect(page.locator(".volume-scene")).to_be_in_viewport()
        page.evaluate("location.hash='structure/male/uterus'")
        expect(
            page.get_by_text(
                "The male reference has no structure “Uterus and cervix”. "
                "Shown: Uterus and cervix, female reference."
            )
        ).to_be_visible(timeout=120_000)
        expect(ref).to_have_value("female")
        expect(checked.locator("..")).to_have_text("Uterus and cervix")
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        sites = page.get_by_label("Inspect sensory site")
        sites.select_option("chest-ecg")
        page.evaluate("location.hash='structure/male/kidneys'")
        expect(ref).to_have_value("male", timeout=120_000)
        expect(checked.locator("..")).to_have_text("Kidneys")
        expect(page.locator("#atlas-pathway")).to_have_value("rsa-01hz")
        expect(sites).to_have_value("chest-ecg")
        expect(page.get_by_role("link", name="Kidneys · Human Holonomic Atlas")).to_have_attribute(
            "href", "/human-holonomic-atlas/body.html#structure/male/kidneys"
        )
        overlay = page.locator(".volume-scene canvas[tabindex]")
        overlay.scroll_into_view_if_needed()
        has_ink = """([canvas, expected]) => {
            const {width, height} = canvas;
            const pixels = canvas.getContext('2d').getImageData(0, 0, width, height).data;
            return pixels.some((value, index) => index % 4 === 3 && value > 0) === expected;
        }"""
        page.wait_for_function(has_ink, arg=[overlay.element_handle(), False], timeout=120_000)
        page.get_by_label("Atlas region").select_option("full")
        page.wait_for_function(has_ink, arg=[overlay.element_handle(), True], timeout=120_000)
        expect(sites).to_have_value("chest-ecg")
        region = page.get_by_label("Atlas region")
        region.press("End")
        expect(region).to_have_value("structure")
        expect(region).to_be_focused()
        expect(checked).to_have_count(1)
        expect(checked.locator("..")).to_have_text("Kidneys")
        page.locator(".thorax-layers summary").click()
        page.get_by_label("Atlas zoom").press("End")
        page.get_by_label("Brain regions").check()
        expect(region).to_have_value("layers")
        expect(checked).to_have_count(2)
        overlay.scroll_into_view_if_needed()
        page.wait_for_function(has_ink, arg=[overlay.element_handle(), False], timeout=120_000)
        expect(page.get_by_label("Atlas zoom")).to_have_value("100")
        region.select_option("structure")
        expect(checked).to_have_count(1)
        expect(checked.locator("..")).to_have_text("Kidneys")
        expect(sites).to_have_value("chest-ecg")


def test_volume_structure_navigation_cancels_load(public_page: Page, public_site_url: str) -> None:
    """Back cancels a pending model before it can replace the current layer."""
    from playwright.sync_api import expect

    with _browser_from_page(public_page).new_context(reduced_motion="reduce") as context:
        page = context.new_page()

        pending: list[Route] = []
        page.route("**/sensory-male-data.js", lambda route: pending.append(route))
        page.goto(public_site_url + "/sensory/#structure/female/brain")
        ref = page.get_by_label("Reference anatomy")
        expect(ref).to_have_value("female", timeout=120_000)
        expect(page.get_by_label("Atlas region")).to_have_value("structure")
        with page.expect_request("**/sensory-male-data.js"):
            page.evaluate("location.hash='structure/male/prostate'")
        page.go_back()
        with page.expect_response("**/sensory-male-data.js"):
            pending.pop().continue_()
        expect(page.locator(".thorax-layers input:checked").locator("..")).to_have_text(
            "Brain regions"
        )
        page.go_forward()
        expect(ref).to_have_value("male", timeout=120_000)
        expect(page.locator(".thorax-layers input:checked").locator("..")).to_have_text("Prostate")


def test_wide_feedback_bends_follow_port_order(public_page: Page, public_site_url: str) -> None:
    """The scalp and ear paths stay in separate lanes on their way to the controller."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=1440,
        height=960,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        scene = page.locator(".volume-scene")
        scene.evaluate(
            """scene => {
                scene.style.cssText += ';width:760px;max-width:none;height:490px';
                const canvas = scene.querySelector('canvas[tabindex]');
                const ctx = canvas.getContext('2d');
                const draw = ctx.bezierCurveTo.bind(ctx);
                ctx.bezierCurveTo = (...args) => {
                    draw(...args);
                    if (canvas.clientWidth === 760) {
                        const bends = JSON.parse(scene.dataset.bends || '[]');
                        bends.push([args[0], args[5]]);
                        scene.dataset.bends = JSON.stringify(bends.slice(-2));
                    }
                };
            }"""
        )
        scene.scroll_into_view_if_needed()
        page.locator("#atlas-pathway").select_option("sws-plas")
        page.wait_for_function(
            """() => {
                const scene = document.querySelector('.volume-scene');
                const [upper, lower] = JSON.parse(scene.dataset.bends || '[]');
                return lower && lower[1] > upper[1] && lower[0] - upper[0] >= 10;
            }"""
        )
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_cut_feedback_input_keeps_left_port(public_page: Page, public_site_url: str) -> None:
    """The left chest input stays clear of both orange outputs as selection changes."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=320,
        height=840,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        page.get_by_label("Cut depth from the front").press("Home")
        canvas = page.locator(".volume-scene canvas").last
        canvas.scroll_into_view_if_needed()
        for column, site in enumerate(("chest-ecg", "ears-audio", "body-tactile")):
            page.get_by_label("Inspect sensory site").select_option(site)
            page.wait_for_function(
                """column => {
                    const c = document.querySelector('.volume-scene canvas[tabindex]');
                    const scale = c.width / c.clientWidth;
                    const ctx = c.getContext('2d');
                    const x = c.width * (column + 0.5) / 3;
                    const ring = ctx.getImageData(x - 7 * scale, 32 * scale,
                        14 * scale, 14 * scale).data;
                    if (!ring.some((r, i) => i % 4 === 0 && r > 220 && ring[i + 1] > 220 &&
                        ring[i + 2] > 220 && ring[i + 3] > 160)) return false;
                    const top = Math.round(c.clientHeight * 0.69) - 46;
                    // Read a full dash period just above the left controller port.
                    const pixels = ctx.getImageData(
                        30 * scale, top * scale, 10 * scale, 20 * scale).data;
                    return pixels.some((r, i) => i % 4 === 0 && pixels[i + 2] > 175 &&
                        pixels[i + 2] > r + 65 && pixels[i + 3] > 100);
                }""",
                arg=column,
                timeout=120_000,
            )
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_feedback_travel_distance(public_page: Page, public_site_url: str) -> None:
    """Compare both signal directions to SVG arc length through a change of view."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url, width=390, height=900
    )
    try:
        page.locator(".volume-toggle").click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        canvas = page.locator(".volume-scene canvas").last
        for width, key in ((390, "Home"), (1360, "End")):
            page.set_viewport_size({"width": width, "height": 900})
            page.get_by_label("Cut depth from the front").press(key)
            if width == 1360:
                canvas.press("Shift+ArrowRight")
            canvas.scroll_into_view_if_needed()
            samples = canvas.evaluate(
                """async canvas => {
                    const ctx = canvas.getContext("2d");
                    const {moveTo, bezierCurveTo, arc} = ctx;
                    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
                    const errors = {input: [], output: []};
                    let start, curve;
                    ctx.moveTo = function (...p) {
                        start = p;
                        return moveTo.apply(this, p);
                    };
                    ctx.bezierCurveTo = function (...p) {
                        curve = "M" + start.join(" ") + " C" + p.join(" ");
                        return bezierCurveTo.apply(this, p);
                    };
                    ctx.arc = function (...args) {
                        const [x, y, radius] = args;
                        if (radius === 4 && curve) {
                            path.setAttribute("d", curve);
                            const t = document.timeline.currentTime % 1000 / 1000;
                            const input = this.strokeStyle === "#63ebff";
                            const point = path.getPointAtLength(path.getTotalLength() *
                                (input ? t : 1 - t));
                            const offset = Math.hypot(x - point.x, y - point.y);
                            errors[input ? "input" : "output"].push(offset);
                        }
                        return arc.apply(this, args);
                    };
                    try {
                        const until = performance.now() + 15000;
                        while ((errors.input.length < 4 || errors.output.length < 4) &&
                                performance.now() < until) await new Promise(requestAnimationFrame);
                        return errors;
                    } finally {
                        Object.assign(ctx, {moveTo, bezierCurveTo, arc});
                    }
                }"""
            )
            for direction, offsets in samples.items():
                assert len(offsets) >= 4, (width, direction, samples)
                assert max(offsets) < 0.5, (width, direction, max(offsets))
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_volume_cut_animation(public_page: Page, public_site_url: str) -> None:
    """A settled cut can hide every moving source without stopping future input."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page), public_site_url
    )
    try:
        page.locator(".volume-toggle").click()
        canvas = page.locator(".volume-scene canvas").last
        canvas.scroll_into_view_if_needed()
        page.get_by_text("Illustrative pulse", exact=False).first.wait_for()
        counts = canvas.evaluate(
            """async canvas => {
                const ctx = canvas.getContext('2d');
                const clear = ctx.clearRect;
                const cut = document.querySelector('[aria-label="Cut depth from the front"]');
                const layer = document.querySelector('[aria-label="Volume layers"]');
                let paints = 0;
                ctx.clearRect = function (...args) {
                    paints++;
                    return clear.apply(this, args);
                };
                async function sample(mode, depth) {
                    layer.value = mode;
                    layer.dispatchEvent(new Event('change'));
                    cut.value = depth;
                    cut.dispatchEvent(new Event('input'));
                    // Drain the refinement timer and its paint before counting.
                    const frame = () => new Promise(requestAnimationFrame);
                    await new Promise(resolve => setTimeout(resolve, 250));
                    await frame();
                    await frame();
                    paints = 0;
                    const measuring = performance.now();
                    do { await frame(); } while (performance.now() - measuring < 180);
                    return paints;
                }
                try {
                    return [await sample('combined', -18), await sample('neural', -7),
                        await sample('neural', -6), await sample('circulation', -2),
                        await sample('circulation', -1), await sample('combined', 24)];
                } finally {
                    delete ctx.clearRect;
                }
            }"""
        )
        assert [bool(n) for n in counts] == [False, False, True, False, True, True], counts
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_volume_cut_sensor_captions(public_page: Page, public_site_url: str) -> None:
    """A long endpoint name wraps on mobile and returns to one line on resize."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=320,
        height=840,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        page.get_by_label("Cut depth from the front").press("Home")
        canvas = page.locator(".volume-scene canvas").last
        for width in (320, 1440, 320):
            page.set_viewport_size({"width": width, "height": 840})
            canvas.scroll_into_view_if_needed()
            page.wait_for_function(
                """narrow => {
                    const c = document.querySelector('.volume-scene canvas[tabindex]');
                    if (!c.width || (c.clientWidth < 320) !== narrow) return false;
                    const scale = c.width / c.clientWidth;
                    // Sample the orange tactile caption above its endpoint marker.
                    const x = Math.floor(c.width * 2 / 3);
                    const ink = (top, bottom) => {
                        const pixels = c.getContext('2d').getImageData(
                            x, Math.round(top * scale), c.width - x,
                            Math.round((bottom - top) * scale)).data;
                        return pixels.some((v, i) => i % 4 === 0 && v > 180);
                    };
                    return narrow ? ink(5, 12) && ink(23, 30)
                        : ink(14, 21) && !ink(5, 11) && !ink(25, 30);
                }""",
                arg=width == 320,
            )
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_volume_feedback_name_selection(
    public_page: Page,
    public_site_url: str,
    width: int,
) -> None:
    """Pick the three printed names in the live scene and keep the camera and cut."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=width,
        height=900,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        if width == 1280:
            page.get_by_role("button", name="Expand 3D").click()
        canvas = page.locator(".volume-scene canvas[tabindex]")
        page.get_by_role("button", name="Back camera view").click()
        canvas.scroll_into_view_if_needed()
        angle = page.get_by_text("Yaw 180° · Tilt 0°", exact=True)
        angle.wait_for()
        sensor = page.get_by_label("Inspect sensory site")
        cut = page.get_by_label("Cut depth from the front")
        assert sensor.input_value() == "chest-ecg"
        # Use the actual name strokes. Do not reuse the layout or the hit test.
        for row, expected in enumerate(("ears-audio", "chest-ecg", "body-tactile")):
            labels = page.wait_for_function(
                """() => {
                    const c = document.querySelector('.volume-scene canvas[tabindex]');
                    const scale = c.width / c.clientWidth;
                    const left = Math.floor(c.width * (c.clientWidth < 640 ? .70 : .60));
                    const slab = c.getContext('2d').getImageData(left, 0, c.width - left, c.height);
                    const labels = [];
                    const p = slab.data;
                    let last = -Infinity;
                    for (let y = 0; y < slab.height; y++) {
                        let ink = 0;
                        for (let x = 0; x < slab.width; x++) {
                            const i = 4 * (y * slab.width + x);
                            if (p[i] < 215 || p[i+1] < 230) continue;
                            if (p[i+2] < 235 || p[i+3] < 150) continue;
                            if (++ink < 4) continue;
                            if (y - last > 18 * scale)
                                labels.push({x: (left + x) / scale, y: y / scale});
                            last = y;
                            break;
                        }
                    }
                    return labels.length === 3 && labels;
                }"""
            )
            try:
                canvas.click(position=labels.json_value()[row])
            finally:
                labels.dispose()
            assert sensor.input_value() == expected
            assert angle.is_visible()
            assert cut.input_value() == "24"
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_volume_cut_endpoint_selection(public_page: Page, public_site_url: str) -> None:
    """Caption taps and marker taps move the same ring without changing the cut."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=320,
        height=840,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        cut = page.get_by_label("Cut depth from the front")
        cut.press("Home")
        selected = page.get_by_label("Inspect sensory site")
        canvas = page.locator(".volume-scene canvas").last
        canvas.scroll_into_view_if_needed()
        canvas.press("ArrowRight")
        cell = canvas.evaluate("c => c.clientWidth / 3")
        for column, y, expected in (
            (2, 11, "body-tactile"),
            (1, 18, "ears-audio"),
            (0, 39, "chest-ecg"),
        ):
            canvas.click(position={"x": (column + 0.5) * cell, "y": y})
            assert selected.input_value() == expected
            assert cut.input_value() == "-18"
            page.wait_for_function(
                """column => {
                    const c = document.querySelector('.volume-scene canvas[tabindex]');
                    const scale = c.width / c.clientWidth;
                    const ctx = c.getContext('2d');
                    return [0, 1, 2].every(i => {
                        const x = c.width * (i + 0.5) / 3;
                        const data = ctx.getImageData(x - 7 * scale, 32 * scale,
                            14 * scale, 14 * scale).data;
                        const ring = data.some((r, j) => j % 4 === 0 && r > 220 &&
                            data[j + 1] > 220 && data[j + 2] > 220 && data[j + 3] > 160);
                        return ring === (i === column);
                    });
                }""",
                arg=column,
            )
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_volume_release_coordinates(public_page: Page, public_site_url: str) -> None:
    """Apply the distance reported only at release, once per captured rotation."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        overlay = page.locator(".volume-scene canvas[tabindex]")
        overlay.scroll_into_view_if_needed()
        page.get_by_text("Yaw 0° · Tilt 0°", exact=True).wait_for()
        box = overlay.bounding_box()
        assert box
        x, y = round(box["x"] + box["width"] / 2), round(box["y"] + box["height"] / 2)
        session = page.context.new_cdp_session(page)
        for move, pose in [(False, "Yaw 21° · Tilt 10°"), (True, "Yaw 41° · Tilt 21°")]:
            page.mouse.move(x, y)
            page.mouse.down()
            if move:
                page.mouse.move(x + 20, y + 10)
            session.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseReleased", "button": "left", "x": x + 30, "y": y + 20},
            )
            page.get_by_text(pose, exact=True).wait_for(timeout=120_000)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_volume_primary_drag(public_page: Page, public_site_url: str) -> None:
    """A second contact must not interrupt rotation by the original pointer."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=844,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        overlay = page.locator(".volume-scene canvas[tabindex]")
        overlay.scroll_into_view_if_needed()
        page.get_by_text("Yaw 0° · Tilt 0°", exact=True).wait_for()
        box = overlay.bounding_box()
        assert box
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 20, y)
        page.get_by_text("Yaw 14° · Tilt 0°", exact=True).wait_for()
        session = page.context.new_cdp_session(page)
        session.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
        session.send(
            "Input.dispatchTouchEvent",
            {"type": "touchStart", "touchPoints": [{"x": x - 40, "y": y}]},
        )
        session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.mouse.move(x + 60, y)
        page.mouse.up()
        page.get_by_text("Yaw 41° · Tilt 0°", exact=True).wait_for(timeout=120_000)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_delayed_volume_frame(public_page: Page, public_site_url: str) -> None:
    """An idle deadline cannot skip the first moving frame after layout resumes."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=1360,
        height=900,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        scene = page.locator(".volume-scene")
        scene.scroll_into_view_if_needed()
        body, overlay = scene.locator("canvas").all()
        page.wait_for_function("() => document.querySelector('.volume-scene canvas').height > 400")
        full = body.evaluate("c => c.height")
        # Collapse only the drawing surface. The section slider remains live.
        scene.evaluate("s => s.style.display = 'none'")
        page.wait_for_function("c => c.width === 0", arg=overlay.element_handle())
        cut = page.get_by_label("Cut depth from the front")
        cut.press("ArrowLeft")
        assert cut.input_value() == "23"
        sample = """async scene => {
            const body = scene.querySelector('canvas');
            const heights = [];
            const observer = new MutationObserver(() => heights.push(body.height));
            observer.observe(body, {attributes: true, attributeFilter: ['height']});
            try {
                // Cross the 180 ms threshold while the viewer has no drawable frame.
                await new Promise(resolve => setTimeout(resolve, 240));
                scene.style.removeProperty('display');
                scene.scrollIntoView();
                const gl = body.getContext('webgl2');
                const end = performance.now() + 5000;
                while (heights.length < 2 && performance.now() < end) {
                    await new Promise(requestAnimationFrame);
                }
                const program = gl.getParameter(gl.CURRENT_PROGRAM);
                const location = gl.getUniformLocation(program, 'sectionZ');
                return [heights, gl.getUniform(program, location)];
            } finally {
                observer.disconnect();
            }
        }"""
        heights, section = scene.evaluate(sample)
        assert section == 23
        assert len(heights) == 2, heights
        assert 0 < heights[0] < heights[1] == full
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_volume_motion_keeps_camera_frame(public_page: Page, public_site_url: str) -> None:
    """Spend samples on the moving body while leaving the annotation plane fixed."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=1360,
        height=900,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.get_by_role("button", name="Expand 3D").click()
        scene = page.locator(".volume-scene")
        overlay = scene.locator("canvas").last
        page.wait_for_function(
            """() => {
                const c = document.querySelector('.volume-stage .volume-scene canvas');
                return c && c.height > 400 && c.getBoundingClientRect().width < c.clientWidth;
            }"""
        )
        scene.evaluate(
            """scene => {
                const [body, overlay] = scene.querySelectorAll('canvas');
                const sizes = [];
                const observer = new MutationObserver(() => {
                    const a = body.getBoundingClientRect(), b = overlay.getBoundingClientRect();
                    sizes.push([body.width, body.height, a.width, b.width, b.height,
                        Math.abs(a.left + a.right - b.left - b.right)]);
                    if (sizes.length >= 2) observer.disconnect();
                });
                observer.observe(body, {attributes: true, attributeFilter: ['height']});
                window.motionSizes = sizes;
            }"""
        )
        overlay.press("ArrowRight")
        page.wait_for_function("() => window.motionSizes.length >= 2")
        moving, still = page.evaluate("window.motionSizes")
        assert moving[1] > (26000 * moving[4] / moving[3]) ** 0.5 * 1.2
        assert moving[0] * moving[1] <= 26000
        assert moving[1] < still[1]
        assert moving[2] == pytest.approx(still[2], abs=0.1)
        for frame in (moving, still):
            assert frame[5] < 0.1
            assert frame[2] < frame[3] / 2
        page.keyboard.press("Escape")
        page.get_by_label("Reference anatomy").select_option("female")
        page.locator(".thorax-credit").get_by_text("Human Reference Atlas", exact=False).wait_for()
        scene.evaluate("el => el.style.cssText += ';width:760px;max-width:none;height:490px'")
        scene.scroll_into_view_if_needed()
        page.wait_for_function(
            """() => {
                const body = document.querySelector('.volume-scene canvas');
                return body.height === Math.round(490 * 1.25);
            }"""
        )
        for region in ("full", "left", "full"):
            frame = scene.evaluate(
                """async (scene, region) => {
                    const [body, overlay] = scene.querySelectorAll('canvas');
                    const gl = body.getContext('webgl2');
                    const select = document.querySelector('[aria-label="Atlas region"]');
                    select.value = region;
                    select.dispatchEvent(new Event('change'));
                    await new Promise(requestAnimationFrame);
                    const [x, y, width, height] = gl.getParameter(gl.VIEWPORT);
                    const box = body.getBoundingClientRect();
                    const labels = overlay.getBoundingClientRect();
                    return [x, y, width, height, body.width, box.width,
                        box.left + box.right - labels.left - labels.right, labels.width];
                }""",
                region,
            )
            x, y, width, height, pixels, visible, offset, labels = frame
            assert (y, width, height, labels) == (0, 950, 613, 760)
            assert pixels == width + 2 * x
            assert abs(offset) < 0.1
            assert visible == pytest.approx(labels * pixels / width, abs=0.1)
            if region == "full":
                assert 0 < pixels < width / 2
            else:
                assert x == 0
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_mobile_route_names(public_page: Page, public_site_url: str) -> None:
    """Three full names remain on the right while rotating the narrow 3D map."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=390,
        height=900,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        scene = page.locator(".volume-scene")
        scene.scroll_into_view_if_needed()
        for view in ("Left", "Back", "Right", "Front"):
            page.get_by_role("button", name=f"{view} camera view").click()
            scene.scroll_into_view_if_needed()
            count = scene.locator("canvas[tabindex]").evaluate(
                """async c => {
                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                    // Group pale label pixels across wrapped lines, excluding coloured roles.
                    const scale = c.width / c.clientWidth;
                    const x = Math.floor(c.width * .74);
                    const w = c.width - x;
                    const pixels = c.getContext('2d').getImageData(x, 0, w, c.height).data;
                    let last = -100, groups = 0;
                    for (let y = 0; y < c.height; y++) {
                        let ink = 0;
                        for (let col = 0; col < w; col++) {
                            const i = 4 * (y * w + col);
                            if (pixels[i] > 215 && pixels[i+1] > 230 &&
                                pixels[i+2] > 235 && pixels[i+3] > 150) ink++;
                        }
                        if (ink < 4) continue;
                        if (y - last > 18 * scale) groups++;
                        last = y;
                    }
                    return groups;
                }"""
            )
            assert count == 3, (view, count)
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_feedback_columns_follow_rotation(public_page: Page, public_site_url: str) -> None:
    """Check the actual controller and endpoint text bands on the canvas."""
    page, errors, exceptions, external = _open_audited_page(
        _browser_from_page(public_page),
        public_site_url,
        width=1280,
        height=800,
        reduced_motion="reduce",
    )
    try:
        page.locator(".volume-toggle").click()
        page.locator("#atlas-pathway").select_option("rsa-01hz")
        page.get_by_role("button", name="Expand 3D").click()
        stage = page.get_by_role("dialog", name="Expanded anatomy")
        for view in ("Left", "Back", "Right", "Front"):
            stage.get_by_role("button", name=f"{view} camera view").click()
            page.wait_for_function(
                """() => {
                    const canvas = document.querySelector(
                        '.volume-stage .volume-scene canvas[tabindex]'
                    );
                    const {width, height} = canvas;
                    if (width < 640) return false;
                    const pixels = canvas.getContext('2d').getImageData(0, 0, width, height).data;
                    // The pale names are distinct from the cyan and orange role headings.
                    function rows(start, end) {
                        let last = -20, count = 0;
                        for (let y = 0; y < height; y++) {
                            for (let x = Math.floor(start * width); x < end * width; x++) {
                                const k = 4 * (y * width + x);
                                if (pixels[k] < 220 || pixels[k+1] < 235 ||
                                    pixels[k+2] < 240 || pixels[k+3] < 180) continue;
                                if (y - last > 8) count++;
                                last = y;
                                break;
                            }
                        }
                        return count;
                    }
                    return rows(.04, .39) === 1 && rows(.61, .99) === 3;
                }"""
            )
        _assert_clean_audit(page, errors, exceptions, external)
    finally:
        page.context.close()


def test_sensory_graphics_fit_the_original_map(public_page: Page, public_site_url: str) -> None:
    """Keep the original figure controls and sample the waveform at display resolution."""
    page = public_page
    page.goto(public_site_url + "/sensory/")
    assert page.get_by_role("heading", level=1, name="Sensory body map", exact=True).count() == 1
    assert page.locator(".mobile-site-strip ~ .figure-bar").count() == 1
    for name in ("surface", "lung", "heart", "muscle"):
        assert page.locator(f"#tone-{name}").count() == 1
        assert page.locator(f"#tone-{name} stop").count() >= 2
    assert page.locator("#eeg-1020-svg .eeg-meridians").count() == 1
    assert page.locator("#view-front image.surface-relief").count() == 1
    assert page.locator("#view-back #back-planes path").count() > 0
    assert page.locator("#view-back image.surface-relief").count() == 0
    for layer, tone in ((".cv-heart", "heart"), (".cv-lungs", "lung"), (".eeg-head", "surface")):
        assert f"#tone-{tone}" in page.locator(layer).first.evaluate(
            "el => getComputedStyle(el).fill"
        )
    for width in (1360, 390, 844):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.locator("#wave-canvas").evaluate(
            """async wave => {
              const density = Math.min(3, Math.max(1, devicePixelRatio));
              for (let frame = 0; frame < 30; frame++) {
                await new Promise(requestAnimationFrame);
                if (!wave.clientWidth || wave.width !== Math.round(wave.clientWidth*density))
                  continue;
                const pixels = wave.getContext('2d').getImageData(0,0,wave.width,wave.height);
                if (pixels.data.some((v,i) => i%4 === 3 && v > 200)) return true;
              }
              return false;
            }"""
        )


def test_sensory_display_density_changes(public_page: Page, public_site_url: str) -> None:
    """Move an open viewer between displays while keeping both CSS boxes fixed."""
    page = public_page
    page.set_viewport_size({"width": 1360, "height": 940})
    page.goto(public_site_url + "/sensory/")
    page.locator(".volume-toggle").click()
    overlay = ".volume-scene canvas[tabindex]"
    page.locator(overlay).wait_for()
    session = page.context.new_cdp_session(page)
    try:
        for density in (2, 1.5, 3, 1):
            session.send(
                "Emulation.setDeviceMetricsOverride",
                {"width": 1360, "height": 940, "mobile": False, "deviceScaleFactor": density},
            )
            # Chromium defers media query notifications after a metrics override.
            page.emulate_media(color_scheme="dark" if density in (2, 3) else "light")
            page.wait_for_function(
                """([selector, ratio]) => {
                  const fits = (c, cap) => c.clientWidth > 0 && c.clientHeight > 0 &&
                    c.width === Math.round(c.clientWidth * Math.min(cap, ratio)) &&
                    c.height === Math.round(c.clientHeight * Math.min(cap, ratio));
                  return devicePixelRatio === ratio && fits(document.querySelector(selector), 2)
                    && fits(document.querySelector('#wave-canvas'), 3);
                }""",
                arg=[overlay, density],
            )
    finally:
        session.send("Emulation.clearDeviceMetricsOverride")
        session.detach()


def test_sensory_callouts_fit_at_workspace_breakpoints(
    public_page: Page, public_site_url: str
) -> None:
    """Check label and status rows when the inspector takes a column away from the map."""
    page = public_page
    page.goto(public_site_url + "/sensory/", timeout=120_000)
    for width in (641, 980, 981, 1024, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        for view, count in (("front", 20), ("back", 11)):
            page.locator(f"#view-{view}-btn").click()
            captions = page.locator("#markers-layer .callout-label, #markers-layer .callout-status")
            rows = captions.evaluate_all(
                "els => els.map(el => el.getBoundingClientRect().height).filter(h => h > 0)"
            )
            assert len(rows) == count * 2
            # Fractional SVG transforms can return 11.99994 for a 12 px line.
            assert round(min(rows), 2) >= 12, (width, view, min(rows))
            report = page.evaluate(_GEOMETRY_AUDIT_JS, 1.0)
            assert not report["clipped"], (width, view, report["clipped"])
            assert not report["overlaps"], (width, view, report["overlaps"])


def test_sensory_tall_captions_keep_anatomical_routes(
    public_page: Page, public_site_url: str
) -> None:
    """Larger text can move the outer line ends while the paths across the body stay fixed."""
    page = public_page
    page.set_viewport_size({"width": 641, "height": 740})
    page.goto(public_site_url + "/sensory/", timeout=120_000)
    # A busy computer lays the page out in the former height first. The map is then wider, its
    # captions are smaller, and they move once more when the new height arrives.
    page.wait_for_function("() => innerWidth === 641 && innerHeight === 740", timeout=120_000)
    page.evaluate(
        "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    markers = page.locator("#markers-layer .site-marker")
    routes = """markers => markers.map(marker => {
        const line = marker.querySelector('.callout-line');
        const points = Array.from(line.points, p => [p.x, p.y]);
        const end = points.pop();
        const title = marker.querySelector('.callout-label');
        return {id: marker.dataset.siteId, points, end, name: title.textContent,
                titleY: Number(title.getAttribute('y'))};
    })"""
    before = markers.evaluate_all(routes)
    assert len(before) == 20
    index = page.evaluate(
        """() => document.styleSheets[0].insertRule(
            '.body-svg :is(.callout-label, .callout-status) {font-size: 21px !important}',
            document.styleSheets[0].cssRules.length)"""
    )
    try:
        for figure in ("neutral", "female", "male"):
            page.locator(f'.fig-btn[data-figure="{figure}"]').click()
            for view in ("back", "front"):
                page.locator(f"#view-{view}-btn").click()
                report = page.evaluate(_GEOMETRY_AUDIT_JS, 1)
                for check in ("crossings", "overMarkers", "overlaps", "outside", "clipped"):
                    assert not report[check], (figure, view, check, report[check])
        page.locator('.fig-btn[data-figure="neutral"]').click()
        after = markers.evaluate_all(routes)
        assert any(a["end"] != b["end"] for a, b in zip(before, after, strict=True))
        for original, enlarged in zip(before, after, strict=True):
            for name in ("id", "name", "points"):
                assert original[name] == enlarged[name]
            assert enlarged["titleY"] == pytest.approx(enlarged["end"][1] - 3)
    finally:
        page.evaluate("i => document.styleSheets[0].deleteRule(i)", index)
        page.locator("#view-back-btn").click()
        page.locator("#view-front-btn").click()
    assert markers.evaluate_all(routes) == before


def test_sensory_callouts_fit_with_wide_letters(public_page: Page, public_site_url: str) -> None:
    """A reader's wide letters condense only the captions that would leave the map."""
    page = public_page
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(public_site_url + "/sensory/", timeout=120_000)
    # The letter spacing that a reader may set (WCAG 2.2, 1.4.12) stands for a wider font.
    page.evaluate(
        """() => document.styleSheets[0].insertRule(
            '.body-svg .callout-label { letter-spacing: 0.12em !important; }',
            document.styleSheets[0].cssRules.length)"""
    )
    for width in (641, 981):
        page.set_viewport_size({"width": width, "height": 900})
        for view in ("front", "back"):
            page.locator(f"#view-{view}-btn").click()
            page.wait_for_function(
                """() => {
                    const svg = document.getElementById('body-svg');
                    const map = svg.getBoundingClientRect();
                    const captions = [...svg.querySelectorAll('.callout-label')];
                    const condensed = captions.filter(c => c.hasAttribute('textLength'));
                    return condensed.length > 0 && condensed.length < captions.length &&
                        captions.every(c => {
                            const box = c.getBoundingClientRect();
                            return box.width > 0 && box.left >= map.left && box.right <= map.right;
                        });
                }"""
            )
    # With the reader's setting gone and a wide map, every caption is natural again.
    page.evaluate("document.styleSheets[0].deleteRule(document.styleSheets[0].cssRules.length - 1)")
    page.set_viewport_size({"width": 980, "height": 900})
    page.wait_for_function(
        """() => document.querySelectorAll('.callout-label').length > 0 &&
            !document.querySelector('.body-svg [textLength]')"""
    )


def test_feedback_routes_use_only_the_selected_projection(
    public_page: Page, public_site_url: str
) -> None:
    """Never draw an anterior sensor on the back or throw away the selected phase."""
    page = public_page
    page.emulate_media(reduced_motion="reduce")
    page.goto(public_site_url + "/sensory/")
    picker = page.locator("#atlas-pathway")
    paths = page.locator("#loop-tracks-layer .lt")
    phase = page.locator('.trace-phase[data-phase="2"]')
    for loop in LOOP_SPECS:
        picker.select_option(loop.id)
        phase.click()
        front = paths.first.get_attribute("d")
        assert front
        page.locator("#view-back-btn").click()
        assert picker.input_value() == loop.id
        assert phase.get_attribute("aria-pressed") == "true"
        if loop.id in ("sws-plas", "theta-gamma"):
            assert paths.count() > 0
            assert paths.first.get_attribute("d") != front
            assert page.locator(".trace-caption").is_hidden()
        else:
            assert paths.count() == 0
            assert page.locator("#loop-layer .loop-node").count() == 0
            assert page.locator(".site-marker.in-loop, .site-marker.is-idle").count() == 0
            assert page.locator(".trace-caption").inner_text() == "View this path from the front"
        page.locator("#view-front-btn").click()
        assert paths.first.get_attribute("d") == front
        assert phase.get_attribute("aria-pressed") == "true"

    page.emulate_media(reduced_motion="no-preference")
    picker.select_option("server-macro")
    page.locator("#view-back-btn").click()
    play = page.locator(".trace-play")
    assert play.inner_text() == "Play"
    play.click()
    assert page.locator("#view-front-btn").get_attribute("aria-pressed") == "true"
    assert paths.count() > 0
    assert play.inner_text() == "Pause"
