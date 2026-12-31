# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings without a frame on the three surfaces
"""The session tick and the closed loop refuse a packet that is too large, and go on."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fluctara.contracts.frames import MAX_CHANNELS
from fluctara.platform.auth import create_token, get_auth_secret

TOO_WIDE = {"eeg_channels": [[0.5]] * (MAX_CHANNELS + 1)}
REFUSAL = (
    "eeg_channels must be a list of at most 256 channels, each with at most 65536 finite numbers"
)


@pytest.fixture
def token(grant_biometrics: Callable[[str], None]) -> str:
    """Sign in a new account that has chosen the processing of its readings."""
    account = uuid.uuid4().hex
    grant_biometrics(account)
    return create_token(account, get_auth_secret())


def test_the_rest_tick_answers_422(client: TestClient, token: str) -> None:
    """The refusal is the authored sentence; a packet within the limits passes."""
    headers = {"Authorization": f"Bearer {token}"}
    url = "/api/v1/orchestrator/tick"
    refused = client.post(url, json={"data": TOO_WIDE}, headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (422, REFUSAL)
    taken = client.post(url, json={"data": {"eeg_channels": [[0.5]]}}, headers=headers)
    assert taken.status_code == 200, taken.text


@pytest.mark.usefixtures("pro_members")
@pytest.mark.parametrize(
    ("path", "action"), [("/ws/orchestrator", "tick"), ("/ws/closedloop", "ingest")]
)
def test_the_sockets_answer_an_error_and_stay_open(
    client: TestClient, token: str, path: str, action: str
) -> None:
    """Nothing of the refused packet reaches the loop, and the next one does."""
    with client.websocket_connect(f"{path}?token={token}") as ws:
        ws.send_json({"action": action, "data": TOO_WIDE})
        assert ws.receive_json() == {"type": "error", "msg": REFUSAL}
        ws.send_json({"action": action, "data": {"eeg_channels": [[0.5]]}})
        assert ws.receive_json()["type"] in {"tick_result", "ingested"}
