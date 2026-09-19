# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Browser purchase recovery
"""Exercise the no-JavaScript recovery form against the real application and stores."""

from __future__ import annotations

import socket
import time
from collections.abc import Iterator
from threading import Thread
from typing import TYPE_CHECKING

import pytest
import uvicorn

from tests.e2e.test_public_site_layout import public_page as public_page
from tests.e2e.test_public_site_layout import public_site_url as public_site_url
from tests.integration.test_purchase_access_routes import _paid_session
from tests.integration.test_purchase_access_routes import routes as routes
from tests.integration.test_purchase_recovery_pages import RecoveryHarness
from tests.integration.test_purchase_recovery_pages import recovery as recovery

if TYPE_CHECKING:
    from playwright.sync_api import Page


@pytest.fixture
def recovery_url(recovery: RecoveryHarness) -> Iterator[str]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(recovery.app, lifespan="off", log_level="error"))
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()


@pytest.fixture
def purchase_page(public_page: Page) -> Iterator[Page]:
    """Isolate no-JavaScript customer state within the module-owned browser."""
    browser = public_page.context.browser
    assert browser is not None
    context = browser.new_context(java_script_enabled=False, viewport={"width": 320, "height": 800})
    try:
        yield context.new_page()
    finally:
        context.close()


def test_recovery_in_browser_without_javascript(
    recovery: RecoveryHarness, recovery_url: str, purchase_page: Page
) -> None:
    _paid_session(recovery.purchase)
    page = purchase_page
    path = recovery_url + "/api/v1/public-purchases/recover"
    page.goto(path)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_label("Purchase email", exact=True).fill("buyer@example.com")
    page.get_by_role("button", name="Send access link").press("Enter")
    page.wait_for_url("**/recover?sent=true")
    assert page.get_by_role("heading", name="Check your email", exact=True).is_visible()
    count = len(recovery.purchase.mail.list_outbox(status="queued"))
    page.reload()
    assert len(recovery.purchase.mail.list_outbox(status="queued")) == count
    page.get_by_role("link", name="My purchases — recover access").click()
    page.get_by_label("Purchase email", exact=True).fill("unknown@example.com")
    page.get_by_role("button", name="Send access link").click()
    page.wait_for_url("**/recover?sent=true")
    assert len(recovery.purchase.mail.list_outbox(status="queued")) == count
    assert "buyer@example.com" not in page.url


def test_public_footer_exposes_purchase_recovery(public_page: Page, public_site_url: str) -> None:
    for path in ["/", "/programmes/instant-calm/", "/pricing/"]:
        public_page.goto(public_site_url + path)
        link = public_page.get_by_role("link", name="My purchases", exact=True)
        assert link.count() == 1
        assert (
            link.get_attribute("href") == "https://api.fluctara.com/api/v1/public-purchases/recover"
        )


def test_damaged_email_links_reach_recovery_without_javascript(
    recovery: RecoveryHarness, recovery_url: str, purchase_page: Page
) -> None:
    """A keyboard user can leave malformed, missing and unknown links safely."""
    page = purchase_page
    for token, status in [("short", 422), ("", 404), ("x" * 43, 404)]:
        response = page.goto(recovery_url + "/api/v1/public-purchases/access-link/" + token)
        assert response is not None and response.status == status
        assert page.get_by_role("heading", name="This access link is not available.").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        link = page.get_by_role("link", name="request a new access link", exact=True)
        link.focus()
        page.keyboard.press("Enter")
        page.wait_for_url("**/public-purchases/recover")
        assert page.get_by_label("Purchase email", exact=True).is_visible()
        assert token == "" or token not in page.url
    assert recovery.purchase.mail.list_outbox(status="queued") == []
