# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public sensory body map browser regressions
"""Verify the shipped ``/sensory/`` page behaviour, CSP, accessibility, and reflow in Chromium."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from tools.public_sensory_content import (
    INTERFACE_SPECS,
    LOOP_SPECS,
    MANUFACTURER_DISCLAIMER,
    MANUFACTURER_LINK_HINT,
    MANUFACTURER_LINKS,
    NON_PRODUCT_CATALOG_DEVICES,
)

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus
from tests.e2e.test_public_site_layout import public_page as public_page
from tests.e2e.test_public_site_layout import public_site_url as public_site_url

if TYPE_CHECKING:
    from playwright.sync_api import Browser, ConsoleMessage, Page, Request


def _browser_from_page(page: Page) -> Browser:
    """Return the active Chromium browser backing the shared public-site fixture."""

    browser = page.context.browser
    assert browser is not None
    return browser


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
        """() => {
            window.__cspViolations = [];
            document.addEventListener('securitypolicyviolation', (e) => {
                window.__cspViolations.push(
                    `${e.violatedDirective}:${e.blockedURI || 'inline'}`
                );
            });
        }"""
    )

    def _on_console(msg: ConsoleMessage) -> None:
        if msg.type == "error":
            console_errors.append(msg.text)

    def _on_request(req: Request) -> None:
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

    csp_violations = page.evaluate("window.__cspViolations || []")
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
            return set(
                page.locator("#markers-layer .site-marker:not(.is-dimmed)").evaluate_all(
                    "els => els.map(e => e.getAttribute('data-site-id'))"
                )
            )

        def _visible_row_count() -> int:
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
        sim_statuses = set(
            page.locator("#inventory-tbody tr:not([hidden]) .tbl-dev").evaluate_all(
                "els => els.map(e => e.getAttribute('data-public-status'))"
            )
        )
        assert sim_statuses == {"simulated"}

        page.locator('[data-status="planned"]').click()
        expected_planned = {
            "scalp-eeg",
            "forehead-fnirs",
            "eyes-gaze",
            "face-expression",
            "chest-ecg",
            "chest-hr",
            "chest-breath",
            "wrist-wearables",
            "arm-glucose",
            "wrist-apollo",
        }
        assert _visible_marker_ids() == expected_planned
        assert _visible_row_count() == len(expected_planned)
        planned_statuses = set(
            page.locator("#inventory-tbody tr:not([hidden]) .tbl-dev").evaluate_all(
                "els => els.map(e => e.getAttribute('data-public-status'))"
            )
        )
        assert planned_statuses == {"planned"}

        page.locator('[data-status="works_today"]').click()
        pure_planned = {
            "forehead-fnirs",
            "eyes-gaze",
            "face-expression",
            "wrist-wearables",
            "arm-glucose",
            "wrist-apollo",
        }
        expected_works = {s.id for s in INTERFACE_SPECS} - pure_planned
        assert _visible_marker_ids() == expected_works
        assert _visible_row_count() == len(expected_works)
        works_statuses = set(
            page.locator("#inventory-tbody tr:not([hidden]) .tbl-dev").evaluate_all(
                "els => els.map(e => e.getAttribute('data-public-status'))"
            )
        )
        assert works_statuses == {"works_today"}

        page.locator('[data-status="all"]').click()
        assert len(_visible_marker_ids()) == len(INTERFACE_SPECS)
        assert _visible_row_count() == len(INTERFACE_SPECS)

        _assert_clean_audit(page, console_errors, page_errors, off_origin)
    finally:
        page.context.close()


def test_manufacturer_links_accessible_names_per_device_status_and_nav_links(
    public_page: Page, public_site_url: str
) -> None:
    """Real-product links carry accessible names, per-device statuses stay exact, nav links work."""

    browser = _browser_from_page(public_page)
    page, console_errors, page_errors, off_origin = _open_audited_page(browser, public_site_url)
    try:
        assert MANUFACTURER_DISCLAIMER in (page.locator("#inspector").text_content() or "")
        assert MANUFACTURER_DISCLAIMER in (page.locator(".table-section").text_content() or "")

        # Every real-product device has an accessible manufacturer link in the rendered page.
        for dt, mfr in MANUFACTURER_LINKS.items():
            display_name = DEVICE_CATALOG[dt].display_name
            expected_name = f"{display_name} — {mfr.manufacturer} ({MANUFACTURER_LINK_HINT})"
            links = page.get_by_role("link", name=expected_name, exact=True)
            assert links.count() >= 1, expected_name
            first_link = links.first
            assert first_link.get_attribute("href") == mfr.url
            assert first_link.get_attribute("rel") == "noopener"
            assert first_link.get_attribute("target") == "_blank"
            assert MANUFACTURER_LINK_HINT in (first_link.text_content() or "")

        # Synthetic and protocol-only devices carry zero manufacturer links.
        for dt in NON_PRODUCT_CATALOG_DEVICES:
            dev_rows = page.locator(f'#inventory-tbody .tbl-dev[data-device-type="{dt.value}"]')
            assert dev_rows.count() >= 1, dt.value
            assert dev_rows.locator("a").count() == 0, dt.value

        # Mixed-site not_integrated devices never appear under Works today.
        mixed_planned = (
            DeviceType.EMOTIV_EPOC_X,
            DeviceType.EMOTIV_INSIGHT,
            DeviceType.FOCUSCALM,
            DeviceType.LIEF,
            DeviceType.POLAR_VERITY,
            DeviceType.HEARTMATH,
            DeviceType.SPIRE,
        )
        for dt in mixed_planned:
            assert DEVICE_CATALOG[dt].integration is IntegrationStatus.NOT_INTEGRATED
            row = page.locator(f'#inventory-tbody .tbl-dev[data-device-type="{dt.value}"]').first
            assert row.get_attribute("data-public-status") == "planned"
            assert row.get_attribute("data-integration") == "not_integrated"
            assert "○ Planned" in (row.text_content() or "")
            assert "Works today" not in (row.text_content() or "")

        # Scalp EEG inspector shows plain customer copy and expandable technical identifiers.
        page.locator('#markers-layer .site-marker[data-site-id="scalp-eeg"]').dispatch_event(
            "click"
        )
        scalp_marker = page.locator('#markers-layer .site-marker[data-site-id="scalp-eeg"]')
        assert "3 planned" in (scalp_marker.get_attribute("aria-label") or "")
        emotiv_card = page.locator('#insp-devices li[data-device-type="emotiv_epoc_x"]')
        assert emotiv_card.get_attribute("data-public-status") == "planned"
        assert "planned · not integrated yet" in (emotiv_card.text_content() or "")
        tech_summary = emotiv_card.locator("details.device-tech summary")
        tech_summary.click()
        assert emotiv_card.locator("details.device-tech").get_attribute("open") is not None
        assert "integration=not_integrated" in (
            emotiv_card.locator("details.device-tech code").text_content() or ""
        )

        # Muse S (Gen 2) carries the explicit untested Muse S Athena note in inspector and table.
        muse_s_note = "Muse S (Gen 2). The current Muse S Athena has not been tested with Fluctara."
        muse_s_card = page.locator('#insp-devices li[data-device-type="muse_s"]')
        assert muse_s_note in (muse_s_card.text_content() or "")
        muse_s_row = page.locator('#inventory-tbody .tbl-dev[data-device-type="muse_s"]').first
        assert muse_s_note in (muse_s_row.text_content() or "")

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
            assert (
                page.locator("#loop-layer .loop-node-title").text_content() == loop.decision_title
            )
            for step_idx, expected_text in enumerate(loop.steps):
                page.locator(f'.step-tab[data-step="{step_idx}"]').click()
                assert page.locator("#stepper-text").text_content() == expected_text
            if loop.id == "rsa-01hz":
                assert page.locator("#loop-layer path.loop-track").count() >= 1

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
        assert rm_page.locator("#loop-layer .loop-flow").count() == 0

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
        nojs_page.goto(public_site_url + "/sensory/", wait_until="domcontentloaded")
        assert nojs_page.locator("#inventory-tbody tr").count() == len(INTERFACE_SPECS)
        assert nojs_page.locator("#polar_h10").count() == 1
        assert nojs_page.locator("#loop-sws-plas").count() == 1
        assert nojs_page.evaluate("document.documentElement.scrollWidth") <= 390
    finally:
        nojs_ctx.close()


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

        # 3. Search, 7 facets, qualification ladder, Device -> Loop, and pagination work.
        assert page.locator("#device-cards .dev-card").count() == 24
        page.locator("#dir-more-btn").click()
        assert page.locator("#device-cards .dev-card").count() == len(DEVICE_CATALOG)
        polar_card = page.locator('#device-cards .dev-card[data-device-type="polar_h10"]')
        assert "1/4 · Adapter implemented" in (polar_card.text_content() or "")
        assert "0.1 Hz RSA" in (polar_card.text_content() or "")

        page.locator("#facet-status").select_option("works_today")
        assert page.locator("#device-cards .dev-card").count() == 10
        page.locator("#facet-manufacturer").select_option("OpenBCI")
        assert page.locator("#device-cards .dev-card").count() == 3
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
        assert "<40 ms" in (dl_page.locator("#stepper-gate").text_content() or "")

        _assert_clean_audit(dl_page, dl_con, dl_err, dl_off)
    finally:
        dl_page.context.close()
