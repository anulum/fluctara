# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Playwright Panel Smoke Tests
"""Browser checks for every panel and for dashboard controls under the served policy.

Starts the Fluctara server on a free port, loads index.html in
headless Chromium, clicks each panel nav item, and verifies the
panel section becomes visible without JS errors.

**Caveats:**
- Panel navigation checks rendering. The twin, therapy and wellness tests also exercise consent.
- Navigation alone allows an empty database. The devices tests use a private server,
  check the actual responses and keep physical hardware disabled.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from tests.e2e import (
    panel_account_actions,
    panel_audio_actions,
    panel_record_actions,
    panel_session_actions,
    panel_text_actions,
)

# Hermetic optional-extra guard: without the e2e extra the whole module skips
# at collection instead of erroring. Browsers come from playwright's default
# cache (~/.cache/ms-playwright) or an externally-set PLAYWRIGHT_BROWSERS_PATH.
pytest.importorskip("playwright.sync_api", reason="e2e extra (playwright) not installed")

from playwright.sync_api import Page, expect  # noqa: E402

_DASHBOARD_STATE = pytest.StashKey[Path]()
_SHARED_SECRET = "e2e-test-secret-not-for-production"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def panel_state(server_url: str, request: pytest.FixtureRequest) -> Path:
    """Read the directory allocated by this module's running dashboard server."""
    directory = request.node.stash[_DASHBOARD_STATE]
    assert isinstance(directory, Path)
    return directory


@pytest.fixture(scope="module")
def server_url(
    tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest
) -> Generator[str]:
    """Serve the normal dashboard with its default wait for an audio render."""
    # Three other qualifications import this fixture without any local fixtures.
    state = tmp_path_factory.mktemp("dashboard")
    request.node.stash[_DASHBOARD_STATE] = state
    yield from _serve_dashboard(state, queued=False)


@pytest.fixture(scope="class")
def queued_server_url(tmp_path_factory: pytest.TempPathFactory) -> Generator[str]:
    """Use separate local stores for the immediate admission configuration."""
    yield from _serve_dashboard(tmp_path_factory.mktemp("queued"), queued=True)


def _serve_dashboard(state: Path, *, queued: bool) -> Generator[str]:
    """Keep both real server modes subject to the same policy and request limits."""
    from fluctara.db.engine import sqlite_url_for_path
    from tests.e2e.disposable_runtime import isolate_runtime_environment

    port = _free_port()
    env = os.environ.copy()
    isolate_runtime_environment(
        env,
        {
            "FLUCTARA_AUTH_SECRET": _SHARED_SECRET,
            "FLUCTARA_LOCAL_HARDWARE_ENABLED": "0",
            "FLUCTARA_CORS_ORIGINS": f"http://127.0.0.1:{port}",
            "FLUCTARA_ENTERPRISE_USERS": "panel_device_entitled",
            "FLUCTARA_OPERATOR_USERS": "panel_operator",
            "FLUCTARA_DB_URL": sqlite_url_for_path(state / "runtime.db"),
            "FLUCTARA_AUTH_DB_PATH": str(state / "auth.db"),
            "FLUCTARA_RIGHTS_DB_PATH": str(state / "rights.db"),
            "FLUCTARA_BILLING_DB_PATH": str(state / "billing.db"),
            "FLUCTARA_MAIL_DB_PATH": str(state / "mail.db"),
            "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(32),
        },
    )
    # Exercise both supported counter stores. The ordinary dashboard serves one
    # worker with in-process counters. Queued operations also use the shared WAL.
    if queued:
        env["FLUCTARA_AUDIO_RENDER_WAIT_SECONDS"] = "0"
        env["FLUCTARA_SHARED_COUNTERS_DB_PATH"] = str(state / "counters.db")
    # Server logs go to a FILE, never a PIPE: the access log writes a line per
    # request, the browser's first-load storm produces enough of them to fill
    # an undrained 64 KiB pipe buffer, and a blocked write() then freezes the
    # server's event loop — every later request hangs (observed as goto
    # timeouts while curl probes wedged too).
    log_file = state / "uvicorn.log"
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


# Every panel in the sidebar must open.
PANELS = [
    "dashboard",
    "orchestrator",
    "audio",
    "entrainment",
    "cymatics",
    "immersive",
    "evs",
    "scpn",
    "ssgf",
    "protocols",
    "expansion",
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
    "researchcollab",
    "voicecmd",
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
    nav_btn.click()
    panel = loaded_page.locator(f"#panel-{panel_id}")
    expect(panel).to_be_visible(timeout=120_000)
    original = loaded_page.viewport_size
    assert original is not None
    try:
        for width in (320, 390, 768, 769, 1360):
            loaded_page.set_viewport_size({"width": width, "height": 840})
            expect(panel).to_be_visible()
            problems = panel.evaluate(
                """async panel => {
                    await new Promise(requestAnimationFrame);
                    await new Promise(requestAnimationFrame);
                    const main = panel.closest('.main-content');
                    const area = main.getBoundingClientRect();
                    const errors = [];
                    if (main.scrollWidth > main.clientWidth) errors.push('panel overflow');
                    if (document.documentElement.scrollWidth > innerWidth) {
                        errors.push('document overflow');
                    }
                    const selector = 'button, a.btn, input, select, textarea';
                    const seen = [];
                    for (const el of panel.querySelectorAll(selector)) {
                        const box = el.getBoundingClientRect();
                        if (!el.getClientRects().length) continue;
                        const id = el.id || el.dataset.action || el.tagName;
                        if (box.width < 24 || box.height < 24) errors.push([id, 'small']);
                        if (!el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')
                            && !el.labels?.length
                            && !(el.matches('button, a') && el.innerText.trim())
                        ) errors.push([id, 'unlabelled']);
                        if (!el.closest('.table-wrap, [style*="overflow-x"]')
                            && (box.right > area.right + 1 || box.left < area.left - 1)
                        ) errors.push([id, 'offscreen']);
                        for (const [other, label] of seen) {
                            const dx = Math.min(box.right, other.right)
                                - Math.max(box.left, other.left);
                            const dy = Math.min(box.bottom, other.bottom)
                                - Math.max(box.top, other.top);
                            if (dx > 1 && dy > 1) errors.push([id, 'overlap', label]);
                        }
                        seen.push([box, id]);
                    }
                    return errors;
                }"""
            )
            assert not problems, (panel_id, width, problems)
    finally:
        loaded_page.set_viewport_size(original)
    _check_button_listeners(loaded_page)


def _check_button_listeners(page: Page) -> None:
    """Read actual registrations in Chromium, including disabled and hidden controls.

    A submit button uses its form's listener. Inspecting the registrations allows
    us to include destructive actions without running them on every page visit.
    """
    session = page.context.new_cdp_session(page)
    try:
        observation = session.send(
            "Runtime.evaluate",
            {
                "includeCommandLineAPI": True,
                "returnByValue": True,
                "expression": """
                    (() => {
                        const problems = [];
                        const buttons = document.querySelectorAll('button');
                        for (const button of buttons) {
                            const submit = button.type === 'submit' && button.form;
                            const handlers = getEventListeners(submit || button);
                            const count = (submit ? handlers.submit : handlers.click)?.length || 0;
                            if (count !== 1) {
                                problems.push([
                                    button.closest('.panel')?.id || 'navigation',
                                    button.id || button.textContent.trim(), count,
                                ]);
                            }
                        }
                        return {total: buttons.length, problems};
                    })()
                """,
            },
        )
    finally:
        session.detach()
    assert "exceptionDetails" not in observation
    result = observation["result"]["value"]
    assert result["total"] >= 185
    assert result["problems"] == []
    handlers = page.evaluate(
        """() => Array.from(document.querySelectorAll('*')).flatMap(el =>
            el.getAttributeNames().filter(name => /^on[a-z]+$/i.test(name)))"""
    )
    assert handlers == []


@pytest.fixture
def panel_account() -> str:
    """Allocate an ordinary account in the test database for each browser scenario."""
    return secrets.token_hex(8)


@pytest.fixture
def fresh_panel_page(loaded_page: Page) -> Generator[Page]:
    """Give each dashboard scenario its own context, including the unauthenticated copy."""
    browser = loaded_page.context.browser
    assert browser is not None
    page = browser.new_page()
    page.set_default_timeout(60_000)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(error.name or "PageError"))
    # Check all requests, even work that finishes after its panel has been left.
    page.on(
        "response",
        lambda r: errors.append(f"HTTP {r.status}") if r.status in (429, 500) else None,
    )
    page.on(
        "console",
        lambda message: (
            errors.append("Content Security Policy")
            if "content security policy" in message.text.lower()
            else None
        ),
    )
    try:
        yield page
        assert errors == []
    finally:
        page.close()


@pytest.fixture
def signed_browser(fresh_panel_page: Page, server_url: str, panel_account: str) -> Page:
    """Use one isolated account on the same local origin for API calls and WebSockets."""
    return _sign_in(fresh_panel_page, server_url, panel_account)


def _sign_in(page: Page, server_url: str, panel_account: str) -> Page:
    """Attach the disposable identity only to this scenario's browser context."""
    from fluctara.platform.auth import ACCESS_COOKIE, create_token

    token = create_token(panel_account, _SHARED_SECRET)
    page.context.set_extra_http_headers({"Authorization": f"Bearer {token}"})
    page.context.add_cookies(
        [{"name": ACCESS_COOKIE, "value": token, "url": server_url, "httpOnly": True}]
    )
    return page


def _open_panel(page: Page, server_url: str) -> Page:
    """Navigate and verify the enforced policy before testing any controls."""
    response = page.goto(server_url, timeout=120_000)
    assert response is not None and response.ok
    directives = response.headers["content-security-policy"].split(";")
    scripts = [d.strip() for d in directives if d.strip().startswith("script-src")]
    assert scripts == ["script-src 'self'"]
    expect(page.locator("#panel-dashboard.active")).to_be_visible(timeout=120_000)
    return page


@pytest.fixture
def panel_page(signed_browser: Page, server_url: str) -> Page:
    """Open the dashboard on the isolated application server."""
    return _open_panel(signed_browser, server_url)


@pytest.fixture
def static_dashboard(fresh_panel_page: Page, tmp_path: Path) -> Generator[Page]:
    """Serve the packaged static distribution separately, with no credentials or backend."""
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    page = fresh_panel_page
    static = Path(__file__).resolve().parents[2] / "src" / "fluctara" / "static"
    (tmp_path / "static").symlink_to(static, target_is_directory=True)
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            response = page.goto(f"http://127.0.0.1:{server.server_port}/static/index.html")
            assert response is not None and response.ok
            expect(page.locator("#panel-dashboard.active")).to_be_visible()
            yield page
        finally:
            server.shutdown()
            thread.join(timeout=30)
            assert not thread.is_alive()


def test_static_dashboard_local_audio(static_dashboard: Page) -> None:
    """A standalone copy can synthesise both carriers without a server operation."""
    panel_audio_actions.local_synthesis(static_dashboard)
    _check_button_listeners(static_dashboard)


def test_static_dashboard_voice_failure(static_dashboard: Page) -> None:
    """A standalone copy cannot confirm a history write and must show no readings."""
    page = static_dashboard
    page.get_by_role("button", name="Voice & AI", exact=True).click()
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response("**/voiceai/voice/*") as refused:
        page.get_by_role("button", name="Run voice demo").click()
    assert refused.value.status == 501
    expect(page.locator("#vai-biomarkers")).to_contain_text("Could not confirm")
    expect(page.locator("#vai-biomarkers .metric-card")).to_have_count(0)
    _check_button_listeners(page)


class TestPanelQueuedAudio:
    """A queued receipt has different completion and retry paths from an immediate WAV."""

    @pytest.mark.parametrize(
        "exercise",
        [panel_audio_actions.lost_render_reply, panel_audio_actions.released_operation],
    )
    def test_panel_queued_audio(
        self,
        fresh_panel_page: Page,
        queued_server_url: str,
        panel_account: str,
        exercise: Callable[[Page], None],
    ) -> None:
        """Run the browser client against a worker that immediately acknowledges jobs."""
        page = _sign_in(fresh_panel_page, queued_server_url, panel_account)
        exercise(_open_panel(page, queued_server_url))
        _check_button_listeners(page)


def test_panel_audio_sign_out(panel_page: Page, panel_account: str) -> None:
    """A delayed WAV cannot be offered after sign-out."""
    from fluctara.platform.auth import create_token

    panel_audio_actions.sign_out_during_render(
        panel_page, create_token(panel_account, _SHARED_SECRET)
    )


def test_panel_notification_text(panel_page: Page, server_url: str) -> None:
    """Show in-app alerts with the palette for an urgent or unrecognised priority."""
    panel_text_actions.notification_priority(panel_page, server_url)


def test_panel_coach_text(panel_page: Page) -> None:
    """The page shows each sent message verbatim beside the server reply."""
    panel_text_actions.coach_conversation(panel_page)


def test_panel_scripted_text(panel_page: Page) -> None:
    """A scripted conversation keeps the person's words and the template distinct."""
    panel_text_actions.scripted_conversation(panel_page)


def test_atlas_template_text(signed_browser: Page, server_url: str) -> None:
    """Read all fields of a saved template by keyboard, then clear the selection."""
    panel_text_actions.atlas_template(signed_browser, server_url)


def test_panel_study_text(panel_page: Page, server_url: str) -> None:
    """The signed-in account sees its own draft with the original study labels."""
    panel_text_actions.study_card(panel_page, server_url)


@pytest.mark.parametrize("panel_account", ["panel_operator"])
def test_panel_agreement_text(panel_page: Page) -> None:
    """Show a draft agreement after it is saved by an operator."""
    panel_text_actions.agreement_card(panel_page)


def test_panel_validation_text(panel_page: Page) -> None:
    """Render the persisted study fields returned by the API."""
    panel_text_actions.validation_draft(panel_page)


def test_panel_xr_labels(panel_page: Page) -> None:
    """Display exactly the environment names and the state returned for the new session."""
    panel_text_actions.xr_session(panel_page)


def test_panel_reference_text(panel_page: Page, server_url: str) -> None:
    """Display the reference material and the trial as distinct records."""
    panel_text_actions.certification_reference(panel_page, server_url)


@pytest.mark.parametrize("panel_account", ["panel_device_entitled"])
def test_panel_phase_svg(panel_page: Page) -> None:
    """Display the native simulation or the reason it cannot start."""
    panel_text_actions.phase_ring(panel_page)


@pytest.mark.parametrize("panel_account", ["panel_device_entitled"])
def test_panel_analytics_text(panel_page: Page, server_url: str) -> None:
    """Check labels and trends with two real saved session durations."""
    panel_text_actions.analytics_labels(panel_page, server_url)


def test_panel_phase_membership_message(panel_page: Page) -> None:
    """Keep the membership explanation visible when the connection closes."""
    panel_text_actions.phase_membership_message(panel_page)


def test_served_panel_controls(panel_page: Page) -> None:
    """All initial controls work under the application policy, as do later list entries."""
    page = panel_page
    assert page.locator("button[data-action]").count() >= 95
    _check_button_listeners(page)
    nav = page.get_by_role("navigation", name="Application panels")
    expect(nav.get_by_role("button")).to_have_count(len(PANELS))
    for name in ("Breath Pacer", "Audio Generator", "SSGF Geometry", "Voice Commands"):
        nav.get_by_role("button", name=name, exact=True).click()
    choices = page.locator("#vc-suggestions").get_by_role("button")
    expect(choices.first).to_be_visible(timeout=60_000)
    text = choices.first.inner_text()
    choices.first.press("Space")
    expect(page.locator("#vc-input")).to_have_value(text)
    expect(choices.first).to_be_focused()
    assert choices.evaluate_all("""([active, ...rest]) => {
        const box = active.getBoundingClientRect();
        const style = getComputedStyle(active);
        const edge = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
        return active.matches(':focus-visible') && edge > 0 && rest.length > 0
            && rest.every(other => {
                const peer = other.getBoundingClientRect();
                return Math.max(peer.left - box.right, box.left - peer.right,
                    peer.top - box.bottom, box.top - peer.bottom) > edge;
            });
    }""")
    nav.get_by_role("button", name="Audio Generator", exact=True).click()
    page.get_by_role("button", name="Noise", exact=True).press("Enter")
    expect(page.locator("#audio-noise")).to_be_visible()
    nav.get_by_role("button", name="SSGF Geometry", exact=True).click()
    _check_button_listeners(page)


@pytest.mark.parametrize(
    "exercise",
    [
        panel_session_actions.orchestrator_start_and_abort,
        panel_session_actions.pacer_selection_and_stream,
        panel_session_actions.blueprint_controls,
        panel_session_actions.entrainment_transport,
        panel_audio_actions.audio_downloads,
        panel_audio_actions.pause_resume_download,
        panel_audio_actions.protocol_choices_and_wav,
        panel_session_actions.expansion_selection,
        panel_session_actions.orchestrator_withdrawal,
        panel_session_actions.pacer_offline_recovery,
        panel_session_actions.pacer_external_stop,
        panel_session_actions.session_navigation,
        panel_session_actions.session_reconnections,
        panel_session_actions.interrupted_catalogue,
        panel_audio_actions.audio_navigation,
        panel_audio_actions.concurrent_downloads,
        panel_audio_actions.protocol_navigation,
    ],
)
def test_panel_session_actions(panel_page: Page, exercise: Callable[[Page], None]) -> None:
    """Run one session operation and check listener ownership after the DOM changes."""
    exercise(panel_page)
    _check_button_listeners(panel_page)


@pytest.mark.parametrize(
    "exercise",
    [
        panel_record_actions.channel_records_and_message_text,
        panel_record_actions.session_record_buttons,
        panel_record_actions.mobile_and_optical_records,
        panel_record_actions.device_switch,
        panel_record_actions.expansion_navigation,
        panel_account_actions.tenant_selection,
        panel_account_actions.notification_actions,
        panel_account_actions.in_app_score_alerts,
        panel_account_actions.marketplace_records,
        panel_account_actions.marketplace_reentry,
        panel_record_actions.content_list_and_voice_text,
        panel_record_actions.biometric_and_voice_controls,
    ],
)
def test_panel_record_actions(panel_page: Page, exercise: Callable[[Page], None]) -> None:
    """Run one record operation and check listener ownership after the DOM changes."""
    exercise(panel_page)
    _check_button_listeners(panel_page)


def test_panel_community_joins(panel_page: Page, loaded_page: Page) -> None:
    """Join a separate local host through the real community list."""
    panel_record_actions.community_joins(panel_page, loaded_page)
    _check_button_listeners(panel_page)


def test_panel_tenant_history(panel_page: Page, panel_state: Path, panel_account: str) -> None:
    """Exercise public tenant metadata and two concurrent reads in the served dashboard."""
    panel_account_actions.stored_tenant_cards(panel_page, panel_state / "runtime.db", panel_account)
    _check_button_listeners(panel_page)


def test_panel_legacy_wearable(panel_page: Page, panel_state: Path, panel_account: str) -> None:
    """Disconnect an existing legacy row and recheck all remaining controls."""
    panel_record_actions.legacy_wearable(panel_page, panel_state / "runtime.db", panel_account)
    _check_button_listeners(panel_page)


@pytest.mark.parametrize("panel_account", ["panel_device_entitled"])
def test_panel_geometry_session(panel_page: Page) -> None:
    """The registered geometry handlers work on the entitled local test account."""
    panel_session_actions.geometry_session(panel_page)
    _check_button_listeners(panel_page)


@pytest.mark.parametrize("panel_account", ["panel_operator"])
def test_panel_federated_round(panel_page: Page) -> None:
    """Exercise real operator routes and the privacy statement for the selected experiment."""
    panel_account_actions.federated_round(panel_page)
    _check_button_listeners(panel_page)


def test_panel_federated_permissions(panel_page: Page) -> None:
    """An ordinary signed-in account never gets operator controls."""
    with panel_page.expect_response("**/federated/experiments") as restricted:
        panel_page.get_by_role("button", name="Federated ML", exact=True).click()
    assert restricted.value.status == 403
    expect(panel_page.locator("#fl-experiments")).to_have_text("Operator access required.")
    expect(panel_page.locator("#fl-experiments button")).to_have_count(0)
    expect(panel_page.locator("#fl-create")).to_be_hidden()


def test_panel_guest_prompt(fresh_panel_page: Page, server_url: str) -> None:
    """Multiple account reads can expire together. Preserve one accessible sign-in prompt."""
    page = fresh_panel_page
    with page.expect_response("**/api/v1/devices/status") as status:
        page.goto(server_url, timeout=120_000)
    assert status.value.status == 401
    profile = page.locator("#panel-auth.active")
    expect(profile.get_by_label("Email")).to_be_visible()
    notices = page.locator("#panel-notices")
    expect(notices).to_have_attribute("aria-live", "polite")
    prompt = notices.get_by_text("Sign in to continue.", exact=True)
    expect(prompt).to_have_count(1)
    writes: list[str] = []
    page.on("request", lambda req: writes.append(req.url) if req.method == "POST" else None)
    email = profile.get_by_label("Email")
    password = profile.get_by_label("Password")
    login = profile.get_by_role("button", name="Login", exact=True)
    login.press("Enter")
    expect(email).to_be_focused()
    email.fill("missing-domain")
    profile.get_by_role("button", name="Register", exact=True).click()
    expect(email).to_be_focused()
    email.fill("panel@example.invalid")
    login.click()
    expect(password).to_be_focused()
    expect(prompt).to_have_count(0, timeout=10_000)
    assert not writes
    _check_button_listeners(page)


def test_panel_sign_out_ends_session_and_handles_offline_retry(
    fresh_panel_page: Page, server_url: str, panel_state: Path
) -> None:
    """Logout clears local details even offline and ends the cookie session on confirmation."""
    from contextlib import closing

    from fluctara.platform.store import UserStore

    page = fresh_panel_page
    email = f"profile-{secrets.token_hex(8)}@example.org"
    phrase = secrets.token_urlsafe(30)
    with closing(UserStore(panel_state / "auth.db")) as users:
        users.create_user(email, "Dashboard Example", phrase, email_verified=True)
    with page.expect_response("**/api/v1/devices/status") as guest:
        page.goto(server_url)
    assert guest.value.status == 401
    profile = page.locator("#panel-auth.active")
    login = profile.get_by_role("button", name="Login", exact=True)
    logout = profile.get_by_role("button", name="Logout", exact=True)
    retry = profile.get_by_role("button", name="Retry sign-out")
    for offline in (False, True):
        profile.get_by_label("Email").fill(email)
        profile.get_by_label("Password").fill(phrase)
        login.press("Enter")
        expect(profile.locator("#auth-profile-name")).to_have_text("Dashboard Example")
        expect(profile.locator("#auth-profile-email")).to_have_text(email)
        assert page.request.get(server_url + "/api/v1/auth/me").status == 200
        if offline:
            page.context.set_offline(True)
        try:
            logout.press("Enter")
            expect(login).to_be_visible()
            assert page.evaluate("localStorage.getItem('fluctara_token') === null")
            expect(profile.get_by_label("Email")).to_have_value("")
            assert profile.get_by_label("Password").evaluate("input => !input.value")
            expect(profile.locator("#auth-profile-name")).to_be_empty()
            expect(profile.locator("#auth-profile-email")).to_be_empty()
            if offline:
                expect(profile.get_by_role("alert")).to_contain_text("Sign-out not confirmed")
                expect(retry).to_be_visible()
        finally:
            if offline:
                page.context.set_offline(False)
        if offline:
            with page.expect_response("**/api/v1/auth/logout") as response:
                retry.press("Enter")
            assert response.value.request.method == "POST"
            assert response.value.status == 200
        expect(retry).to_have_count(0)
        assert page.request.get(server_url + "/api/v1/auth/me").status == 401


def test_panel_missing_script_is_isolated(signed_browser: Page, server_url: str) -> None:
    """A network failure loading one controller leaves unrelated actions available."""
    page = signed_browser
    page.route("**/js/panels/audio.js*", lambda route: route.abort())
    page.route("**/js/panels/marketplace.js*", lambda route: route.abort())
    _open_panel(page, server_url)
    expect(page.locator("#audio-binaural button[data-action]")).to_be_disabled()
    expect(page.locator("#panel-audio .sub-tab").first).to_be_disabled()
    expect(page.locator("#panel-marketplace button[data-action]")).to_be_disabled()
    page.get_by_role("button", name="Voice Commands", exact=True).click()
    suggestion = page.locator("#vc-suggestions button").first
    suggestion.click()
    expect(page.locator("#vc-input")).to_have_value(suggestion.inner_text())


def test_devices_from_a_narrow_first_load(loaded_page: Page, server_url: str) -> None:
    """Open the real device list from a phone and keep the selection across a resize."""
    page = loaded_page.context.new_page()
    try:
        page.set_viewport_size({"width": 320, "height": 640})
        page.goto(server_url + "/", timeout=120_000)
        menu = page.get_by_role("button", name="Panels", exact=True)
        nav = page.get_by_role("navigation", name="Application panels")
        home = nav.get_by_role("button", name="Dashboard", exact=True)
        devices = nav.get_by_role("button", name="Devices", exact=True)
        panel = page.locator("#panel-devices")
        expect(menu).to_have_attribute("aria-expanded", "false")
        expect(nav).to_be_hidden()
        menu.press("Enter")
        expect(menu).to_have_attribute("aria-expanded", "true")
        page.keyboard.press("Tab")
        expect(home).to_be_focused()
        page.keyboard.press("Escape")
        expect(menu).to_be_focused()
        expect(nav).to_be_hidden()

        menu.press("Enter")
        with page.expect_response("**/api/v1/devices/catalog", timeout=120_000) as response:
            devices.press("Enter")
        assert response.value.ok
        expect(menu).to_have_attribute("aria-expanded", "false")
        expect(panel.get_by_role("heading", name="Devices", exact=True)).to_be_focused()
        search = panel.get_by_role("searchbox", name="Search devices or board IDs")
        search.fill("board 47")
        count = panel.locator("#dev-count")
        expect(count).to_have_text("1 device · 1 board layout", timeout=120_000)
        search.fill("#67")
        expect(count).to_have_text("0 devices · 1 board layout")
        search.fill("Polar H10")
        expect(count).to_have_text("1 device · 0 board layouts")
        card = panel.locator('[data-type="polar_h10"]')
        expect(card).to_be_visible(timeout=120_000)
        card.locator("summary").press("Enter")
        for width in (320, 390, 768):
            page.set_viewport_size({"width": width, "height": 740})
            expect(menu).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth") <= width
            assert panel.evaluate("p => p.scrollWidth - p.clientWidth") <= 1
            expect(card.locator("details a").first).to_be_visible()

        menu.click()
        expect(devices).to_have_attribute("aria-current", "true")
        expect(panel).to_be_hidden()
        page.set_viewport_size({"width": 769, "height": 740})
        expect(menu).to_be_hidden()
        expect(page.locator("#panel-menu")).to_have_attribute("aria-expanded", "false")
        expect(devices).to_be_visible()
        expect(panel).to_be_visible()
        expect(search).to_have_value("Polar H10")
        page.set_viewport_size({"width": 390, "height": 740})
        expect(nav).to_be_hidden()
        expect(card.locator("details a").first).to_be_visible()
        menu.click()
        home.click()
        expect(page.locator("#panel-dashboard")).to_be_visible()
        expect(panel).to_be_hidden()
        expect(panel.locator("#dev-catalog")).to_be_empty()
    finally:
        page.close()


def test_device_status_started_before_sign_in_keeps_the_new_account(
    loaded_page: Page, server_url: str, auth_token: str
) -> None:
    """An anonymous status request must not sign out someone who just signed in."""
    browser = loaded_page.context.browser
    assert browser is not None
    tab = browser.new_page()
    try:
        tab.goto(server_url + "/", timeout=120_000)
        tab.wait_for_function("() => typeof window.api?.get === 'function'")
        result = tab.evaluate(
            """async token => {
                const path = '/api/v1/devices/status';
                const pending = api.get(path).then(
                    () => false, error => error.message.startsWith('401:')
                );
                localStorage.setItem('fluctara_token', token);
                if (!await pending) return 'missing refusal';
                if (localStorage.getItem('fluctara_token') !== token) return 'forgot sign-in';
                const status = await api.get(path);
                return status.connections ? 'signed in' : 'missing status';
            }""",
            auth_token,
        )
        assert result == "signed in"
    finally:
        tab.close()


def test_device_catalogue_respects_access_and_recording_paths(loaded_page: Page) -> None:
    """Read real catalogue keys, discover without opening hardware and follow file-only IDs."""
    page = loaded_page
    nav = page.locator('button[data-panel="devices"]')
    with page.expect_response("**/api/v1/devices/catalog", timeout=120_000) as requested:
        nav.click()
    assert requested.value.ok
    payload = requested.value.json()
    panel = page.locator("#panel-devices")
    entries = payload["devices"]
    cards = panel.locator("#dev-catalog [data-type]")
    expect(cards).to_have_count(len(entries), timeout=120_000)
    rendered = cards.evaluate_all(
        """cards => cards.map(card => ({
            key: card.dataset.type, title: card.querySelector('h3').textContent,
            actions: [...card.querySelectorAll('button')].map(button => button.textContent),
            text: card.textContent,
            sources: Object.fromEntries([...card.querySelectorAll('details a')].map(link =>
                [link.textContent, link.getAttribute('href')])),
            inline: card.querySelectorAll('[onclick]').length
        }))"""
    )
    assert [row["key"] for row in rendered] == [entry["device_type"] for entry in entries]
    guide = payload["reference"]
    profiles = {kind: item for item in guide["profiles"] for kind in item["devices"]}
    statuses = {
        "simulated_unqualified": "Simulation",
        "adapter_implemented_unqualified": "Adapter available · hardware unverified",
        "operator_access_required": "Operator access required",
        "not_integrated": "Not integrated",
    }
    for row, entry in zip(rendered, entries, strict=True):
        assert row["title"] == entry["display_name"]
        assert row["inline"] == 0
        assert statuses[entry["integration"]] in row["text"]
        profile = profiles[entry["device_type"]]
        assert row["sources"] == profile["sources"]
        for field in ("protocol", "account", "terms", "availability", "regions"):
            assert profile[field] in row["text"]
        if entry["device_type"] in {"synthetic_hr", "synthetic_eeg"}:
            assert row["actions"] == ["Start simulation"]
        elif entry["server_connectable"]:
            assert row["actions"] == ["Find discovered devices"]
        else:
            assert row["actions"] == []

    expect(panel.locator("#dev-reviewed")).to_contain_text(guide["checked_on"])
    formats = panel.locator("#dev-layouts li").all_text_contents()
    for board, text in zip(guide["brainflow"]["boards"], formats, strict=True):
        if board["local_adapter"]:
            expected = "Local adapter and file replay"
        elif board["file_replay"]:
            expected = "File replay only"
        else:
            expected = "No local adapter or file replay"
        assert text == f"ID {board['board_id']} · {board['display_name']} · {expected}"
    for key, route in {
        "polar_h10": "polar",
        "polar_verity": "polar",
        "fitbit": "google-health",
        "withings": "withings",
        "whoop_band": "whoop",
        "oura_ring": "oura",
    }.items():
        link = panel.locator(f'[data-type="{key}"] a[href^="/static/"]')
        expect(link).to_have_attribute("href", f"/static/{route}.html")
        assert page.request.get(link.evaluate("a => a.href"), timeout=120_000).ok
    search = panel.get_by_role("searchbox", name="Search devices or board IDs")
    visible = panel.locator("#dev-catalog [data-type]:visible")
    search.fill("Polar H10")
    expect(visible).to_have_count(1)
    expect(visible).to_have_attribute("data-type", "polar_h10")
    search.fill("board 47")
    expect(visible).to_have_count(1)
    expect(visible).to_have_attribute("data-type", "emotibit")
    expect(visible).to_contain_text("File replay only")
    visible.locator("summary").press("Enter")
    profile = profiles["emotibit"]
    for key in ("protocol", "account", "terms", "availability", "regions"):
        expect(visible.locator("details")).to_contain_text(profile[key])
    for name, url in profile["sources"].items():
        link = visible.get_by_role("link", name=name, exact=True)
        expect(link).to_have_attribute("href", url)
        expect(link).to_have_attribute("rel", "noreferrer")
    original = page.viewport_size
    assert original is not None
    try:
        for width in (320, 390, 768, 981, 1360):
            page.set_viewport_size({"width": width, "height": 844})
            assert panel.evaluate("p => p.scrollWidth - p.clientWidth") <= 1, width
    finally:
        page.set_viewport_size(original)
    search.fill("#67")
    expect(visible).to_have_count(0)
    panel.locator("#dev-recordings > summary").click()
    expect(panel.locator("#dev-layouts li:visible")).to_have_count(1)
    expect(panel.locator("#dev-layouts li:visible")).to_contain_text("MuseAthena")
    expect(panel.locator("#dev-layouts li:visible")).to_contain_text("File replay only")
    search.fill("Muse S")
    with page.expect_response("**/api/v1/capabilities/devices", timeout=120_000) as checked:
        panel.locator('[data-type="muse_s"] button').click()
    assert checked.value.ok
    assert checked.value.json() == []
    expect(panel.locator('[data-type="muse_s"]')).to_contain_text("No matching device")
    expect(panel.get_by_role("button", name="Connect device")).to_have_count(0)
    page.locator('button[data-panel="hardwarev2"]').click()
    settings = page.get_by_role("link", name="Settings → Integrations", exact=True)
    expect(settings).to_have_attribute("href", "/static/settings.html#integrations")
    response = page.request.get(settings.evaluate("a => a.href"), timeout=120_000)
    assert response.ok
    assert 'id="integrations"' in response.text()
    page.locator('button[data-panel="dashboard"]').click()


@pytest.mark.parametrize(
    ("user", "status", "code", "notice"),
    [
        ("panel_device_free", 402, "membership_required", "Check your plan"),
        ("panel_device_entitled", 403, "privacy_choice_required", "Check your privacy choices"),
    ],
)
def test_device_discovery_keeps_approval_with_the_selected_source(
    loaded_page: Page, server_url: str, user: str, status: int, code: str, notice: str
) -> None:
    """Choose real descriptors in the UI. Neither test account can start a physical driver."""
    from fluctara.platform.auth import create_token

    browser = loaded_page.context.browser
    assert browser is not None
    token = create_token(user, _SHARED_SECRET)
    page = browser.new_page(extra_http_headers={"Authorization": f"Bearer {token}"})
    try:
        fixtures = Path(__file__).parents[1] / "fixtures"
        fixture = fixtures / "capability_descriptor_v1_examples.json"
        unknown = json.loads(fixture.read_text(encoding="utf-8"))["unknown"]
        for number in (1, 2):
            key = f"panel_usb_{number}"
            descriptor = {
                **unknown,
                "descriptor_id": key,
                "identity": {
                    **unknown["identity"],
                    "runtime_device_id": key,
                    "model_name": f"USB board {number}",
                    "catalogue_type": "openbci_cyton",
                },
            }
            registered = page.request.post(
                server_url + "/api/v1/capabilities/devices", data=descriptor
            )
            assert registered.status == 200
        page.goto(server_url + "/", timeout=120_000)
        page.locator('button[data-panel="devices"]').click()
        panel = page.locator("#panel-devices")
        panel.get_by_role("searchbox").fill("board 0")
        card = panel.locator('[data-type="openbci_cyton"]')
        card.get_by_role("button", name="Find discovered devices").press("Enter")
        selector = card.get_by_label("Discovered device")
        expect(selector).to_be_focused()
        expect(selector.locator("option")).to_have_count(2)
        port = card.get_by_label("Server serial port")
        approve = card.get_by_role(
            "checkbox", name="Use this unrecognised device without qualification"
        )
        submit = card.get_by_role("button", name="Connect device")
        selector.select_option("panel_usb_1")
        port.fill("COM3")
        approve.check()
        selector.select_option("panel_usb_2")
        expect(approve).not_to_be_checked()
        expect(port).to_have_value("")
        expect(card.locator("form:invalid")).to_have_count(1)
        port.fill("   ")
        approve.check()
        expect(card.locator("form:invalid")).to_have_count(1)
        port.fill(" COM4 ")
        expect(card.locator("form:valid")).to_have_count(1)
        with page.expect_response("**/api/v1/devices/connect", timeout=120_000) as refused:
            submit.press("Enter")
        response = refused.value
        assert response.request.post_data_json == {
            "device_type": "openbci_cyton",
            "discovery_device_id": "panel_usb_2",
            "allow_unqualified_device": True,
            "serial_port": "COM4",
        }
        assert response.status == status
        assert response.json()["detail"]["code"] == code
        expect(panel.locator("#dev-message")).to_contain_text(notice)
        expect(panel.locator("#dev-connections")).to_have_text("No devices connected")
        expect(selector).to_have_count(0)
    finally:
        page.close()


@pytest.mark.parametrize(("kind", "reading"), [("synthetic_eeg", "EEG"), ("synthetic_hr", "R–R")])
def test_devices_use_the_account_rest_stream(
    loaded_page: Page, server_url: str, kind: str, reading: str
) -> None:
    """Open and close the public generators and discard stale account data in another tab."""
    page = loaded_page
    nav = page.locator('button[data-panel="devices"]')
    dashboard = page.locator('button[data-panel="dashboard"]')
    panel = page.locator("#panel-devices")
    data = panel.locator("#dev-live-data")
    sessions = panel.locator("#dev-connections")
    other = page.context.new_page()
    device_id = None
    try:
        nav.click()
        card = panel.locator(f'[data-type="{kind}"]')
        start = card.get_by_role("button", name="Start simulation")
        with page.expect_response("**/api/v1/devices/connect", timeout=120_000) as opened:
            start.click(timeout=120_000)
        assert opened.value.ok
        assert opened.value.request.post_data_json == {"device_type": kind}
        device_id = opened.value.json()["device_id"]
        expect(sessions).to_contain_text(device_id[:8], timeout=120_000)
        expect(sessions).to_contain_text("Simulated")
        expect(data).to_contain_text(reading, timeout=120_000)
        assert "undefined" not in data.inner_text()
        dashboard.click()
        expect(sessions).to_be_empty()
        expect(data).to_be_empty()
        nav.click()
        expect(sessions).to_contain_text(device_id[:8], timeout=120_000)

        other.goto(server_url + "/health", timeout=120_000)
        other.evaluate("localStorage.setItem('fluctara_token', '')")
        expect(sessions).to_be_empty(timeout=120_000)
        expect(data).to_be_empty()
        expect(panel.locator("#dev-catalog")).to_be_empty()
        other.evaluate("localStorage.removeItem('fluctara_token')")
        dashboard.click()
        nav.click()
        with page.expect_response("**/api/v1/devices/disconnect", timeout=120_000) as closed:
            sessions.get_by_role("button", name="Disconnect").click(timeout=120_000)
        assert closed.value.ok
        assert closed.value.request.post_data_json == {"device_id": device_id}
        device_id = None
        expect(sessions).to_have_text("No devices connected", timeout=120_000)
        expect(data).to_be_empty()
    finally:
        page.evaluate("localStorage.removeItem('fluctara_token')")
        other.close()
        dashboard.click()
        if device_id:
            page.request.post(
                server_url + "/api/v1/devices/disconnect", data={"device_id": device_id}
            )


def test_device_readings_are_scoped_to_each_running_generator(
    loaded_page: Page, server_url: str
) -> None:
    """Disconnecting one stream must leave the other connection and its own signal visible."""
    page = loaded_page
    panel = page.locator("#panel-devices")
    readings = panel.locator("#dev-live-data p")
    active: list[str] = []
    try:
        page.locator('button[data-panel="devices"]').click()
        for model in ("synthetic_eeg", "synthetic_hr"):
            card = panel.locator(f'[data-type="{model}"]')
            with page.expect_response("**/api/v1/devices/connect", timeout=120_000) as opened:
                card.get_by_role("button", name="Start simulation").click(timeout=120_000)
            assert opened.value.ok
            active.append(opened.value.json()["device_id"])
            expect(readings.filter(has_text=active[-1][:8]).first).to_be_visible()
        eeg, pulse = active
        expect(readings.filter(has_text=eeg[:8])).to_contain_text(["EEG"])
        expect(readings.filter(has_text=pulse[:8])).to_contain_text(["R–R"])
        for stream in (eeg, pulse):
            row = panel.locator("#dev-connections .dev-row").filter(has_text=stream[:8])
            with page.expect_response("**/api/v1/devices/disconnect", timeout=120_000) as closed:
                row.get_by_role("button", name="Disconnect").press("Enter")
            assert closed.value.ok
            assert closed.value.request.post_data_json == {"device_id": stream}
            active.remove(stream)
            expect(row).to_have_count(0)
            expect(readings.filter(has_text=stream[:8])).to_have_count(0)
            if active:
                expect(readings.filter(has_text=pulse[:8])).to_contain_text(["R–R"])
        expect(panel.locator("#dev-connections")).to_have_text("No devices connected")
    finally:
        page.locator('button[data-panel="dashboard"]').click()
        for stream in active:
            page.request.post(server_url + "/api/v1/devices/disconnect", data={"device_id": stream})


def test_device_expiry_leaves_other_signals_visible(loaded_page: Page, server_url: str) -> None:
    """The simulated pulse expires between beats while the same source keeps sending EEG."""
    page = loaded_page
    api = server_url + "/api/v1/devices/"
    # Give the synthetic generator an eight-second interval, longer than the signal window.
    opened = page.request.post(
        api + "connect", data={"device_type": "synthetic_eeg", "hr_bpm": 7.5}
    )
    assert opened.ok
    device_id = opened.json()["device_id"]
    try:
        page.locator('button[data-panel="devices"]').click()
        readings = page.locator("#dev-live-data")
        # A later status poll can restore a wrongly removed row. Observe the first
        # visible transition from both signals to one, before the next poll.
        remaining = readings.evaluate(
            """panel => new Promise((resolve, reject) => {
                let both = false;
                const observer = new MutationObserver(check);
                const deadline = setTimeout(() => {
                    observer.disconnect();
                    reject(new Error('No R–R expiry while EEG was streaming'));
                }, 120000);
                function check() {
                    const text = panel.textContent;
                    if (text.includes('R–R')) {
                        both = text.includes('EEG');
                    } else if (both) {
                        clearTimeout(deadline);
                        observer.disconnect();
                        resolve(text);
                    }
                }
                observer.observe(panel, {childList: true});
                check();
            })"""
        )
        assert "EEG" in remaining
        assert "Simulated" in remaining
        assert device_id[:8] in remaining
    finally:
        page.locator('button[data-panel="dashboard"]').click()
        assert page.request.post(api + "disconnect", data={"device_id": device_id}).ok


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
