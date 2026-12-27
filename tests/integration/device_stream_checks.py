# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Synthetic device samples on the wire
"""Check the same catalogue and signal guarantees over HTTP and WebSocket."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType


def assert_eeg_sample(sample: Mapping[str, Any], device_id: str) -> None:
    """Require a complete, finite batch from the requested synthetic EEG source."""
    profile = DEVICE_CATALOG[DeviceType.SYNTHETIC_EEG]
    assert sample["device_id"] == device_id
    assert math.isfinite(sample["timestamp"]) and sample["timestamp"] > 0
    assert sample["sample_rate"] == profile.sample_rate
    channels = sample["eeg_channels"]
    assert len(channels) == len(profile.eeg_channels)
    for row in channels:
        assert len(row) == len(channels[0]) > 1
        assert all(math.isfinite(value) for value in row)
        assert min(row) < max(row)
