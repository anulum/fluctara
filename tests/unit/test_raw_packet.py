# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings without a frame
"""A packet without a frame is measured before the closed loop keeps it."""

from __future__ import annotations

import math
from typing import Any

import pytest

from fluctara.closedloop.raw_packet import (
    MAX_BEATS,
    MAX_CHANNEL_SAMPLES,
    MAX_GLUCOSE_READINGS,
    RawPacketRejected,
    refuse_unusable_packet,
)
from fluctara.contracts.frames import MAX_CHANNELS

CHANNELS = (
    "{} must be a list of at most 256 channels, each with at most 65536 finite numbers".format
)
BEATS = "rr_intervals_ms must be a list of at most 4096 finite numbers"


@pytest.mark.parametrize(
    "packet",
    [
        {},
        {"eeg_channels": None, "rr_intervals_ms": None, "hr_rr_ms": None, "sample_rate": "?"},
        {"eeg_channels": [], "ppg_channels": [[]], "hr_rr_ms": 812},
        {"eeg_channels": [[0.5, -1]] * MAX_CHANNELS, "rr_intervals_ms": [800.0] * MAX_BEATS},
        {"eeg_channels": [[0.0] * MAX_CHANNEL_SAMPLES]},
        {"cgm_readings": [{}] * MAX_GLUCOSE_READINGS},
        {"cgm_readings": "left to its reader"},
    ],
    ids=["empty", "left out", "nothing in it", "widest", "longest", "glucose", "no list"],
)
def test_a_packet_within_the_limits_is_taken(packet: dict[str, Any]) -> None:
    """Fields that are left out and those of other readers are not judged."""
    refuse_unusable_packet(packet)


@pytest.mark.parametrize(
    ("packet", "refusal"),
    [
        ({"eeg_channels": [[0.5]] * (MAX_CHANNELS + 1)}, CHANNELS("eeg_channels")),
        ({"emg_channels": [[0.0] * (MAX_CHANNEL_SAMPLES + 1)]}, CHANNELS("emg_channels")),
        ({"eeg_channels": {"0": [0.5]}}, CHANNELS("eeg_channels")),
        ({"eeg_channels": [0.5]}, CHANNELS("eeg_channels")),
        ({"eeg_channels": [["0.5"]]}, CHANNELS("eeg_channels")),
        ({"eeg_channels": [[True]]}, CHANNELS("eeg_channels")),
        ({"eeg_channels": [[math.nan]]}, CHANNELS("eeg_channels")),
        ({"eeg_channels": [[10**400]]}, CHANNELS("eeg_channels")),
        ({"rr_intervals_ms": [800.0] * (MAX_BEATS + 1)}, BEATS),
        ({"rr_intervals_ms": 800.0}, BEATS),
        ({"hr_rr_ms": math.inf}, "hr_rr_ms must be a finite number"),
        ({"hr_rr_ms": [800]}, "hr_rr_ms must be a finite number"),
        (
            {"cgm_readings": [{}] * (MAX_GLUCOSE_READINGS + 1)},
            "cgm_readings holds at most 4096 readings",
        ),
    ],
)
def test_the_refusal_names_the_field(packet: dict[str, Any], refusal: str) -> None:
    """The message is fixed: it holds no value of the packet."""
    with pytest.raises(RawPacketRejected) as rejected:
        refuse_unusable_packet(packet)
    assert rejected.value.detail == refusal


def test_a_long_field_name_is_cut() -> None:
    """The name comes from the client too."""
    with pytest.raises(RawPacketRejected) as rejected:
        refuse_unusable_packet({"x" * 5_000 + "_channels": 1})
    assert rejected.value.detail.startswith("x" * 40 + " must be")
