# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Small EEG packets yield band powers where the closed loop consumes them
"""Small EEG packets yield band powers where the closed loop consumes them.

Live adapters deliver EEG in small chunks, about 25 samples per poll at 256 Hz, so
one packet never holds a band-power window. These tests drive the real chain: a
signed-in account gives the biometric choice through the privacy API, starts its
own closed loop over ``/ws/closedloop`` and ingests 25-sample packets. The
coordinator accumulates them per channel; once 256 samples are in, the real
analyzer computes the band powers and the production rules read the focus
estimate made from them.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.closedloop.provider import reset_coordinators
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

SAMPLE_RATE_HZ = 256
PACKET_SAMPLES = 25
#: Packets 1 to 10 hold 250 samples; the 11th completes the first 256-sample window.
FIRST_FULL_WINDOW_PACKET = 11


@pytest.fixture(autouse=True)
def _private_rights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give every case its own rights store and no closed-loop state."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    reset_coordinators()
    yield
    reset_coordinators()
    reset_rights_store()


def _packets(frequency_hz: float, count: int) -> list[list[float]]:
    """Return ``count`` consecutive 25-sample packets of one sine at ``frequency_hz``."""
    samples = [
        20.0 * math.sin(2 * math.pi * frequency_hz * n / SAMPLE_RATE_HZ)
        for n in range(count * PACKET_SAMPLES)
    ]
    return [samples[i : i + PACKET_SAMPLES] for i in range(0, len(samples), PACKET_SAMPLES)]


def _ingest_all(user_id: str, packets: list[list[float]]) -> list[dict[str, Any]]:
    """Grant the biometric choice, start the account's loop and ingest every packet.

    Returns the first reply to each packet; a frequency update that follows an
    adaptation is checked and consumed here.
    """
    token = create_token(user_id, _AUTH_SECRET)
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {token}"
    given = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert given.status_code == 200, given.text
    replies: list[dict[str, Any]] = []
    with client.websocket_connect(f"/ws/closedloop?token={token}") as ws:
        ws.send_json({"action": "start"})
        assert ws.receive_json()["type"] == "started"
        for packet in packets:
            ws.send_json({"action": "ingest", "data": {"eeg_channels": [packet]}})
            reply = ws.receive_json()
            replies.append(reply)
            if reply["type"] == "adaptation":
                update = ws.receive_json()
                assert update["type"] == "frequency_update"
                assert isinstance(update["target_hz"], float)
    return replies


def test_theta_packets_fire_the_focus_rule_once_a_full_window_is_in() -> None:
    """Ten 25-sample packets drive nothing; the eleventh completes a window and fires."""
    replies = _ingest_all("small-packets-theta", _packets(6.0, FIRST_FULL_WINDOW_PACKET + 1))

    before = replies[: FIRST_FULL_WINDOW_PACKET - 1]
    assert [(reply["type"], reply["event"]) for reply in before] == [("ingested", None)] * 10
    adaptation = replies[FIRST_FULL_WINDOW_PACKET - 1]
    assert adaptation["type"] == "adaptation"
    event = adaptation["event"]
    # Theta dominates, so focus = alpha / (theta + 0.1) is far below the 0.4 threshold.
    assert 0.0 <= event["metrics"]["focus"] < 0.4
    assert [outcome["rule_name"] for outcome in event["outcomes"]] == ["focus_low_smr"]
    assert event["action"].startswith("adjust_frequency:")
    # The rule is cooling down, so the next full window fires nothing.
    assert replies[FIRST_FULL_WINDOW_PACKET]["type"] == "ingested"


def test_alpha_packets_keep_focus_high_and_fire_no_rule() -> None:
    """The same chain on alpha-dominant packets computes a high focus that fires nothing."""
    replies = _ingest_all("small-packets-alpha", _packets(10.0, FIRST_FULL_WINDOW_PACKET + 1))

    assert [(reply["type"], reply["event"]) for reply in replies] == [("ingested", None)] * 12
