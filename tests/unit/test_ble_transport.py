# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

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
