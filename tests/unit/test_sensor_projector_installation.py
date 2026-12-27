# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensor projector installation tests
"""Exercise engine selection in fresh Python interpreters with distinct import paths."""

from __future__ import annotations

import sys
from importlib.util import find_spec
from pathlib import Path

from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.sensor_projector import SensorProjectorBridge


def test_missing_engine_selects_reference(tmp_path: Path) -> None:
    """An installation without the engine still projects signal frames by default."""
    from tests.device_frame_installation import run_frame_script

    run_frame_script(tmp_path, __file__, "absent")


def test_installed_namespace_without_projector_refuses_native(tmp_path: Path) -> None:
    """An incomplete installation requires an explicit choice of the reference backend."""
    from tests.device_frame_installation import run_frame_script

    (tmp_path / "fluctara_engine").mkdir()
    run_frame_script(tmp_path, __file__, "namespace")


def _check_installation(installation: str) -> None:
    """Verify discovery, selection and projection in the isolated installation."""
    spec = find_spec("fluctara_engine")
    if installation == "namespace":
        assert spec is not None and spec.origin is None
        try:
            SensorProjectorBridge()
        except RuntimeError as error:
            assert "fluctara_engine.RustSensorProjector unavailable" in str(error)
            assert "maturin develop" in str(error)
        else:
            raise AssertionError("An incomplete engine silently selected a projector")
        projector = SensorProjectorBridge(prefer_rust=False)
    else:
        assert installation == "absent" and spec is None
        projector = SensorProjectorBridge()
    assert not projector.has_rust
    assert projector.backend_name == "python-reference-sensor-projector-v1"
    frame = SignalFrameFactory(
        stream_id="ble.rr",
        source_id="polar-1",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.ibi", "s")],
        sample_rate_hz=1,
        epoch_id="ep-1",
        simulated=True,
    ).build([[0.80, 0.82, 0.85]], ticks=100, sequence=1)
    result = projector.ingest_frame(frame)
    assert result["stream_id"] == frame.stream_id
    assert result["channels"][0]["resolved_mode"] == "interval_beat_to_phase"
    assert result["channels"][0]["amplitude"] == 850.0


if __name__ == "__main__":
    _check_installation(sys.argv[1])
