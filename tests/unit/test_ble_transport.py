# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ble Transport

from __future__ import annotations

from fluctara.devices.wearables.ble_transport import HAS_BLEAK


def test_has_bleak_flag():
    assert isinstance(HAS_BLEAK, bool)


def test_import_transport_class():
    from fluctara.devices.wearables.ble_transport import BLETransport

    assert BLETransport is not None


def test_transport_requires_bleak():
    if not HAS_BLEAK:
        import pytest

        from fluctara.devices.wearables.ble_transport import BLETransport

        with pytest.raises(RuntimeError, match="bleak"):
            BLETransport()
