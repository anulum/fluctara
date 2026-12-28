# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual sleep observation browser qualification
"""Explicit browser-job suite; requires provisioned Playwright/Chromium, never skips.

Launches the real application with an owned SQLite database and authentic caller.
Run explicitly with pytest; ordinary Python-only collection does not include this
qualify_ module. The product-validation CI job invokes it with the browser extra.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import APIResponse, Page, Route, expect, sync_playwright

from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token


@pytest.fixture(scope="module")
def sleep_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, str]]:
    """Own a real server process, disk SQL and disposable authentication/sealing keys."""
    directory = tmp_path_factory.mktemp("sleep-browser")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = int(listener.getsockname()[1])
    secret = "sleep-browser-disposable-authentication"
    environment = {
        **os.environ,
        "FLUCTARA_AUTH_SECRET": secret,
        "FLUCTARA_RIGHTS_DB_PATH": str(directory / "rights.db"),
        "FLUCTARA_DB_URL": sqlite_url_for_path(directory / "sleep.sqlite"),
        "FLUCTARA_PHI_ENCRYPTION_KEY": "sleep-browser-disposable-sealing",
    }
    with (directory / "server.log").open("wb") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "fluctara.server:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 300
        while True:
            assert process.poll() is None, "Owned application exited during startup"
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=300) as response:
                    if response.status == 200:
                        break
            except OSError:
                assert time.monotonic() < deadline, "Owned application did not become ready"
                time.sleep(0.5)
        yield url, secret
    finally:
        process.terminate()
        try:
            process.wait(timeout=300)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=300)


@pytest.fixture(params=[{"width": 1366, "height": 900}, {"width": 390, "height": 844}])
def sleep_page(sleep_server: tuple[str, str], request: pytest.FixtureRequest) -> Iterator[Page]:
    """Open actual desktop/mobile Chromium with a fresh authentic user for each journey."""
    url, secret = sleep_server
    token = create_token(f"sleep-{request.node.name}", secret)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, timeout=300_000)
        context = browser.new_context(
            viewport=request.param, extra_http_headers={"Authorization": f"Bearer {token}"}
        )
        context.set_default_timeout(120_000)
        assert context.request.post(
            f"{url}/api/v1/privacy/consent",
            data={"purpose": "PUR-BIOMETRIC", "granted": True},
            timeout=120_000,
        ).ok
        page = context.new_page()
        try:
            page.goto(f"{url}/", wait_until="domcontentloaded", timeout=120_000)
            expect(page.locator("#header-version")).to_contain_text("v")
            page.locator("#sleep-open").click()
            expect(page.locator("#panel-sleep")).to_be_visible()
            expect(page.locator("#sleep-stages")).to_contain_text("N3", timeout=120_000)
            expect(page.locator("#sleep-history")).to_contain_text(
                "No reported records", timeout=120_000
            )
            yield page
        finally:
            context.close()
            browser.close()


def _await_held_response(page: Page, held: list[tuple[Route, APIResponse]]) -> None:
    """Pump actual RPCs until a real held transport response has completed, without sleeps."""
    deadline = time.monotonic() + 300
    while not held:
        assert time.monotonic() < deadline, "Actual server acknowledgement did not arrive"
        assert page.request.get(f"{page.url.split('/static/')[0]}/health").ok


def test_reported_record_and_zero_hour_render_truthfully(sleep_page: Page, tmp_path: Path) -> None:
    """A real user records minutes, completes once and sees unknown score/source."""
    page = sleep_page
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    expect(page.locator("#panel-sleep")).to_contain_text("no detection or automatic output")
    page.locator("#sleep-hour").fill("0")
    with page.expect_response(
        lambda response: "/circadian/recommend?hour=0" in response.url
    ) as clock:
        page.locator("#sleep-clock").click()
    assert clock.value.status == 200 and clock.value.json()["hour"] == 0
    expect(page.locator("#sleep-circadian-rec")).to_contain_text("Hour 0")
    expect(page.locator("#sleep-circadian-rec")).to_contain_text("editorial_default")
    assert (
        page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/circadian").json() is None
    )
    page.locator("#sleep-start").click()
    expect(page.locator("#sleep-session-id")).not_to_have_text("--")
    sid = page.locator("#sleep-session-id").inner_text()
    page.locator("#sleep-current-stage").select_option("n3")
    page.locator("#sleep-duration").fill("30.5")
    with page.expect_response(lambda response: response.url.endswith(f"/{sid}/stage")) as report:
        page.locator("#sleep-update").click()
    assert report.value.status == 200
    expect(page.locator("#sleep-deep")).to_have_text("30.5 min (reported)")
    expect(page.locator("#sleep-rec-freq")).to_contain_text("editorial")
    page.locator("#sleep-stop").click()
    expect(page.locator("#sleep-history")).to_contain_text(sid)
    expect(page.locator("#sleep-history")).to_contain_text("user_report")
    expect(page.locator("#sleep-score")).to_have_text("Unavailable")
    saved = page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions/{sid}").json()
    assert saved["sleep_score"] is None and saved["total_deep_min"] == 30.5
    page.locator("#sleep-stop").click()
    expect(page.locator("#sleep-stop")).to_be_enabled()
    assert (
        page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions/{sid}").json()
        == saved
    )
    with page.expect_response(lambda response: response.url.endswith(f"/{sid}/stage")) as closed:
        page.locator("#sleep-update").click()
    assert closed.value.status == 409
    assert (
        page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions/{sid}").json()
        == saved
    )
    page.locator("#sleep-dream-start").click()
    expect(page.locator("#sleep-dream-status")).to_contain_text("REM unmeasured; emitted cues: 0")
    assert not errors
    page.locator("#panel-sleep").screenshot(path=str(tmp_path / "reported-sleep.png"))


def test_invalid_inputs_do_not_append_or_request_a_clock(sleep_page: Page) -> None:
    """Actual form validation preserves the record and previously displayed suggestion."""
    page = sleep_page
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))
    page.locator("#sleep-start").click()
    expect(page.locator("#sleep-session-id")).not_to_have_text("--")
    sid = page.locator("#sleep-session-id").inner_text()
    page.locator("#sleep-duration").fill("-1")
    page.locator("#sleep-update").click()
    page.locator("#sleep-hour").fill("24")
    page.locator("#sleep-clock").click()
    assert not any(
        url.endswith(f"/{sid}/stage") or "/circadian/recommend" in url for url in requests
    )
    saved = page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions/{sid}").json()
    assert saved["stages_history"] == []
    expect(page.locator("#sleep-score")).to_have_text("Unavailable")


def test_uncertain_append_is_not_replayed_and_history_recovers(sleep_page: Page) -> None:
    """An actual committed report with a lost acknowledgement is read back, never replayed."""
    page = sleep_page
    page.locator("#sleep-start").click()
    expect(page.locator("#sleep-session-id")).not_to_have_text("--")
    sid = page.locator("#sleep-session-id").inner_text()
    page.locator("#sleep-current-stage").select_option("n3")
    page.locator("#sleep-duration").fill("5")
    committed: list[int] = []

    def lose_acknowledgement(route: Route) -> None:
        """Let real SQL commit, then lose only the transport acknowledgement."""
        response = route.fetch()
        assert response.status == 200
        committed.append(response.json()["total_deep_min"])
        route.abort("failed")

    page.route(f"**/sessions/{sid}/stage", lose_acknowledgement)
    page.locator("#sleep-update").click()
    expect(page.locator("#sleep-update")).to_be_enabled()
    assert committed == [5]
    saved = page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions/{sid}").json()
    assert len(saved["stages_history"]) == 1 and saved["total_deep_min"] == 5
    page.unroute(f"**/sessions/{sid}/stage", lose_acknowledgement)
    page.locator("#sleep-open").click()
    expect(page.locator("#sleep-history")).to_contain_text(sid)
    expect(page.locator("#sleep-history")).to_contain_text("user_report")
    assert (
        len(
            page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions/{sid}").json()[
                "stages_history"
            ]
        )
        == 1
    )


def test_panel_transition_discards_a_late_response(sleep_page: Page) -> None:
    """A real response held at the browser boundary cannot overwrite a new panel generation."""
    page = sleep_page
    held: list[tuple[Route, APIResponse]] = []

    def hold_response(route: Route) -> None:
        """Preserve the actual server response while controlling acknowledgement timing."""
        response = route.fetch()
        assert response.status == 200
        held.append((route, response))

    page.route("**/circadian/recommend?hour=0", hold_response)
    page.locator("#sleep-hour").fill("0")
    page.locator("#sleep-clock").click()
    expect(page.locator("#sleep-clock")).to_be_disabled()
    # Reopening runs the actual deactivate/activate lifecycle on desktop and mobile.
    page.locator("#sleep-open").click()
    expect(page.locator("#sleep-history")).to_contain_text("No reported records")
    _await_held_response(page, held)
    assert len(held) == 1
    route, response = held[0]
    route.fulfill(response=response)
    expect(page.locator("#sleep-clock")).to_be_enabled()
    expect(page.locator("#sleep-circadian-rec")).to_be_empty()
    page.unroute("**/circadian/recommend?hour=0", hold_response)
    page.locator("#sleep-clock").click()
    expect(page.locator("#sleep-circadian-rec")).to_contain_text("Hour 0")


def test_record_controls_share_one_pending_mutation(sleep_page: Page) -> None:
    """Actual network delay cannot switch the displayed record during another mutation."""
    page = sleep_page
    held: list[tuple[Route, APIResponse]] = []

    def hold_creation(route: Route) -> None:
        """Create a real record while holding its acknowledgement at the browser boundary."""
        response = route.fetch()
        assert response.status == 200
        held.append((route, response))

    page.route("**/sessions/start?target_stage=n3", hold_creation)
    page.locator("#sleep-start").click()
    for button in ["sleep-start", "sleep-stop", "sleep-update"]:
        expect(page.locator(f"#{button}")).to_be_disabled()
    _await_held_response(page, held)
    assert len(held) == 1
    route, response = held[0]
    route.fulfill(response=response)
    expect(page.locator("#sleep-session-id")).to_have_text(response.json()["session_id"])
    for button in ["sleep-start", "sleep-stop", "sleep-update"]:
        expect(page.locator(f"#{button}")).to_be_enabled()
    saved = page.request.get(f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions").json()
    assert len(saved["sessions"]) == 1 and saved["sessions"][0]["stages_history"] == []


def test_reopening_refreshes_a_read_that_was_already_pending(sleep_page: Page) -> None:
    """Late old history cannot suppress the fresh read needed after panel reactivation."""
    page = sleep_page
    held: list[tuple[Route, APIResponse]] = []
    history_requests: list[str] = []

    def hold_first_history(route: Route) -> None:
        """Hold only the first real read; every subsequent read reaches actual SQL."""
        history_requests.append(route.request.url)
        if held:
            route.continue_()
            return
        response = route.fetch()
        assert response.status == 200 and response.json()["sessions"] == []
        held.append((route, response))

    page.route("**/sleep/sessions?limit=10", hold_first_history)
    page.locator("#sleep-open").click()
    _await_held_response(page, held)
    new_record = page.request.post(
        f"{page.url.split('/static/')[0]}/api/v1/sleep/sessions/start"
    ).json()
    page.locator("#sleep-open").click()
    route, response = held[0]
    route.fulfill(response=response)
    expect(page.locator("#sleep-history")).to_contain_text(new_record["session_id"])
    assert len(history_requests) == 2


def _notify_tab(page: Page, purpose: str) -> None:
    """Announce a choice over the same origin channel as the account interface."""
    page.evaluate(
        """purpose => {
        const bus = new BroadcastChannel('fluctara:privacy-withdrawal');
        bus.postMessage(purpose);
        bus.close();
    }""",
        purpose,
    )


def test_withdrawing_in_another_tab_clears_journal_and_prevents_upload(sleep_page: Page) -> None:
    """A real withdrawal clears local minutes without interrupting the clock tool."""
    page = sleep_page
    page.locator("#sleep-start").click()
    expect(page.locator("#sleep-session-id")).not_to_have_text("--", timeout=120_000)
    page.locator("#sleep-duration").fill("35")
    page.locator("#sleep-dream-start").click()
    expect(page.locator("#sleep-dream-id")).not_to_have_text("--", timeout=120_000)
    origin = page.url.split("/static/")[0]
    other = page.context.new_page()
    other.goto(f"{origin}/health")
    _notify_tab(other, "PUR-DEVICE")
    assert other.request.post(
        f"{origin}/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC", timeout=120_000
    ).ok
    expect(page.locator("#sleep-duration")).to_have_value("35", timeout=120_000)
    _notify_tab(other, "PUR-BIOMETRIC")
    expect(page.locator("#sleep-consent")).to_contain_text("withdrawn", timeout=120_000)
    expect(page.locator("#sleep-duration")).to_have_value("", timeout=120_000)
    expect(page.locator("#sleep-session-id")).to_have_text("--", timeout=120_000)
    expect(page.locator("#sleep-dream-id")).to_have_text("--", timeout=120_000)
    expect(page.locator("#sleep-history")).to_be_empty(timeout=120_000)
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    page.locator("#sleep-start").click()
    expect(page.locator("#sleep-consent")).to_contain_text(
        "require biometric consent", timeout=120_000
    )
    assert not any("/sleep/sessions" in url for url in requests)
    page.locator("#sleep-hour").fill("0")
    page.locator("#sleep-clock").click()
    expect(page.locator("#sleep-circadian-rec")).to_contain_text("Hour 0", timeout=120_000)
    expect(page.locator("#sleep-stages")).to_contain_text("N3", timeout=120_000)


@pytest.mark.parametrize("disconnect", [False, True])
def test_withdrawal_during_a_check_discards_the_old_decision(
    sleep_page: Page, disconnect: bool
) -> None:
    """Discard the real earlier permission when a withdrawal overtakes its response."""
    page = sleep_page
    held: list[tuple[Route, APIResponse]] = []

    def hold_choice(route: Route) -> None:
        """Delay the granted response before the browser can use it."""
        response = route.fetch(timeout=120_000)
        assert response.ok and response.json()["allowed"] is True
        held.append((route, response))

    page.route("**/privacy/processing/check", hold_choice)
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    page.locator("#sleep-start").click()
    _await_held_response(page, held)
    origin = page.url.split("/static/")[0]
    assert page.request.post(
        f"{origin}/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC", timeout=120_000
    ).ok
    _notify_tab(page, "PUR-BIOMETRIC")
    expect(page.locator("#sleep-consent")).to_contain_text("withdrawn", timeout=120_000)
    route, response = held[0]
    if disconnect:
        route.abort("failed")
    else:
        route.fulfill(response=response)
    expect(page.locator("#sleep-start")).to_be_enabled(timeout=120_000)
    expect(page.locator("#sleep-consent")).to_contain_text("withdrawn", timeout=120_000)
    assert page.get_by_text("Failed to fetch", exact=True).count() == 0
    assert not any("/sleep/sessions" in url for url in requests)
    expect(page.locator("#sleep-session-id")).to_have_text("--", timeout=120_000)


def test_refusal_after_the_check_clears_the_panel(sleep_page: Page) -> None:
    """A browser without cross-tab messaging still clears a draft on the final refusal."""
    page = sleep_page
    page.add_init_script("delete window.BroadcastChannel")
    page.reload(wait_until="domcontentloaded", timeout=120_000)
    assert page.evaluate("typeof BroadcastChannel") == "undefined"
    page.locator("#sleep-open").click()
    expect(page.locator("#sleep-history")).to_contain_text("No reported records", timeout=120_000)
    page.locator("#sleep-start").click()
    expect(page.locator("#sleep-session-id")).not_to_have_text("--", timeout=120_000)
    page.locator("#sleep-duration").fill("29")
    origin = page.url.split("/static/")[0]

    def refuse(route: Route) -> None:
        """Refuse from another client after the check and before the actual request."""
        assert page.request.post(
            f"{origin}/api/v1/privacy/consent",
            data={"purpose": "PUR-BIOMETRIC", "granted": False},
            timeout=120_000,
        ).ok
        route.continue_()

    page.route("**/sessions/*/stage", refuse)
    with page.expect_response("**/sessions/*/stage") as result:
        page.locator("#sleep-update").click()
    assert result.value.status == 403
    expect(page.locator("#sleep-consent")).to_contain_text("unavailable", timeout=120_000)
    expect(page.locator("#sleep-duration")).to_have_value("", timeout=120_000)
    expect(page.locator("#sleep-session-id")).to_have_text("--", timeout=120_000)


def test_account_change_discards_the_open_draft(sleep_page: Page) -> None:
    """A change to the account in a second tab releases the prior user's input."""
    page = sleep_page
    page.locator("#sleep-duration").fill("14")
    other = page.context.new_page()
    other.goto(page.url.split("/static/")[0] + "/health")
    other.evaluate("localStorage.setItem('display-language', 'sk')")
    other.evaluate("localStorage.setItem('fluctara_token', '')")
    expect(page.locator("#sleep-duration")).to_have_value("", timeout=120_000)
    page.locator("#sleep-duration").fill("24")
    other.evaluate("localStorage.clear()")
    expect(page.locator("#sleep-duration")).to_have_value("", timeout=120_000)
