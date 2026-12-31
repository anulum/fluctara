# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retention through the mobile, content and session routes
"""Check the write limit, expiry order, account isolation and subsequent erasure."""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fluctara.privacy.compat_memory_erasure import erase_compat_memory_data
from tests.integration.retention_accounts import LARGE, accounts


def test_mobile_counts_replacements_once_and_measures_device_and_token(client: TestClient) -> None:
    """A renewed device keeps its slot. Only successful writes affect the retained count."""
    path = "/api/v3/mobile/device"
    hook = "fluctara.api.v1.mobilecompat:erase_user_data"
    with accounts(client) as (alice, bob):
        bob.post(f"{path}/unit/push-token", {"push_token": "other"})
        for number in range(17):
            alice.post(f"{path}/{number}/push-token", {"push_token": str(number)})
        alice.post(f"{path}/1/push-token", {"push_token": "new"})
        alice.post(f"{path}/unit/push-token", {"push_token": LARGE}, status=422)
        assert erase_compat_memory_data(alice.user_id)[hook] == 16
        assert erase_compat_memory_data(bob.user_id)[hook] == 1


def test_protocol_start_expires_only_the_oldest_of_this_owner(client: TestClient) -> None:
    """Starting another session must leave the other account's older session intact."""
    path = "/api/v2/protocols/session"
    with accounts(client) as (alice, bob):
        foreign = bob.post(f"{path}/start/alpha_relax")["session_id"]
        ids = [alice.post(f"{path}/start/alpha_relax")["session_id"] for _ in range(17)]
        alice.get(f"{path}/{ids[0]}", status=404)
        assert alice.get(f"{path}/{ids[1]}")["protocol_id"] == "alpha_relax"
        assert bob.get(f"{path}/{foreign}")["session_id"] == foreign
        alice.get(f"{path}/{foreign}", status=404)
        counts = erase_compat_memory_data(alice.user_id)
        assert counts["fluctara.api.v1.protocolscompat:erase_user_data"] == 16
        alice.get(f"{path}/{ids[-1]}", status=404)


def test_scene_limit_and_rejection_keep_the_owner_index_in_step(client: TestClient) -> None:
    """A refused scene leaves both the previous data and owner lookup intact."""
    path = "/api/v3/spatial/scene"
    with accounts(client) as (alice, bob):
        foreign = bob.post(f"{path}/create", {})["scene_id"]
        ids = [alice.post(f"{path}/create", {})["scene_id"] for _ in range(16)]
        alice.post(f"{path}/create", {"scene_type": LARGE}, status=422)
        assert alice.get(f"{path}/{ids[0]}")["scene_id"] == ids[0]
        alice.post(f"{path}/create", {"scene_type": "garden"})
        alice.get(f"{path}/{ids[0]}", status=404)
        assert alice.get(f"{path}/{ids[1]}")["frame"] == 0
        assert bob.get(f"{path}/{foreign}")["scene_id"] == foreign
        counts = erase_compat_memory_data(alice.user_id)
        assert counts["fluctara.api.v1.spatialcompat:erase_user_data"] == 16


def test_profile_limit_is_on_the_merged_utf8_value_and_survives_rejection(
    client: TestClient,
) -> None:
    """Accept exactly 64 KiB and keep that version after a one-byte excess or new field."""
    path = "/api/v3/localization/accessibility/profile"
    with accounts(client) as (alice, bob):
        original = alice.post(path, {"preferences": {"voice": ""}})
        own = f"{path}/{alice.user_id}"
        bob.post(path, {"mode": "screen_reader"})
        space = 65536 - len(json.dumps(original, ensure_ascii=False).encode())
        exact = "ž" * (space // 2) + "x" * (space % 2)
        alice.request("PUT", own, {"preferences": {"voice": exact}})
        alice.request("PUT", own, {"preferences": {"voice": exact + "x"}}, status=422)
        alice.request("PUT", own, {"preferences": {"extra": True}}, status=422)
        alice.post(path, {"preferences": {"voice": LARGE}}, status=422)
        assert alice.get(own)["preferences"] == {"voice": exact}
        assert (
            erase_compat_memory_data(alice.user_id)[
                "fluctara.api.v1.localizationcompat:erase_user_data"
            ]
            == 1
        )
        alice.get(own, status=404)
        assert bob.get(f"{path}/{bob.user_id}")["mode"] == "screen_reader"


def test_unrepresentable_profile_is_not_published(client: TestClient) -> None:
    """A value outside the server's finite number range cannot enter the profile."""
    path = "/api/v3/localization/accessibility/profile"
    with accounts(client) as (alice, _):
        response = client.post(
            path,
            content=b'{"preferences": {"volume": 1e400}}',
            headers={**alice.headers, "Content-Type": "application/json"},
        )
        assert response.status_code == 422
        alice.get(f"{path}/{alice.user_id}", status=404)


def test_playlist_count_and_size_preserve_order_on_both_views(client: TestClient) -> None:
    """Playlist reads and the legacy alias expose the same retained entries."""
    path = "/api/v3/content"
    with accounts(client) as (alice, bob):
        bob.post(f"{path}/playlists", {"title": "other"})
        for number in range(17):
            alice.post(f"{path}/playlists", {"title": f"list-{number}"})
        alice.post(f"{path}/playlists", {"title": "wide", "content_ids": [LARGE]}, status=422)
        latest = alice.get(f"{path}/playlists/{alice.user_id}")
        assert [p["title"] for p in latest["playlists"]] == [f"list-{n}" for n in range(1, 17)]
        assert alice.get(f"{path}/users/{alice.user_id}/playlists") == latest
        assert bob.get(f"{path}/playlists/{bob.user_id}")["count"] == 1


@pytest.mark.usefixtures("pro_members")
def test_custom_phase_refusal_keeps_the_previous_session_and_readings(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Keep only the selected phase, validating it together with the caller's readings."""
    path = "/api/v2/phase14"
    with accounts(client) as (alice, _):
        grant_biometrics(alice.user_id)
        start = f"{path}/session/start-custom"
        alice.post(start, {"name": "one", "phases": [{"name": "rest"}, {"name": LARGE}]})
        alice.post(f"{path}/biofeedback", {"source": "a", "value": 2.0})
        before = alice.get(f"{path}/session/status")
        assert before["current_phase"] == "rest"
        alice.post(start, {"name": "two", "phases": [{"name": LARGE}]}, status=422)
        assert alice.get(f"{path}/session/status") == before
