# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""FocusCalm EEG adapter — uses BrainFlow board ID 44."""

from __future__ import annotations

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter


class FocusCalmAdapter(BrainFlowAdapter):
    """FocusCalm headband via BrainFlow (board 44, 512 Hz, 2 channels)."""

    def __init__(self, device_info: DeviceInfo):
        super().__init__(device_info)
