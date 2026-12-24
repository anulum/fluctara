# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Same-origin Withings browser return
"""Exercise public page delivery, requested read types and protected account endpoints."""

from __future__ import annotations

from html.parser import HTMLParser

from fastapi.testclient import TestClient

from fluctara.health_data.connectors.withings_records import WITHINGS_TYPES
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


def test_withings_return_is_public_but_the_exchange_is_not() -> None:
    """Strict cookies may be absent on the initial navigation from Withings."""
    api = TestClient(create_app())
    assert 'href="withings.html"' in api.get("/static/settings.html").text
    state = "private-state" * 4
    reply = api.get(f"/static/withings.html?code=private-code&state={state}")
    assert reply.status_code == 200 and "private-code" not in reply.text and state not in reply.text
    assert '<meta name="referrer" content="no-referrer">' in reply.text
    assert '<main data-provider="withings">' in reply.text
    assert 'value="body_mass">Body mass' in reply.text
    assert "Disconnect Withings" in reply.text
    assert "unlink Fluctara in the Withings app" in reply.text
    assert "40,000" in reply.text
    parser = _Permissions()
    parser.feed(reply.text)
    assert sorted(parser.types) == sorted(WITHINGS_TYPES)
    assert parser.scripts == ["js/api.js", "js/google_health.js"]
    for script in parser.scripts:
        assert api.get("/static/" + script).status_code == 200
    assert (
        api.post(
            "/api/v1/health-data/withings/callback",
            json={"code": "private-code", "state": state},
        ).status_code
        == 401
    )
