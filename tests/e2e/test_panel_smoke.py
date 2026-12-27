# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Playwright Panel Smoke Tests
"""Browser smoke tests for a representative slice of frontend panels.

Starts the Fluctara server on a free port, loads index.html in
headless Chromium, clicks each panel nav item, and verifies the
panel section becomes visible without JS errors.

**Caveats:**
- Panel navigation checks rendering. The twin, therapy and wellness tests also exercise consent.
- API calls from panels may return errors (no seed data) — the test
  only checks that the panel HTML appears, not API success.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator

import pytest

# Hermetic optional-extra guard: without the e2e extra the whole module skips
# at collection instead of erroring. Browsers come from playwright's default
# cache (~/.cache/ms-playwright) or an externally-set PLAYWRIGHT_BROWSERS_PATH.
pytest.importorskip("playwright.sync_api", reason="e2e extra (playwright) not installed")

from playwright.sync_api import Page, expect  # noqa: E402

_SHARED_SECRET = "e2e-test-secret-not-for-production"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def server_url(tmp_path_factory: pytest.TempPathFactory) -> Generator[str]:
    """Start a real application with a private rights ledger for the browser session."""
    port = _free_port()
    env = {
        **os.environ,
        "FLUCTARA_AUTH_SECRET": _SHARED_SECRET,
        "FLUCTARA_RIGHTS_DB_PATH": str(tmp_path_factory.mktemp("voice") / "rights.db"),
    }
    # Server logs go to a FILE, never a PIPE: the access log writes a line per
    # request, the browser's first-load storm produces enough of them to fill
    # an undrained 64 KiB pipe buffer, and a blocked write() then freezes the
    # server's event loop — every later request hangs (observed as goto
    # timeouts while curl probes wedged too).
    log_file = tmp_path_factory.mktemp("panel_smoke") / "uvicorn.log"
    with log_file.open("wb") as log:
        proc = subprocess.Popen(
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
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    # Wait for a served /health 200 — NOT a bare TCP connect: create_app plus
    # the lifespan route warm-up take ~30 s+ on an idle box (far longer under
    # load), and an accepted connection alone does not mean requests are being
    # answered. Fail LOUDLY if the server never comes up instead of letting
    # every browser test time out against a dead port.
    import httpx

    deadline = time.monotonic() + 300
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            response = httpx.get(f"http://127.0.0.1:{port}/health", timeout=300, trust_env=False)
            if response.status_code == 200:
                ready = True
                break
        except httpx.TransportError:
            time.sleep(0.5)
            continue
        time.sleep(0.5)
    if not ready:
        proc.terminate()
        proc.wait(timeout=300)
        pytest.fail(
            f"uvicorn did not serve /health on port {port} in 300 s; log tail:\n"
            f"{log_file.read_text(errors='replace')[-2000:]}"
        )
    yield f"http://127.0.0.1:{port}"
    proc.terminate()
    try:
        proc.wait(timeout=300)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=300)


# Representative panel IDs to smoke-test. Covers every sidebar section.
PANELS = [
    "dashboard",
    "orchestrator",
    "audio",
    "entrainment",
    "cymatics",
    "evs",
    "scpn",
    "ssgf",
    "protocols",
    "clinical",
    "sleep",
    "biometrics",
    "devices",
    "monitor",
    "breathpacer",
    "spaceweather",
    "closedloop",
    "content",
    "voiceai",
    "intelligence",
    "sessions",
    "analytics",
    "datacollection",
    "multitenant",
    "hub",
    "marketplace",
    "sdkadmin",
    "protocolgen",
    "predictive",
    "federated",
    "research",
    "webxr",
    "reporting",
    "globalexp",
    "i18nui",
    "realtime",
    "notifications",
    "advancedai",
    "therapy",
    "wellnessai",
    "community",
    "gamification",
    "clinicalcert",
    "clinicalvalidation",
    "hardwarev2",
    "enterprise",
    "mobile",
    "fnirs",
    "auth",
]


@pytest.fixture(scope="module")
def auth_token() -> str:
    """Generate a valid JWT using the shared test secret."""
    from fluctara.platform.auth import create_token

    return str(create_token("test_user", _SHARED_SECRET))


@pytest.fixture(scope="module")
def loaded_page(server_url: str, auth_token: str) -> Generator[Page]:
    """Single browser page loaded once, reused across all panel tests."""
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
            )
        except Error as exc:  # browser binary not provisioned on this machine
            pytest.skip(f"Chromium unavailable ('playwright install chromium'): {exc}")
        ctx = browser.new_context(
            extra_http_headers={"Authorization": f"Bearer {auth_token}"},
        )
        pg = ctx.new_page()
        pg.goto(f"{server_url}/", timeout=120_000)
        pg.wait_for_selector("button[data-panel]", timeout=120_000)
        yield pg
        browser.close()


@pytest.mark.parametrize("panel_id", PANELS)
def test_panel_renders(loaded_page: Page, panel_id: str) -> None:
    """Click a sidebar nav item and verify the panel section appears."""
    nav_btn = loaded_page.locator(f'button[data-panel="{panel_id}"]')
    if nav_btn.count() == 0:
        pytest.skip(f"No nav button for panel '{panel_id}'")
    nav_btn.click()
    panel = loaded_page.locator(f"#panel-{panel_id}")
    expect(panel).to_be_visible(timeout=120_000)


def test_voice_twin_checks_before_upload_and_resets_on_denial(
    loaded_page: Page, server_url: str, auth_token: str
) -> None:
    """Drive the real panel and observe requests before consent and after withdrawal."""
    page = loaded_page
    page.locator('button[data-panel="voiceai"]').click()
    panel = page.locator("#panel-voiceai")
    result = panel.locator("#vai-twin-result")
    stress = panel.locator("#vai-twin-stress")
    update = panel.get_by_role("button", name="Update", exact=True)
    load = panel.get_by_role("button", name="Load", exact=True)
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))
    twin = server_url + "/api/v1/voiceai/twin"
    consent = server_url + "/api/v1/privacy/consent"
    headers = {"Authorization": f"Bearer {auth_token}"}
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}

    stress.fill("0.89")
    update.click()
    expect(result).to_contain_text("Biometric consent is required")
    expect(stress).to_have_value("0.5")
    assert twin not in requests
    assert page.request.post(consent, headers=headers, data=grant).ok
    stress.fill("0.89")
    update.click()
    expect(result).to_contain_text("Stress: 89%")
    stress.fill("0.11")
    load.click()
    expect(stress).to_have_value("0.89")
    assert requests.count(twin) == 2
    withdraw = consent + "/withdraw/PUR-BIOMETRIC"
    assert page.request.post(withdraw, headers=headers).ok
    other = page.context.new_page()
    try:
        other.goto(server_url + "/health")
        other.evaluate("""() => {
            const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
            channel.postMessage('PUR-BIOMETRIC');
            channel.close();
        }""")
        expect(result).to_have_text("Biometric consent withdrawn.")
        expect(stress).to_have_value("0.5")
    finally:
        other.close()
    load.click()
    expect(result).to_contain_text("Biometric consent is required")
    expect(stress).to_have_value("0.5")
    assert requests.count(twin) == 2
    assert page.request.post(consent, headers=headers, data=grant).ok
    load.click()
    expect(result).to_have_text("No saved digital twin.")
    assert page.request.post(withdraw, headers=headers).ok


def test_wellness_panel_respects_choice_across_tabs(
    loaded_page: Page, server_url: str, auth_token: str
) -> None:
    """Observe real network traffic, stored values and withdrawal across browser tabs."""
    page = loaded_page
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))
    base = server_url + "/api/v1/wellnessai"
    consent = server_url + "/api/v1/privacy/consent"
    headers = {"Authorization": f"Bearer {auth_token}"}
    choice = {"purpose": "PUR-BIOMETRIC", "granted": True}
    page.locator('button[data-panel="wellnessai"]').click()
    panel = page.locator("#panel-wellnessai")
    value = panel.get_by_label("Value (0-10)")
    metric = panel.get_by_label("Metric", exact=True)
    status = panel.locator("#wa-status")
    dashboard = panel.locator("#wa-dashboard")
    record = panel.get_by_role("button", name="Record", exact=True)
    generate = panel.get_by_role("button", name="Generate", exact=True)
    expect(status).to_contain_text("Biometric consent is required")
    for button in (record, generate):
        metric.select_option("stress")
        value.fill("8")
        button.click()
        expect(value).to_have_value("")
    goals = panel.get_by_label("Goals", exact=True)
    recommend = panel.get_by_role("button", name="Get", exact=True)
    goals.fill("sleep, stress")
    recommend.click()
    expect(goals).to_have_value("")
    assert base + "/recommendations" not in requests
    assert base + "/data/record" not in requests
    assert base + "/insights/daily" not in requests
    assert base + "/dashboard" not in requests

    panel.get_by_role("button", name="Show neutral example").click()
    expect(panel.locator("#wa-predictions")).to_contain_text("neutral inputs")
    panel.get_by_role("button", name="Show burnout example").click()
    expect(panel.locator("#wa-risk")).to_contain_text("without personal indicators")
    assert page.request.post(consent, headers=headers, data=choice).ok
    # Invalid ratings and metrics without a daily rule must stay in the browser.
    checks = server_url + "/api/v1/privacy/processing/check"
    attempted = requests.count(checks)
    value.fill("11")
    record.click()
    generate.click()
    metric.select_option("focus")
    value.fill("8")
    generate.click()
    expect(panel.locator("#wa-insights")).to_contain_text("Choose mood, stress or sleep")
    assert requests.count(checks) == attempted
    assert base + "/insights/daily" not in requests
    assert base + "/data/record" not in requests

    metric.select_option("stress")
    record.click()
    expect(dashboard).to_contain_text("stress: 8")
    generate.click()
    expect(panel.locator("#wa-insights")).to_contain_text("stress you rated")
    goals.fill("focus")
    recommend.click()
    expect(panel.locator("#wa-recommendations")).to_contain_text("% of goals")
    assert requests.count(base + "/data/record") == 1

    other = page.context.new_page()
    try:
        other.goto(server_url + "/health")
        assert other.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok
        other.evaluate("""() => {
            const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
            channel.postMessage('PUR-BIOMETRIC');
            channel.close();
        }""")
        expect(status).to_have_text("Biometric consent withdrawn.")
        for element in (
            dashboard,
            panel.locator("#wa-insights"),
            panel.locator("#wa-recommendations"),
        ):
            expect(element).to_be_empty()
        expect(value).to_have_value("")
        expect(goals).to_have_value("")
    finally:
        other.close()

    assert page.request.post(consent, headers=headers, data=choice).ok
    page.locator('button[data-panel="voiceai"]').click()
    page.locator('button[data-panel="wellnessai"]').click()
    expect(dashboard).to_contain_text("Data points: 0")
    # An API client may withdraw without sending the browser broadcast.
    assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok
    value.fill("4")
    record.click()
    expect(status).to_contain_text("Biometric consent is required")
    expect(dashboard).to_be_empty()
    expect(value).to_have_value("")
    assert requests.count(base + "/data/record") == 1


def test_therapy_panel_respects_choice_across_tabs(
    loaded_page: Page, server_url: str, auth_token: str
) -> None:
    """Verify on the wire that denied drafts stay local and withdrawal clears the page."""
    page = loaded_page
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))
    consent = server_url + "/api/v1/privacy/consent"
    headers = {"Authorization": f"Bearer {auth_token}"}
    choice = {"purpose": "PUR-BIOMETRIC", "granted": True}
    assert page.request.post(consent, headers=headers, data={**choice, "granted": False}).ok
    page.locator('button[data-panel="therapy"]').click()
    panel = page.locator("#panel-therapy")
    status = panel.locator("#th-mood-status")
    summary = panel.locator("#th-mood-summary")
    score = panel.get_by_label("Mood (1-10)")
    record = panel.get_by_role("button", name="Log Mood")
    expect(status).to_contain_text("Biometric consent is required")
    score.fill("8")
    record.click()
    expect(score).to_have_value("5")
    assert not any("/therapy/mood/" in url for url in requests)
    assert page.request.post(consent, headers=headers, data=choice).ok
    score.fill("8")
    record.click()
    expect(summary).to_contain_text("Mood 8.0")
    assert requests.count(server_url + "/api/v1/therapy/mood/entry") == 1
    assert server_url + "/api/v1/therapy/mood/summary?days=7" in requests
    other = page.context.new_page()
    try:
        other.goto(server_url + "/health")
        assert other.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok
        other.evaluate("""() => {
            const channel = new BroadcastChannel('fluctara:privacy-withdrawal');
            channel.postMessage('PUR-BIOMETRIC');
            channel.close();
        }""")
        expect(status).to_have_text("Biometric consent withdrawn.")
        expect(summary).to_be_empty()
        expect(score).to_have_value("5")
    finally:
        other.close()
    assert page.request.post(consent, headers=headers, data=choice).ok
    page.locator('button[data-panel="voiceai"]').click()
    page.locator('button[data-panel="therapy"]').click()
    expect(summary).to_have_text("No entries this week.")
    assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok


def test_monitor_status_recovers_after_network_loss(
    loaded_page: Page, server_url: str, auth_token: str
) -> None:
    """A failed refresh must clear the last account count, including after navigation."""
    page = loaded_page
    nav = page.locator('button[data-panel="monitor"]')
    status = page.locator("#mon-status")
    active = page.locator("#mon-active")
    consent = server_url + "/api/v1/privacy/consent"
    sessions = server_url + "/api/v2/monitor/session"
    headers = {"Authorization": f"Bearer {auth_token}"}
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
    assert page.request.post(consent, headers=headers, data=grant).ok
    try:
        start = page.request.post(
            sessions + "/start", headers=headers, data={"sources": ["manual"]}
        )
        assert start.ok
        nav.click()
        expect(status).to_have_text("Available")
        expect(active).to_have_text("1")
        page.context.set_offline(True)
        try:
            nav.click()
            expect(status).to_have_text("Unavailable")
            expect(active).to_have_text("--")
        finally:
            page.context.set_offline(False)
        stop = f"{sessions}/{start.json()['session_id']}/stop"
        assert page.request.post(stop, headers=headers).ok
        nav.click()
        expect(status).to_have_text("Available")
        expect(active).to_have_text("0")
        other = page.context.new_page()
        try:
            other.goto(server_url + "/health")
            other.evaluate("localStorage.setItem('fluctara_token', 'changed')")
            expect(status).to_have_text("--")
            expect(active).to_have_text("--")
        finally:
            other.evaluate("localStorage.removeItem('fluctara_token')")
            other.close()
        nav.click()
        expect(status).to_have_text("Available")
        page.locator('button[data-panel="dashboard"]').click()
        expect(status).to_have_text("--")
        expect(active).to_have_text("--")
    finally:
        assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok


def test_polar_sync_button_respects_hidden_state(loaded_page: Page, server_url: str) -> None:
    """The shared button style must not expose sync after permission withdrawal."""
    page = loaded_page.context.new_page()
    try:
        page.goto(server_url + "/static/polar.html")
        expect(page.locator("main:not([inert])")).to_be_visible()
        # Isolate the display contract from provider credentials and account state.
        page.locator("#connected").evaluate("section => section.hidden = false")
        sync = page.locator("#sync")
        sync.evaluate("button => button.hidden = false")
        expect(sync).to_be_visible()
        sync.evaluate("button => button.hidden = true")
        expect(sync).to_be_hidden()
        expect(page.get_by_role("button", name="Disconnect Polar")).to_be_visible()
    finally:
        page.close()


def test_manual_monitor_readings_baseline_and_retry(
    loaded_page: Page, server_url: str, auth_token: str
) -> None:
    """Exercise the real session API, including consent denial and a lost stop response."""
    page = loaded_page
    headers = {"Authorization": f"Bearer {auth_token}"}
    consent = server_url + "/api/v1/privacy/consent"
    monitor = server_url + "/api/v2/monitor"
    nav = page.locator('button[data-panel="monitor"]')
    start = page.locator("#mon-start-btn")
    stop = page.locator("#mon-stop-btn")
    notice = page.locator("#mon-message")
    save = page.locator("#mon-calculate")
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
    assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok
    nav.click()
    start.click()
    expect(notice).to_contain_text("Biometric consent is required")
    expect(stop).to_be_hidden()
    assert page.request.post(consent, headers=headers, data=grant).ok
    try:
        start.click()
        expect(stop).to_be_visible()
        expect(page.locator("#mon-active")).to_have_text("1")
        session = monitor + "/session/" + page.locator("#mon-session-id").inner_text()
        state = page.request.get(session + "/state", headers=headers).json()
        assert state["session"]["sources"] == ["manual"]
        assert state["session"]["user_id"] == "test_user"
        expect(save).to_be_disabled()
        page.locator("#mon-hr").fill("19")
        page.locator("#mon-hrv").fill("50")
        page.locator("#mon-submit").click()
        assert (
            page.request.get(session + "/state", headers=headers).json()["session"]["sample_count"]
            == 0
        )
        for index, (rate, sdnn) in enumerate(((70, 50), (76, 40)), 1):
            page.locator("#mon-hr").fill(str(rate))
            page.locator("#mon-hrv").fill(str(sdnn))
            page.locator("#mon-submit").click()
            expect(page.locator("#mon-count")).to_have_text(str(index))
            if index == 1:
                expect(page.locator("#mon-rate")).to_have_text("70")
                expect(page.locator("#mon-sdnn")).to_have_text("50")
        save.click()
        expect(page.locator("#mon-baseline")).to_contain_text("73 bpm, SDNN 45 ms")
        baseline = page.request.get(monitor + "/baseline/me", headers=headers).json()
        assert (baseline["avg_hrv_sdnn"], baseline["avg_heart_rate"], baseline["sample_count"]) == (
            45,
            73,
            2,
        )
        page.locator('button[data-panel="dashboard"]').click()
        expect(page.locator("#mon-session-id")).to_have_text("--")
        expect(page.locator("#mon-sdnn")).to_have_text("--")
        expect(page.locator("#mon-baseline")).to_be_empty()
        nav.click()
        expect(page.locator("#mon-count")).to_have_text("2")
        expect(save).to_be_disabled()
        page.context.set_offline(True)
        try:
            stop.click()
            expect(notice).to_contain_text("Stop not confirmed")
            expect(stop).to_be_enabled()
        finally:
            page.context.set_offline(False)
        stop.click()
        expect(notice).to_have_text("Monitor stopped.")
        expect(page.locator("#mon-active")).to_have_text("0")
        expect(start).to_be_visible()
        expect(page.locator("#mon-live")).to_be_hidden()
        done = page.request.get(session + "/state", headers=headers).json()["session"]
        assert done["state"] == "completed" and done["sample_count"] == 2
        assert page.request.post(session + "/stop", headers=headers).json() == done
    finally:
        assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok


def test_manual_monitor_withdrawal_and_account_change(
    loaded_page: Page, server_url: str, auth_token: str
) -> None:
    """Discard private fields when the server removes a session or this tab changes account."""
    page = loaded_page
    headers = {"Authorization": f"Bearer {auth_token}"}
    consent = server_url + "/api/v1/privacy/consent"
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
    nav = page.locator('button[data-panel="monitor"]')
    start = page.locator("#mon-start-btn")
    stop = page.locator("#mon-stop-btn")
    hr = page.locator("#mon-hr")
    nav.click()
    try:
        assert page.request.post(consent, headers=headers, data=grant).ok
        start.click()
        hr.fill("78")
        page.locator("#mon-hrv").fill("42")
        page.locator("#mon-submit").click()
        expect(page.locator("#mon-rate")).to_have_text("78")
        hr.fill("80")
        assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok
        expect(page.locator("#mon-message")).to_have_text(
            "Session no longer available.", timeout=120_000
        )
        expect(page.locator("#mon-rate")).to_have_text("--")
        expect(hr).to_have_value("")
        expect(stop).to_be_hidden()
        assert page.request.post(consent, headers=headers, data=grant).ok
        start.click()
        expect(stop).to_be_visible()
        page.locator('button[data-panel="dashboard"]').click()
        page.evaluate("localStorage.setItem('fluctara_token', 'changed')")
        nav.click()
        expect(start).to_be_visible()
        expect(page.locator("#mon-session-id")).to_have_text("--")
        expect(stop).to_be_hidden()
    finally:
        page.evaluate("localStorage.removeItem('fluctara_token')")
        assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC", headers=headers).ok
        page.locator('button[data-panel="dashboard"]').click()
