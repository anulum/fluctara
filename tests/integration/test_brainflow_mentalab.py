# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mentalab Explore input and sensor streams
"""Check the installed Mentalab board descriptions through the public frame projection."""

from __future__ import annotations

import pytest
from brainflow.board_shim import BoardShim

from fluctara.devices.frames import (
    SignalFrameFactory,
    signal_frame_channels,
    signal_frame_to_device_data,
)
from fluctara.devices.neuro.brainflow_adapter import (
    describe_brainflow_presets,
    parse_brainflow_descriptor,
)
from fluctara.devices.neuro.brainflow_explore import validate_explore_transport
from fluctara.refusals import RequestRefusal


@pytest.mark.parametrize(("board", "count"), [(44, 4), (45, 8), (54, 8), (55, 32)])
def test_explore_presets_keep_physical_rows_and_units(board: int, count: int) -> None:
    """Count an electrode once and keep orientation and environment separate."""
    eeg, motion, environment = describe_brainflow_presets(board)
    assert [(p.preset, p.sample_rate_hz) for p in (eeg, motion, environment)] == [
        (0, 250),
        (1, 20),
        (2, 1),
    ]
    assert eeg.row_indices == (*range(1, count + 1), count + 3)
    assert all(c.body_site is None for c in eeg.channels)
    assert [(c.measure_id, c.unit_ucum) for c in eeg.channels] == [
        ("eeg.potential", "uV")
    ] * count + [("event.marker", "1")]
    assert motion.row_indices == (*range(1, 10), 11)
    assert [(c.measure_id, c.unit_ucum) for c in motion.channels] == (
        [("imu.acceleration", "m[g]")] * 3
        + [("imu.angular_velocity", "10*-3.deg/s")] * 3
        + [("imu.magnetic_flux_density", "mG")] * 3
        + [("event.marker", "1")]
    )
    assert {
        r: (c.measure_id, c.unit_ucum)
        for r, c in zip(environment.row_indices, environment.channels, strict=True)
    } == {
        1: ("device.temperature", "Cel"),
        2: ("device.battery_charge", "%"),
        3: ("ambient.illuminance", "lx"),
        5: ("event.marker", "1"),
    }
    for preset in (0, 1, 2):
        assert (
            parse_brainflow_descriptor(
                preset,
                BoardShim.get_board_descr(board, preset),
                board_id=board,
                installed_version="unknown",
            )
            is None
        )


def test_explore_environment_is_not_skin_temperature_and_motion_keeps_scale() -> None:
    """Preserve native samples in the canonical frame and project the usual motion units."""
    _, motion, environment = describe_brainflow_presets(44)
    for stream, values in [
        (motion, [61.0, -122.0, 0.0, 8750.0, -17500.0, 0.0, -1.52, 3.04, 0.0, 0.0, 0.0]),
        (environment, [26.0, 82.0, 120.0, 0.0, 0.0]),
    ]:
        factory = SignalFrameFactory(
            stream_id="explore",
            source_id="explore",
            source_kind="brainflow.playback.multimodal",
            channels=stream.channels,
            sample_rate_hz=stream.sample_rate_hz,
            epoch_id="explore-test",
            simulated=True,
        )
        frame = factory.build([[values[r - 1]] for r in stream.row_indices], ticks=1, sequence=1)
        payload = signal_frame_to_device_data(frame)
        assert signal_frame_channels(frame) == [[values[r - 1]] for r in stream.row_indices]
        assert not payload["eeg_channels"]
        if stream is motion:
            assert payload["accel_channels"] == [[0.061], [-0.122], [0.0]]
            assert payload["gyro_channels"] == [[8.75], [-17.5], [0.0]]
            assert payload["magnetometer_channels"] == [[-1.52], [3.04], [0.0]]
        else:
            assert "temperature_channels" not in payload
            assert payload["device_temperature_channels"] == [[26.0]]
            assert payload["light_channels"] == [[120.0]]
            assert payload["battery_channels"] == [[82.0]]


@pytest.mark.parametrize("board", [44, 45, 54, 55])
def test_explore_assigns_one_role_per_electrode(board: int) -> None:
    """Apply roles only to physical inputs, never to status or orientation."""
    default = BoardShim.get_board_descr(board, 0)
    layout = parse_brainflow_descriptor(
        0, default, board_id=board, exg_montage={1: "emg", 2: "ecg"}
    )
    assert layout is not None
    assert [c.measure_id for c in layout.channels[:3]] == [
        "emg.potential",
        "ecg.potential",
        "eeg.potential",
    ]
    assert len(set(layout.row_indices)) == len(default["eeg_channels"]) + 1
    for preset, row in [(0, default["other_channels"][0]), (1, 1), (2, 3)]:
        with pytest.raises(ValueError, match="does not support"):
            parse_brainflow_descriptor(
                preset,
                BoardShim.get_board_descr(board, preset),
                board_id=board,
                exg_montage={row: "emg"},
            )


def test_explore_requires_a_selected_bluetooth_unit() -> None:
    """Refuse accidental name discovery and never echo an address in a refusal."""
    address = "02:1b:2C:3d:4E:5f"
    validate_explore_transport(None, address)
    for value in (
        None,
        "",
        " ",
        "Explore",
        address + " ",
        address.replace(":", "-"),
        address[:-1] + "G",
    ):
        with pytest.raises(RequestRefusal, match="paired Bluetooth MAC address") as exc:
            validate_explore_transport(None, value)
        assert address not in str(exc.value)
    with pytest.raises(RequestRefusal, match="serial port"):
        validate_explore_transport("COM7", address)


@pytest.mark.parametrize("presets", [{0}, {0, 1}, {0, 2}])
def test_explore_recordings_do_not_invent_missing_streams(presets: set[int]) -> None:
    """Missing packets must not turn into a claim of measured light or motion."""
    layouts = describe_brainflow_presets(55, presets=presets)
    assert {layout.preset for layout in layouts} == presets
    measures = {c.measure_id for layout in layouts for c in layout.channels}
    assert ("ambient.illuminance" in measures) == (2 in presets)
    assert ("imu.acceleration" in measures) == (1 in presets)
