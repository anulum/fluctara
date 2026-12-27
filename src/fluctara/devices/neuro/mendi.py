# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mendi
"""Manage local session state for the Mendi fNIRS headband.

The catalogue records this headband as ``not_integrated``. The class retains the
Bluetooth service identifier. It opens no radio link and implements no
haemoglobin payload decoder.
"""

from __future__ import annotations

from fluctara.devices._normaliser import NormaliserSession


class MendiAdapter(NormaliserSession):
    """Hold a Mendi session flag and a local subscription."""

    FNIRS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"

    def open_session(self, mac_address: str | None = None) -> None:
        """Mark the normaliser ready for payloads. This opens no link to a device."""
        del mac_address
        super().open_session()
