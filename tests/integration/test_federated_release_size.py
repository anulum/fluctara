# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Size of a federated release
"""One federated release takes a thousand updates and a thousand parameter names."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.federated import MAX_PARAMETERS, MAX_UPDATES
from fluctara.platform.auth import create_token, get_auth_secret

ACCOUNT = "federated-size"


@pytest.fixture
def aggregate(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> Callable[[list[dict[str, float]]], Any]:
    """Send one update for each set of parameters, as an account that allows it."""
    grant_biometrics(ACCOUNT)
    headers = {"Authorization": f"Bearer {create_token(ACCOUNT, get_auth_secret())}"}

    def send(parameters: list[dict[str, float]]) -> Any:
        updates = [
            {"protocol_id": "size", "parameters": each, "evs_score": 0.5} for each in parameters
        ]
        return client.post(
            "/api/v1/federated/aggregate", json={"updates": updates}, headers=headers
        )

    return send


def test_the_largest_release_is_made(
    aggregate: Callable[[list[dict[str, float]]], Any],
) -> None:
    """A thousand updates with a name of their own each give a thousand parameters."""
    reply = aggregate([{f"p{number}": 0.5} for number in range(MAX_UPDATES)])
    assert reply.status_code == 200, reply.text
    assert len(reply.json()["parameters"]) == MAX_PARAMETERS == MAX_UPDATES


def test_one_update_more_is_refused(aggregate: Callable[[list[dict[str, float]]], Any]) -> None:
    """The number of updates is part of the request model."""
    refused = aggregate([{"p": 0.5}] * (MAX_UPDATES + 1))
    assert (refused.status_code, refused.json()["detail"][0]["type"]) == (422, "too_long")


def test_one_name_more_is_refused(aggregate: Callable[[list[dict[str, float]]], Any]) -> None:
    """The names of all updates count together, and a name that returns counts once."""
    names = {f"p{number}": 0.5 for number in range(MAX_PARAMETERS)}
    assert aggregate([names, {"p0": 0.1}]).status_code == 200
    refused = aggregate([names, {"another": 0.1}])
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "Updates may name at most 1000 different parameters",
    )
