# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Emotiv
"""Manage local session state for Emotiv EPOC X and Insight.

The catalogue records both headsets as ``not_integrated``. The class keeps the
Cortex URL and the environment settings for its key pair. It opens no
WebSocket and implements no Cortex payload decoder.
"""

from __future__ import annotations

import os

from fluctara.devices._normaliser import NormaliserSession
from fluctara.devices.catalog import DeviceInfo


class EmotivAdapter(NormaliserSession):
    """Hold a Cortex session flag and a local subscription."""

    CORTEX_URL = "wss://localhost:6868"

    def __init__(self, device_info: DeviceInfo) -> None:
        """Read the ``EMOTIV_*`` settings without starting a Cortex client."""
        super().__init__(device_info)
        self._client_id = os.environ.get("EMOTIV_CLIENT_ID", "")
        self._client_secret = os.environ.get("EMOTIV_CLIENT_SECRET", "")
