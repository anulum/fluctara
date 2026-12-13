# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dedicated Static Pages Smoke Tests
"""Smoke tests for the 8 dedicated static pages added in Batch C/frontend dedicated pages."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_STATIC = Path(__file__).resolve().parents[2] / "src" / "fluctara" / "static"

_PAGES = [
    ("onboarding", "Welcome to Fluctara"),
    ("auth", "Sign in"),
    ("settings", "Settings"),
    ("multiperson-session", "Synchronised Group Session"),
    ("atlas", "Knowledge Atlas"),
    ("biofeedback", "Live Biofeedback"),
    ("biometric-dashboard", "Biometric Overview"),
    ("lazarus", "Lazarus simulator"),
]


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Serve the dedicated pages from the authenticated application."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestDedicatedPagesPresent:
    """Check the installed HTML, script and style assets."""

    @pytest.mark.parametrize("name,_marker", _PAGES)
    def test_html_file_exists(self, name: str, _marker: str) -> None:
        """Require the entry document."""
        path = _STATIC / f"{name}.html"
        assert path.is_file(), f"missing static page {name}.html"

    @pytest.mark.parametrize("name,_marker", _PAGES)
    def test_js_file_exists(self, name: str, _marker: str) -> None:
        """Require the page controller."""
        js_name = name.replace("-", "_") + ".js"
        if name == "auth":
            js_name = "auth_portal.js"
        path = _STATIC / "js" / js_name
        assert path.is_file(), f"missing static js {js_name}"

    @pytest.mark.parametrize("name,_marker", _PAGES)
    def test_css_file_exists(self, name: str, _marker: str) -> None:
        """Require page styles."""
        css_name = name.replace("-", "_") + ".css"
        path = _STATIC / "css" / css_name
        assert path.is_file(), f"missing static css {css_name}"


class TestDedicatedPagesServed:
    """Check delivery through the static application mount."""

    @pytest.mark.parametrize("name,marker", _PAGES)
    def test_page_served(self, client: TestClient, name: str, marker: str) -> None:
        """Verify the identifying text in the served document."""
        r = client.get(f"/static/{name}.html")
        assert r.status_code == 200
        assert marker in r.text

    @pytest.mark.parametrize("name,_marker", _PAGES)
    def test_page_loads_api_js(self, client: TestClient, name: str, _marker: str) -> None:
        """Require the shared HTTP client on each page."""
        r = client.get(f"/static/{name}.html")
        assert r.status_code == 200
        assert 'src="js/api.js"' in r.text or "js/api.js" in r.text


class TestPageJsContent:
    """Check the controller licence notices."""

    @pytest.mark.parametrize("name,_marker", _PAGES)
    def test_js_has_spdx_header(self, name: str, _marker: str) -> None:
        """Check the SPDX identifier and authorship convention."""
        js_name = name.replace("-", "_") + ".js"
        if name == "auth":
            js_name = "auth_portal.js"
        content = (_STATIC / "js" / js_name).read_text()
        assert "SPDX-License-Identifier" in content
        assert "Arcane Sapience" not in content  # author line is on Šotek
