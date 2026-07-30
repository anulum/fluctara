# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared Contracts
"""Versioned cross-runtime contracts owned by the Fluctara core."""

from fluctara.contracts.frames import (
    FRAME_SCHEMA_V1,
    EventFrame,
    FeatureFrame,
    SignalFrame,
    adapt_legacy_sensor_reading,
    parse_frame,
)

__all__ = [
    "FRAME_SCHEMA_V1",
    "EventFrame",
    "FeatureFrame",
    "SignalFrame",
    "adapt_legacy_sensor_reading",
    "parse_frame",
]
