# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile timer browser qualification
"""Exercise the installed worker and timer against the live server."""

import json
from pathlib import Path
from typing import Any

from playwright.sync_api import expect, sync_playwright
from websockets.sync.client import connect

from tests.e2e.test_panel_smoke import server_url as server_url


def _verify_script(scripts: list[dict[str, Any]], name: str) -> None:
    """Check V8 function and block execution for the shipped JavaScript."""
    script = next(item for item in scripts if item["url"].endswith("/" + name))
    missed = [span for fn in script["functions"] for span in fn["ranges"] if not span["count"]]
    assert not missed, (name, missed)


def test_mobile_timer(server_url: str, tmp_path: Path) -> None:
    """Verify timer controls, cache boundaries, network fallback and offline relaunch."""
    with sync_playwright() as driver:
        browser = driver.chromium.launch_persistent_context(
            tmp_path, args=["--remote-debugging-port=0"], viewport={"width": 320, "height": 640}
        )
        page = browser.pages[0]
        page.goto(server_url + "/static/mobile/icon.svg")
        page.evaluate(
            "Promise.all(['unrelated','fluctara-quick-timer-v0'].map(k => caches.open(k)))"
        )
        cdp = page.context.new_cdp_session(page)
        tracking = {"callCount": True, "detailed": True}
        cdp.send("Profiler.enable")
        cdp.send("Profiler.startPreciseCoverage", tracking)
        port, endpoint = (tmp_path / "DevToolsActivePort").read_text().splitlines()
        with connect(f"ws://127.0.0.1:{port}{endpoint}", proxy=None) as root:
            root.send(
                json.dumps(
                    {
                        "id": 0,
                        "method": "Target.setAutoAttach",
                        "params": {
                            "autoAttach": True,
                            "waitForDebuggerOnStart": True,
                            "flatten": True,
                            "filter": [{"type": "service_worker"}],
                        },
                    }
                )
            )
            assert json.loads(root.recv(timeout=120))["result"] == {}
            base = server_url + "/static/mobile/"
            page.goto(base + "index.html", wait_until="domcontentloaded")
            attached = json.loads(root.recv(timeout=120))["params"]
            assert attached["waitingForDebugger"]

            def send(method: str, ident: int, params: dict[str, bool]) -> dict[str, Any]:
                """Request precise coverage directly from the worker target."""
                root.send(
                    json.dumps(
                        {
                            "sessionId": attached["sessionId"],
                            "method": method,
                            "id": ident,
                            "params": params,
                        }
                    )
                )
                messages = iter(lambda: json.loads(root.recv(timeout=120)), None)
                reply: dict[str, Any] = next(
                    event for event in messages if event.get("id") == ident
                )
                assert reply["id"] == ident and "result" in reply
                return reply

            send("Profiler.enable", 1, {})
            send("Profiler.startPreciseCoverage", 2, tracking)
            send("Runtime.runIfWaitingForDebugger", 3, {})
            expect(page.locator("#offline")).to_have_text(
                "Timer available offline.", timeout=120_000
            )
            page.wait_for_function("!!navigator.serviceWorker.controller")
            assert page.evaluate("navigator.serviceWorker.ready.then(r => r.scope)") == base
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.evaluate("caches.keys()") == ["unrelated", "fluctara-quick-timer-v1"]
            cache = "caches.open('fluctara-quick-timer-v1')"
            urls = page.evaluate(cache + ".then(async c => (await c.keys()).map(r => r.url))")
            assert sorted(urls) == [
                base + file
                for file in (
                    "icon.svg",
                    "index.html",
                    "manifest.webmanifest",
                    "presets.json",
                    "timer.js",
                )
            ]
            assert page.evaluate("fetch('/api/v3/mobile-pwa/health').then(r=>r.status)") == 401
            assert page.evaluate("fetch('presets.json',{method:'POST'}).then(r=>r.status)") == 405
            assert page.evaluate(cache + ".then(c=>c.delete('icon.svg'))")
            assert page.evaluate("fetch('icon.svg').then(r=>r.ok)")
            page.evaluate(cache + ".then(c=>c.add('icon.svg'))")
            preset = page.locator("#preset")
            duration = page.locator("#duration")
            timer = page.get_by_role("timer")
            state = page.get_by_role("status")
            preset.select_option("600")
            expect(timer).to_have_text("10:00")
            duration.fill("")
            expect(timer).to_have_text("00:00")
            duration.fill("30")
            start = page.get_by_role("button", name="Start")
            reset = page.get_by_role("button", name="Reset")
            start.click()
            expect(preset).to_be_disabled()
            page.get_by_role("button", name="Pause").click()
            expect(state).to_have_text("Paused")
            page.get_by_role("button", name="Resume").click()
            expect(state).to_have_text("Running")
            reset.click()
            expect(timer).to_have_text("00:30")
            duration.fill("1")
            start.click()
            expect(state).to_have_text("Complete")
            expect(timer).to_have_text("00:00")
            start.click()
            expect(state).to_have_text("Running")
            reset.click()
            _verify_script(cdp.send("Profiler.takePreciseCoverage")["result"], "timer.js")
            page.context.set_offline(True)
            response = page.reload()
            assert response and response.from_service_worker
            preset.select_option("900")
            expect(timer).to_have_text("15:00")
            start.click()
            expect(state).to_have_text("Running")
            reset.click()
            report = send("Profiler.takePreciseCoverage", 4, {})
            _verify_script(report["result"]["result"], "worker.js")
        browser.close()
