# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Focuscalm
"""FocusCalm headband adapter.

The catalogue records no way to reach a FocusCalm from this server: the headband publishes no
device protocol and no BrainFlow board carries it, so the entry has no board and the
integration status is ``not_integrated``. The class stays as the place a real adapter would
go, and :meth:`connect` refuses with what the catalogue requires rather than opening
BrainFlow's synthetic board under the headband's name.
"""

from __future__ import annotations

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter


class FocusCalmAdapter(BrainFlowAdapter):
    """FocusCalm headband; refuses to connect while the catalogue records no path to it."""

    def __init__(self, device_info: DeviceInfo):
        """Hold the catalogue entry this adapter would use once a path exists."""
        super().__init__(device_info)
