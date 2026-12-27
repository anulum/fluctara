# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL runtime settings
"""Check that hosted runtimes refuse local streams before checking driver availability."""

from __future__ import annotations

import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.neuro.lsl_adapter import LslAdapter, LslStimulusOutlet
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from fluctara.devices.neuro.lsl_profiles import acquire_lsl_profile_window
from tests.device_driver_installation import check_installation


@pytest.mark.parametrize(
    ("production", "local"), [("0", "0"), ("1", "1")], ids=["disabled", "hosted"]
)
def test_acquisition_requires_a_local_runtime(tmp_path: Path, production: str, local: str) -> None:
    """Hosted production must still refuse hardware if the local setting is enabled."""
    check_installation(
        tmp_path,
        "absent",
        __file__,
        driver="pylsl",
        timeout=120,
        FLUCTARA_PRODUCTION=production,
        FLUCTARA_LOCAL_HARDWARE_ENABLED=local,
    )


if __name__ == "__main__":
    assert find_spec("pylsl") is None
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        acquire_lsl_profile_window("any-source")
    for inlet in (LslAdapter(), LslMarkersAdapter()):
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            inlet.connect()
        assert not inlet.is_connected
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        LslStimulusOutlet().open()
    assert "pylsl" not in sys.modules
