# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus browser qualification
"""Drive the simulator against a live application with a private database."""

from typing import Any

from playwright.sync_api import expect, sync_playwright

from tests.e2e.test_panel_smoke import auth_token as auth_token
from tests.e2e.test_panel_smoke import server_url as server_url


def test_lazarus_panel(server_url: str, auth_token: str) -> None:
    """Recover from lost connectivity and reconcile controls with the owner's session."""
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 640})
        cdp = page.context.new_cdp_session(page)
        sheets: list[dict[str, Any]] = []
        cdp.on("CSS.styleSheetAdded", lambda event: sheets.append(event))
        cdp.send("DOM.enable")
        cdp.send("CSS.enable")
        cdp.send("CSS.startRuleUsageTracking")
        cdp.send("Profiler.enable")
        cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
        page.goto(server_url + "/static/lazarus.html")
        status = page.get_by_role("status")
        start = page.get_by_role("button", name="Start")
        step = page.get_by_role("button", name="Step 0.01 s")
        stop = page.get_by_role("button", name="Stop")
        refresh = page.get_by_role("button", name="Refresh")
        preset = page.get_by_label("Simulation preset")
        expect(status).to_contain_text("Session unconfirmed")
        expect(start).to_be_disabled()
        page.keyboard.press("Tab")
        expect(page.get_by_role("link", name="Fluctara")).to_be_focused()
        assert (
            page.locator(":focus-visible").evaluate("el => getComputedStyle(el).outlineWidth")
            == "3px"
        )
        page.evaluate("token => localStorage.setItem('fluctara_token', token)", auth_token)
        refresh.click()
        expect(status).to_have_text("Ready to start.", timeout=120_000)
        expect(preset).to_have_value("stress_reduction")
        headers = {"Authorization": f"Bearer {auth_token}"}
        root = server_url + "/api/v1/lazarus"
        targets = page.request.get(root + "/targets", headers=headers).json()["targets"]
        assert (
            preset.locator("option").evaluate_all("options => options.map(o => o.value)") == targets
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        preset.select_option("emotional_balance")
        start.click()
        expect(status).to_contain_text("Active")
        expect(preset).to_be_disabled()
        expect(start).to_be_disabled()
        current = page.request.get(root + "/session", headers=headers).json()
        assert current["target"] == "emotional_balance"
        with page.expect_response("**/sessions/update") as updated:
            step.click()
        assert updated.value.request.post_data_json == {"dt": 0.01}
        phi = updated.value.json()["phi"]
        expect(status).to_contain_text(f"coherence {phi:.4f}")
        page.context.set_offline(True)
        stop.click()
        expect(status).to_contain_text("Session unconfirmed")
        expect(step).to_be_disabled()
        page.context.set_offline(False)
        refresh.click()
        expect(status).to_contain_text("Active")
        assert (
            page.request.get(root + "/session", headers=headers).json()["session_id"]
            == current["session_id"]
        )
        stop.click()
        expect(status).to_contain_text(f"Final coherence {phi:.4f}")
        expect(start).to_be_enabled()
        start.click()
        expect(status).to_contain_text("Active")
        assert page.request.post(root + "/sessions/stop", headers=headers).ok
        step.click()
        expect(status).to_contain_text("No active simulation")
        expect(stop).to_be_disabled()
        expect(start).to_be_enabled()
        scripts = cdp.send("Profiler.takePreciseCoverage")["result"]
        script = next(s for s in scripts if s["url"].endswith("/js/lazarus.js"))
        missed = [r for fn in script["functions"] for r in fn["ranges"] if not r["count"]]
        assert not missed
        sheet = next(
            item["header"]
            for item in sheets
            if item["header"]["sourceURL"].endswith("/css/lazarus.css")
        )
        usage = cdp.send("CSS.stopRuleUsageTracking")["ruleUsage"]
        used = {
            r["startOffset"]
            for r in usage
            if r["styleSheetId"] == sheet["styleSheetId"] and r["used"]
        }
        rules = page.evaluate("document.querySelector('link[href*=lazarus]').sheet.cssRules.length")
        assert len(used) == rules > 0
        page.set_viewport_size({"width": 1280, "height": 800})
        page.reload()
        expect(status).to_have_text("Ready to start.")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()
