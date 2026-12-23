# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account time in sleep recommendations
"""Check the authenticated caller's local bedtime through the HTTP route."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from tests.account_clock import create_clock_account, set_local_hour


def test_local_bedtime_follows_the_authenticated_account(client: TestClient) -> None:
    """The same request selects a different protocol at local bedtime and in the morning."""
    for hour, expected in ((22, "deep_relaxation"), (7, "light_relaxation")):
        owner = create_clock_account()
        set_local_hour(owner, datetime.now(UTC).hour, hour)
        response = client.post(
            "/api/v3/advanced-sleep/chronotype/protocol",
            params={"chronotype": "bear", "goal": "sleep"},
            headers={"Authorization": f"Bearer {create_token(owner, get_auth_secret())}"},
        )
        assert response.status_code == 200
        assert response.json()["protocol"] == expected
