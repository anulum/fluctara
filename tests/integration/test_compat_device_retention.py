# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Memory retained by simulated readings and shared rooms
"""Exercise joined summaries, active sessions and account isolation on the real routes."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.eeg_compat import EEGSessionRecord
from tests.effectiveness_accounts import isolated_scores
from tests.integration.retention_accounts import LARGE, accounts


def test_eeg_summary_covers_the_whole_recording_and_keeps_the_last_snapshot(
    client: TestClient,
) -> None:
    """A long recording contributes every observation to the summary, including stop."""
    path = "/api/v2/eeg"
    with accounts(client) as (alice, _):
        alice.post(f"{path}/connect", {"device_type": "simulated"})
        saved = alice.post(f"{path}/session/start", {"metadata": {"group": "a"}})
        initial = alice.get(f"{path}/session/summary")["summary"]
        states = [initial["last_state"]]
        for _ in range(21):
            states.append(alice.get(f"{path}/session/state")["state"])
        alice.post(f"{path}/session/start", {"metadata": {"notes": LARGE}}, status=422)
        report = alice.get(f"{path}/session/summary")["summary"]
        assert report["session_id"] == saved["session_id"]
        assert report["metadata"] == {"group": "a"}
        assert report["last_state"] == states[-1]
        ratios = [state["entrainment_ratio"] for state in states]
        assert report["snapshot_count"] == len(ratios)
        assert report["average_entrainment"] == round(sum(ratios) / len(ratios) * 100, 1)
        percentage = sum(r >= 0.45 for r in ratios) / len(ratios) * 100
        assert report["entrainment_percentage"] == round(percentage, 1)
        alice.post(f"{path}/session/stop")
        assert alice.get(f"{path}/session/summary")["summary"]["snapshot_count"] == 23


def test_eeg_record_retains_the_batch_mean_at_rounding_boundaries() -> None:
    """Count the first reading, rounding ties and a long stream without a growing list."""
    started = datetime(2026, 12, 31, tzinfo=UTC)
    empty = EEGSessionRecord("one", "simulated", None, {}, started)
    assert empty.average_entrainment == 0.0
    ratios = [0.386]
    record = EEGSessionRecord(
        "two", "simulated", None, {}, started, [{"entrainment_ratio": ratios[0]}]
    )
    for ratio in [0.547, *([0.963, 0.740, 0.066, 0.337, 0.001] * 400)]:
        ratios.append(ratio)
        record.record({"entrainment_ratio": ratio})
        assert record.snapshots == [{"entrainment_ratio": ratio}]
        assert record.average_entrainment == round(sum(ratios) / len(ratios) * 100, 1)
    assert record.snapshot_count == len(ratios)
    assert record.entrained_count == sum(value >= 0.45 for value in ratios)


def test_gamma_rejection_preserves_the_running_preview(client: TestClient) -> None:
    """Check the resolved configuration before replacing the generator or history."""
    path = "/api/v2/gamma"
    with accounts(client) as (alice, _):
        first = alice.post(f"{path}/session/start", {"preset_id": "genus_40hz"})
        replacement = {"custom_config": {"extra": {"label": LARGE}}}
        alice.post(f"{path}/session/start", replacement, status=422)
        assert alice.get(f"{path}/session/state")["state"]["session_id"] == first["session_id"]
        second = alice.post(f"{path}/session/start", {"custom_config": {"frequency_hz": 42}})
        assert second["preview"]["frequency_hz"] == 42
        alice.post(f"{path}/session/stop")
        history = alice.get(f"{path}/history")["sessions"]
        assert [row["session_id"] for row in history] == [second["session_id"]]


def test_scores_follow_the_last_write_and_withdrawal_is_local(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Recalculate the oldest session, then add one and withdraw the account's readings."""
    path = "/api/v2/effectiveness"
    with accounts(client) as (alice, bob), isolated_scores(alice.user_id, bob.user_id):
        for caller in (alice, bob):
            grant_biometrics(caller.user_id)
            caller.post(f"{path}/baseline", {"user_id": caller.user_id, "dominant_band": "alpha"})
        alice.post(
            f"{path}/baseline", {"user_id": alice.user_id, "dominant_band": LARGE}, status=422
        )
        saved = alice.get(f"{path}/baseline/{alice.user_id}")["baseline"]
        assert saved["dominant_band"] == "alpha"
        body = {"session_id": "1", "user_id": bob.user_id}
        bob.post(f"{path}/calculate", body)
        for number in [*range(16), 0, 16]:
            alice.post(f"{path}/calculate", {"session_id": str(number), "user_id": alice.user_id})
        alice.post(f"{path}/calculate", {"session_id": LARGE, "user_id": alice.user_id}, status=422)
        alice.get(f"{path}/session/1", status=404)
        assert alice.get(f"{path}/session/0")["session_id"] == "0"
        stats = f"{path}/statistics/{alice.user_id}?limit=100"
        assert alice.get(stats)["session_count"] == 16
        alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert alice.get(stats)["session_count"] == 0
        assert bob.get(f"{path}/session/1")["session_id"] == "1"


def test_xr_retains_only_gaze_totals_and_recent_audio_sources(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Gaze totals cover all batches, and ending the session exposes its latest sources."""
    path = "/api/v3/xr"
    with accounts(client) as (alice, _):
        grant_biometrics(alice.user_id)
        sid = alice.post(f"{path}/session/start", {})["session_id"]
        record = f"{path}/eye-tracking/record"
        analysis = f"{path}/eye-tracking/{sid}/analysis"
        fixations = [{"duration_ms": t} for t in range(1, 21)]
        alice.post(record, {"session_id": sid, "fixations": fixations})
        alice.post(record, {"session_id": sid, "fixations": [{"duration_ms": 0, "note": LARGE}]})
        assert alice.get(analysis) == {
            "session_id": sid,
            "fixation_count": 21,
            "total_duration_ms": 210.0,
            "average_duration_ms": 10.0,
        }
        sources = f"{path}/session/{sid}/audio-source"
        for number in range(17):
            alice.post(sources, {"source_type": str(number)})
        alice.post(sources, {"source_type": LARGE}, status=422)
        result = alice.post(f"{path}/session/{sid}/end")
        assert [s["source_type"] for s in result["audio_sources"]] == [str(i) for i in range(1, 17)]
        for _ in range(16):
            alice.post(f"{path}/session/start", {})
        alice.get(analysis, status=404)


@pytest.mark.parametrize("kind", ["xr", "webxr"])
def test_shared_guest_limit_applies_across_hosts(client: TestClient, kind: str) -> None:
    """A seventeenth visit releases the guest's oldest place without deleting its host."""
    web = kind == "webxr"
    rooms = "/api/v3/webxr/room" if web else "/api/v3/xr/social/room"
    with accounts(client) as (alice, bob), accounts(client) as (carol, _):
        first = bob.post(f"{rooms}/create", {"name": "Oldest", "max_participants": 2})["room_id"]
        rest = [carol.post(f"{rooms}/create", {"name": f"Room {n}"})["room_id"] for n in range(16)]
        for rid in [first, *rest]:
            if web:
                alice.post(f"{rooms}/join", {"room_id": rid})
            else:
                alice.post(f"{rooms}/{rid}/join")
        if web:
            assert bob.get(f"{rooms}/{first}")["participants"] == [bob.user_id]
            assert alice.user_id in carol.get(f"{rooms}/{rest[0]}")["participants"]
        else:
            assert carol.post(f"{rooms}/{first}/join")["participants"] == [
                bob.user_id,
                carol.user_id,
            ]
            assert alice.user_id in alice.post(f"{rooms}/{rest[0]}/join")["participants"]
        carol.post(f"{rooms}/create", {"name": "Newest"})


@pytest.mark.parametrize("kind", ["xr", "webxr"])
def test_shared_room_lifetime_follows_the_host(client: TestClient, kind: str) -> None:
    """Only the host's oldest room is lost, and another caller can join the next."""
    path = f"/api/v3/{kind}"
    rooms = f"{path}/room" if kind == "webxr" else f"{path}/social/room"
    with accounts(client) as (alice, bob):
        foreign = bob.post(f"{rooms}/create", {"name": "neighbour"})["room_id"]
        ids = [alice.post(f"{rooms}/create", {"name": f"room-{n}"})["room_id"] for n in range(17)]
        alice.post(f"{rooms}/create", {"name": LARGE}, status=422)
        if kind == "webxr":
            payload = {"room_id": ids[1]}
            assert alice.post(f"{rooms}/leave", payload)["participants"] == []
            assert alice.post(f"{rooms}/join", payload)["participants"] == [alice.user_id]
            bob.post(f"{rooms}/join", {"room_id": ids[0]}, status=404)
            joined = bob.post(f"{rooms}/join", {"room_id": ids[1]})
            assert alice.get(f"{rooms}/{foreign}")["name"] == "neighbour"
        else:
            bob.post(f"{rooms}/{ids[0]}/join", status=404)
            joined = bob.post(f"{rooms}/{ids[1]}/join")
            assert alice.post(f"{rooms}/{foreign}/join")["name"] == "neighbour"
        assert joined["participants"] == [alice.user_id, bob.user_id]


def test_webxr_session_removal_frees_a_slot(client: TestClient) -> None:
    """Deleting an older item must make room before the next automatic expiry."""
    path = "/api/v3/webxr/session"
    with accounts(client) as (alice, _):
        ids = [alice.post(f"{path}/create", {})["session_id"] for _ in range(16)]
        alice.request("DELETE", f"{path}/{ids[1]}")
        alice.post(f"{path}/create", {})
        assert alice.get(f"{path}/{ids[0]}")["session_id"] == ids[0]
        alice.post(f"{path}/create", {})
        alice.get(f"{path}/{ids[0]}", status=404)
