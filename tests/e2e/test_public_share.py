# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public canonical-link sharing browser coverage
"""Exercise public share controls, the real clipboard and no-script email links."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

from tests.e2e.test_public_site_layout import public_page as public_page
from tests.e2e.test_public_site_layout import public_site_url as public_site_url

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

ROUTE = "/programmes/deep-sleep-induction/"
CANONICAL = "https://fluctara.com" + ROUTE


def test_copy_shares_the_public_programme_without_query_or_fragment(
    public_page: Page, public_site_url: str
) -> None:
    """Copy the rendered programme URL through Chromium's actual clipboard."""
    public_page.context.grant_permissions(
        ["clipboard-read", "clipboard-write"], origin=public_site_url
    )
    public_page.goto(public_site_url + ROUTE + "?source=example#plan")
    public_page.get_by_role("button", name="Copy link", exact=True).click()
    public_page.wait_for_function(
        "document.querySelector('.footer-share [role=status]').textContent === 'Link copied.'"
    )
    assert public_page.evaluate("navigator.clipboard.readText()") == CANONICAL
    email = public_page.get_by_role("link", name="Email a link").get_attribute("href")
    assert email is not None
    assert parse_qs(urlparse(email).query)["body"] == [CANONICAL]
    assert public_page.get_by_role("button", name="Copy link", exact=True).is_enabled()


def test_email_recommendation_works_without_javascript(
    public_page: Page, public_site_url: str
) -> None:
    """Expose a recipient-free email draft link even when scripts are disabled."""
    browser = public_page.context.browser
    assert browser is not None
    context = browser.new_context(java_script_enabled=False)
    try:
        page = context.new_page()
        page.goto(public_site_url + ROUTE)
        link = page.get_by_role("link", name="Email a link")
        assert link.is_visible()
        parsed = urlparse(link.get_attribute("href") or "")
        assert parsed.scheme == "mailto"
        assert parsed.path == ""
        assert parse_qs(parsed.query)["body"] == [CANONICAL]
        assert page.get_by_role("button", name="Copy link").count() == 0
        assert page.get_by_role("button", name="Share", exact=True).count() == 0
    finally:
        context.close()


def test_denied_clipboard_exposes_a_selectable_link(
    public_page: Page, public_site_url: str
) -> None:
    """Apply a real browser Permissions Policy to exercise the manual fallback."""

    def deny_clipboard(route: Route) -> None:
        """Keep the actual HTTP response and restrict only its clipboard capability."""
        response = route.fetch()
        route.fulfill(
            response=response,
            headers={**response.headers, "permissions-policy": "clipboard-write=()"},
        )

    url = public_site_url + ROUTE
    public_page.route(url, deny_clipboard)
    try:
        public_page.goto(url)
        public_page.get_by_role("button", name="Copy link", exact=True).click()
        field = public_page.get_by_role("textbox", name="Link to share")
        field.wait_for(state="visible")
        assert field.input_value() == CANONICAL
        assert field.evaluate(
            "e => document.activeElement === e && e.selectionStart === 0 && "
            "e.selectionEnd === e.value.length"
        )
        assert (
            "Copy the selected link"
            in public_page.locator(".footer-share [role=status]").inner_text()
        )
        assert public_page.get_by_role("button", name="Copy link", exact=True).is_enabled()
    finally:
        public_page.unroute(url, deny_clipboard)
