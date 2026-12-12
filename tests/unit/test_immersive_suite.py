# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive journey and session contracts
"""Exercise journey snapshots, session ownership and the spatial cue model."""

import pytest

from fluctara.immersive.suite import ImmersiveSuite


def test_erase_open_and_closed_sessions_preserves_other_records() -> None:
    """Count only removed sessions, even on repeated erasure with missing IDs."""
    suite = ImmersiveSuite()
    journey = suite.list_journeys()[0]
    first = suite.start_session(journey["journey_id"], noise={"color": "pink"})
    second = suite.start_session(spatial={"azimuth": 90})
    retained = suite.start_session(journey["journey_id"])
    assert suite.stop_session(first.session_id) is first
    assert first.ended_at is not None
    selected = {first.session_id, second.session_id, "unknown"}
    assert suite.erase_sessions(selected) == 2
    assert suite.erase_sessions(selected) == 0
    assert suite.list_sessions(owner_ids=selected) == []
    assert suite.stop_session(second.session_id) is None
    assert [row["session_id"] for row in suite.list_sessions()] == [retained.session_id]
    assert suite.get_journey(journey["journey_id"]) == journey


def test_waypoint_edits_do_not_change_the_catalogue() -> None:
    """Keep nested edits to either public journey representation local to its caller."""
    suite = ImmersiveSuite()
    journey = suite.list_journeys()[0]
    key = journey["journey_id"]
    snapshot = suite.get_journey(key)
    assert snapshot is not None
    journey["waypoints"][0]["name"] = "Edited"
    assert snapshot["waypoints"][0]["name"] != "Edited"
    snapshot["waypoints"].clear()
    assert suite.list_journeys()[0]["waypoints"]


def test_near_field_cues_mirror_across_the_listener() -> None:
    """Check the distance floor, gain conversion and signed horizontal differences."""
    suite = ImmersiveSuite()
    right = suite.compute_spatial(90, elevation=45, distance=0)
    left = suite.compute_spatial(-90, elevation=-45, distance=0.1)
    assert right["itd_us"] == -left["itd_us"] == 650
    assert right["ild_db"] == -left["ild_db"] == 10
    assert right["gain_r"] == left["gain_l"] == 10
    assert right["gain_l"] == left["gain_r"] == pytest.approx(10**0.5, abs=0.00005)
    assert right["elevation"] == 45
