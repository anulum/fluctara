# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generic Hr
"""Generic BLE Heart Rate adapter — works with Apple Watch, Polar, Garmin, etc."""

from __future__ import annotations

from fluctara.devices.wearables.base import WearableAdapter


class GenericHRAdapter(WearableAdapter):
    """Any device that exposes the standard Bluetooth Heart Rate Service."""
