# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device reference consistency with local BrainFlow
"""Check the published software paths against the native recording directory."""

from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit

from brainflow.board_shim import BoardIds

from fluctara.devices.catalog_reference import (
    BOARD_SOURCE,
    BRAINFLOW_VERSION,
    PROFILES,
    REVIEWED_ON,
    board_references,
)
from fluctara.devices.neuro.brainflow_adapter import (
    AUDITED_BRAINFLOW_COMMIT,
    AUDITED_BRAINFLOW_VERSION,
    INSTALLED_BRAINFLOW_VERSION,
)
from fluctara.devices.orchestrator import DeviceOrchestrator


def test_board_references_follow_the_real_recording_directory() -> None:
    """A new preset, model name or live path must not silently change public claims."""
    assert BRAINFLOW_VERSION == AUDITED_BRAINFLOW_VERSION == INSTALLED_BRAINFLOW_VERSION
    assert f"/{AUDITED_BRAINFLOW_COMMIT}/" in BOARD_SOURCE
    manager = DeviceOrchestrator()
    directory = {row["board_id"]: row for row in manager.list_brainflow_recordings()}
    catalog = {row["device_type"]: row for row in manager.list_catalog()}
    boards = board_references()
    assert [row["board_id"] for row in boards] == sorted(
        board.value for board in BoardIds if board.value >= 0
    )
    assert set(directory) == {row["board_id"] for row in boards}
    for row in boards:
        record = directory[row["board_id"]]
        assert row["display_name"] == record["display_name"]
        assert row["device_type"] == record["device_type"]
        assert row["file_replay"] is (0 in record["presets"])
        assert row["file_replay"] is (record["reason"] is None)
        device = row["device_type"]
        if device is None:
            assert not row["local_adapter"]
        else:
            assert catalog[device]["board_id"] == row["board_id"]
            assert catalog[device]["server_connectable"] is row["local_adapter"]
    assert {
        row["board_id"] for row in boards if row["file_replay"] and not row["local_adapter"]
    } == {
        3,
        4,
        5,
        6,
        47,
        50,
        53,
        58,
        59,
        60,
        61,
        62,
        63,
        64,
        67,
    }
    assert manager.status()["connections"] == {}


def test_movesense_profiles_cover_the_protocol_and_terms_separately() -> None:
    """A protocol reference does not promise pairing or commercial permission."""
    profile = next(row for row in PROFILES if "movesense_hr2" in row.devices)
    assert profile.devices == ("movesense_hr2", "movesense_flash")
    assert "no browser pairing" in profile.account
    assert "commercial licence" in profile.terms
    assert "standard Bluetooth Heart Rate Service" in profile.protocol
    assert ("Terms and evaluation licence", "https://www.movesense.com/terms/") in profile.sources


def test_profiles_link_to_direct_dated_sources() -> None:
    """Reject repetitive labels, ambiguous links, URL credentials and tracking parameters."""
    assert date.fromisoformat(REVIEWED_ON).isoformat() == REVIEWED_ON
    assert len({profile.title for profile in PROFILES}) == len(PROFILES)
    for profile in PROFILES:
        assert len(profile.sources) == len(dict(profile.sources)) > 0
        assert len({url for _, url in profile.sources}) == len(profile.sources)
        for label, url in profile.sources:
            assert label.strip() == label
            parsed = urlsplit(url)
            assert parsed.scheme == "https" and parsed.hostname == parsed.netloc != ""
            assert not parsed.query and not parsed.fragment
            assert parsed.path.startswith("/") and ".." not in parsed.path.split("/")
