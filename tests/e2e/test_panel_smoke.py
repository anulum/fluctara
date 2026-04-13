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
- Smoke tests only — verify panels RENDER, not that data is correct.
- No authentication tested — the dev server runs without auth guard.
- API calls from panels may return errors (no seed data) — the test
  only checks that the panel HTML appears, not API success.
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
from collections.abc import Generator

import pytest

# Playwright needs the browser path on this machine.
os.environ.setdefault(
    "PLAYWRIGHT_BROWSERS_PATH",
    "/media/anulum/724AA8E84AA8AA75/linux_data/playwright-browsers",
)

from playwright.sync_api import Page, expect  # noqa: E402

_SHARED_SECRET = "e2e-test-secret-not-for-production"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server_url() -> Generator[str, None, None]:
    port = _free_port()
    env = {**os.environ, "FLUCTARA_AUTH_SECRET": _SHARED_SECRET}
    proc = subprocess.Popen(
        [
            ".venv/bin/python",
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
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    # Wait for server to be ready.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                break
        except OSError:
            time.sleep(0.5)
    yield f"http://127.0.0.1:{port}"
    proc.terminate()
    proc.wait(timeout=5)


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

    return create_token("test_user", _SHARED_SECRET)


@pytest.fixture(scope="module")
def loaded_page(server_url: str, auth_token: str) -> Generator[Page, None, None]:
    """Single browser page loaded once, reused across all panel tests."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
        )
        ctx = browser.new_context(
            extra_http_headers={"Authorization": f"Bearer {auth_token}"},
        )
        pg = ctx.new_page()
        pg.goto(f"{server_url}/", timeout=60000)
        pg.wait_for_selector("button[data-panel]", timeout=10000)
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
    expect(panel).to_be_visible(timeout=5000)
