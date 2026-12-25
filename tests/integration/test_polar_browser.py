# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Same-origin Polar browser return
"""Exercise public page delivery, requested read types and protected account endpoints."""

from __future__ import annotations

from html.parser import HTMLParser

from fastapi.testclient import TestClient

from fluctara.health_data.connectors.polar_records import POLAR_TYPES
from fluctara.server import create_app


class _Permissions(HTMLParser):
    """Read the choices a person can actually make on the delivered page."""

    def __init__(self) -> None:
        """Collect choices and scripts in document order."""
        super().__init__()
        self.types: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Require explicit consent for every offered reading."""
        fields = dict(attrs)
        if tag == "input" and fields.get("name") == "scope":
            assert fields["type"] == "checkbox" and "checked" not in fields
            self.types.append(str(fields["value"]))
        if tag == "script":
            self.scripts.append(str(fields["src"]))


def test_polar_return_is_public_but_the_exchange_is_not() -> None:
    """Strict cookies may be absent on the initial navigation from Polar."""
    api = TestClient(create_app())
    assert 'href="polar.html"' in api.get("/static/settings.html").text
    state = "private-state" * 4
    reply = api.get(f"/static/polar.html?code=private-code&state={state}")
    assert reply.status_code == 200 and "private-code" not in reply.text and state not in reply.text
    assert '<meta name="referrer" content="no-referrer">' in reply.text
    assert '<main data-provider="polar">' in reply.text
    assert 'value="activity_session">Exercise sessions' in reply.text
    assert "Polar grants broader read access" in reply.text
    assert "accesslink.read_all" in reply.text
    assert "imports only the readings you select" in reply.text
    assert "Disconnect Polar" in reply.text
    assert "asks Polar to deregister" in reply.text
    assert "40,000" in reply.text
    parser = _Permissions()
    parser.feed(reply.text)
    assert sorted(parser.types) == sorted(POLAR_TYPES)
    assert parser.scripts == ["js/api.js", "js/google_health.js"]
    for script in parser.scripts:
        assert api.get("/static/" + script).status_code == 200
    assert (
        api.post(
            "/api/v1/health-data/polar/callback",
            json={"code": "private-code", "state": state},
        ).status_code
        == 401
    )
