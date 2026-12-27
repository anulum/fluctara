# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL optional driver
"""Exercise device imports on an installation with NumPy, the frame schema and no LSL driver."""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

from fluctara.devices.extras import INSTALL_DEVICE_PACKAGES
from fluctara.devices.neuro import lsl_adapter, lsl_markers


def test_missing_pylsl_refuses_inlets(tmp_path: Path) -> None:
    """Both inlets and the paired outlet must refuse a missing driver."""
    import numpy

    from tests.device_frame_installation import run_frame_script

    # The neuro package also exports its NumPy-based signal generators.
    (tmp_path / "numpy").symlink_to(Path(numpy.__file__).parent, target_is_directory=True)
    run_frame_script(tmp_path, __file__)


if __name__ == "__main__":
    assert find_spec("pylsl") is None
    assert not lsl_adapter.HAS_PYLSL
    assert not lsl_markers.HAS_PYLSL
    for inlet in (lsl_adapter.LslAdapter(), lsl_markers.LslMarkersAdapter()):
        try:
            inlet.connect()
        except RuntimeError as exc:
            assert str(exc) == f"pylsl not installed. {INSTALL_DEVICE_PACKAGES}"
        else:
            raise AssertionError("The inlet accepted a missing driver")
        inlet.disconnect()
        assert not inlet.is_connected
        assert not inlet.is_streaming

    publisher = lsl_adapter.LslStimulusOutlet()
    try:
        publisher.open()
    except RuntimeError as exc:
        assert str(exc) == f"pylsl not installed. {INSTALL_DEVICE_PACKAGES}"
    else:
        raise AssertionError("The outlet accepted a missing driver")
    assert not publisher.is_open
