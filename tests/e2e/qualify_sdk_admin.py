# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SDK Admin browser qualification
"""Exercise registration and key rotation with Chromium and the real dashboard server."""

from playwright.sync_api import expect, sync_playwright

from tests.e2e.test_panel_smoke import auth_token as auth_token
from tests.e2e.test_panel_smoke import server_url as server_url


def test_sdk_admin(server_url: str, auth_token: str) -> None:
    """Persist the selected tier, render names as text and require explicit key replacement."""
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(extra_http_headers={"Authorization": f"Bearer {auth_token}"})
        profiler = page.context.new_cdp_session(page)
        profiler.send("Profiler.enable")
        profiler.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
        page.goto(server_url)
        page.wait_for_selector("#panel-dashboard.active")
        nav = page.locator('button[data-panel="sdkadmin"]')
        # Switch twice in one task so the earlier list response arrives after deactivation.
        nav.evaluate("button => { button.click(); button.click(); }")
        panel = page.locator("#panel-sdkadmin")
        status = panel.get_by_role("status")
        roster = panel.locator("#sdk-orgs")
        expect(roster).to_have_text("No organizations")
        name = "<em>Studio</em>"
        panel.get_by_label("Organization name").fill(name)
        panel.get_by_label("Contact email").fill("studio@example.test")
        panel.get_by_label("License tier").select_option("professional")
        panel.get_by_role("button", name="Register").click()
        expect(status).to_contain_text("professional")
        expect(roster.get_by_role("heading")).to_have_text(name)
        expect(roster.locator("em")).to_have_count(0)
        org = roster.locator("code").inner_text()
        license_url = f"{server_url}/api/v1/sdk/organizations/{org}/license"
        before = page.request.get(license_url).json()
        assert before["tier"] == "professional"
        roster.get_by_text("Change license").click()
        roster.get_by_label("New tier").select_option("enterprise")
        replace = roster.get_by_role("button", name="Replace license")
        replace.click()
        assert page.request.get(license_url).json()["license_id"] == before["license_id"]
        roster.get_by_role("checkbox").check()
        replace.click()
        expect(status).to_contain_text("License replaced")
        after = page.request.get(license_url).json()
        assert after["tier"] == "enterprise" and before["license_id"] != after["license_id"]
        assert after["api_key"] not in panel.inner_text()
        page.locator('button[data-panel="dashboard"]').click()
        expect(roster).to_be_empty()
        page.context.set_offline(True)
        nav.click()
        expect(roster).to_contain_text("Cannot load")
        panel.get_by_label("Organization name").fill("Offline")
        panel.get_by_label("Contact email").fill("studio@example.test")
        panel.get_by_role("button", name="Register").click()
        expect(status).to_contain_text("could not be confirmed")
        page.context.set_offline(False)
        nav.click()
        expect(roster.get_by_role("heading")).to_have_text(name)
        # A submitted registration may finish after the account view has closed.
        panel.get_by_label("Organization name").fill("Second studio")
        panel.get_by_label("Contact email").fill("other@example.test")
        with page.expect_response(
            lambda r: r.url.endswith("/sdk/organizations") and r.request.method == "POST"
        ) as saved:
            panel.locator("form#sdk-register").evaluate(
                """form => {
                    form.requestSubmit();
                    document.querySelector('button[data-panel="dashboard"]').click();
                }"""
            )
        assert saved.value.status == 200
        nav.click()
        expect(roster.get_by_role("heading")).to_have_count(2)
        expect(status).to_be_empty()
        scripts = profiler.send("Profiler.takePreciseCoverage")["result"]
        panel_script = next(
            script for script in scripts if script["url"].endswith("/panels/sdkadmin.js")
        )
        missed = [
            region
            for function in panel_script["functions"]
            for region in function["ranges"]
            if not region["count"]
        ]
        assert not missed
        browser.close()
