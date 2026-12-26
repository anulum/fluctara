# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Electrode sites of BrainFlow boards whose montage the hardware fixes
"""Fixed-montage boards label their EEG channels; boards the user wires do not.

The cited sites are pinned to the audited BrainFlow release: the installed BrainFlow must be
:data:`AUDITED_BRAINFLOW_VERSION`, and its own board descriptions must name the same sites in
the same order.
"""

from __future__ import annotations

import time

import pytest
from brainflow.board_shim import BoardIds, BoardShim

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.frames import FIXED_MONTAGE_PLACEMENT, SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.brainflow_adapter import (
    AUDITED_BRAINFLOW_VERSION,
    FIXED_MONTAGE_EEG_SITES,
    INSTALLED_BRAINFLOW_VERSION,
    BrainFlowAdapter,
    fixed_montage_sites,
    parse_brainflow_descriptor,
)
from fluctara.refusals import RequestRefusal

FIXED = (
    BoardIds.BRAINBIT_BOARD,
    BoardIds.BRAINBIT_BLED_BOARD,
    BoardIds.UNICORN_BOARD,
    BoardIds.MUSE_2016_BOARD,
    BoardIds.MUSE_2016_BLED_BOARD,
    BoardIds.MUSE_S_BLED_BOARD,
    BoardIds.MUSE_2_BLED_BOARD,
    BoardIds.CROWN_BOARD,
    BoardIds.ENOPHONE_BOARD,
    BoardIds.MUSE_2_BOARD,
    BoardIds.MUSE_S_BOARD,
    BoardIds.MUSE_S_ATHENA_BOARD,
)


NOTIONS = (BoardIds.NOTION_1_BOARD, BoardIds.NOTION_2_BOARD)


def test_the_cited_sites_are_the_audited_brainflow_board_descriptions() -> None:
    """Every cited board's sites equal BrainFlow 5.24.0's own ``eeg_names``, in order."""
    assert INSTALLED_BRAINFLOW_VERSION == AUDITED_BRAINFLOW_VERSION
    assert set(FIXED_MONTAGE_EEG_SITES) == {board.value for board in (*FIXED, *NOTIONS)}
    for board in (*FIXED, *NOTIONS):
        assert list(FIXED_MONTAGE_EEG_SITES[board.value]) == BoardShim.get_eeg_names(board.value)
        assert len(FIXED_MONTAGE_EEG_SITES[board.value]) == len(
            BoardShim.get_eeg_channels(board.value)
        )


@pytest.mark.parametrize(
    "board", [BoardIds.CYTON_BOARD, BoardIds.CYTON_DAISY_BOARD, BoardIds.GANGLION_BOARD]
)
def test_boards_the_user_wires_carry_no_site(board: BoardIds) -> None:
    """Cyton and Daisy list only OpenBCI's default montage; Ganglion lists none."""
    assert board.value not in FIXED_MONTAGE_EEG_SITES
    layout = parse_brainflow_descriptor(
        0, BoardShim.get_board_descr(board.value), board_id=board.value
    )
    assert layout is not None
    assert all(channel.body_site is None for channel in layout.channels)


@pytest.mark.parametrize("board", FIXED, ids=lambda b: b.name)
def test_a_fixed_montage_board_labels_its_eeg_rows_in_order(board: BoardIds) -> None:
    """EEG rows take the cited sites in row order; other rows carry none."""
    layout = parse_brainflow_descriptor(
        0, BoardShim.get_board_descr(board.value), board_id=board.value
    )
    assert layout is not None
    eeg = [c for c in layout.channels if c.measure_id == "eeg.potential"]
    assert tuple(c.body_site for c in eeg) == FIXED_MONTAGE_EEG_SITES[board.value]
    assert all(c.body_site is None for c in layout.channels if c.measure_id != "eeg.potential")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("eeg_channels", [2, 1, 3, 4]),
        ("eeg_channels", [1, 2, 3, 5]),
        ("eeg_channels", [1, 2, -1, 3, 4]),
        ("eeg_names", "AF7,TP9,AF8,TP10"),
    ],
)
def test_conflicting_muse_montage_keeps_the_signals_without_sites(key: str, value: object) -> None:
    """A descriptor with four rows can still disagree with the headset wiring."""
    board_id = BoardIds.MUSE_2_BOARD.value
    descr = BoardShim.get_board_descr(board_id)
    descr[key] = value
    layout = parse_brainflow_descriptor(0, descr, board_id=board_id)
    assert layout is not None
    eeg = [c for c in layout.channels if c.measure_id == "eeg.potential"]
    assert [c.channel_id for c in eeg] == [
        f"eeg.channel.{row}" for row in descr["eeg_channels"] if row >= 0
    ]
    assert all(c.body_site is None for c in eeg)


def test_a_descriptor_with_another_row_count_gets_no_site() -> None:
    """A descriptor that differs from the audited montage never mislabels an electrode."""
    assert fixed_montage_sites(BoardIds.MUSE_2_BOARD.value, [1, 2, 3]) == {}
    assert fixed_montage_sites(None, [1, 2, 3, 4]) == {}
    assert fixed_montage_sites(BoardIds.MUSE_2_BOARD.value, [1, 2, 3, 4]) == {
        1: "TP9",
        2: "AF7",
        3: "AF8",
        4: "TP10",
    }


def test_a_frame_carries_the_site_as_a_fixed_montage_body_site() -> None:
    """The site reaches the canonical frame's channel descriptor, with its placement."""
    factory = SignalFrameFactory(
        stream_id="eeg:muse",
        source_id="eeg:muse",
        source_kind="brainflow.eeg",
        channels=[
            SignalChannel("eeg.channel.1", "eeg.potential", "uV", body_site="TP9"),
            SignalChannel("eeg.channel.2", "eeg.potential", "uV"),
        ],
        sample_rate_hz=256.0,
        epoch_id="epoch-muse",
        simulated=False,
    )
    frame = factory.build([[1.0, 2.0], [3.0, 4.0]], ticks=time.monotonic_ns(), sequence=1)
    first, second = frame.channels
    assert first.body_site is not None
    assert (first.body_site.site_id, first.body_site.placement) == ("TP9", FIXED_MONTAGE_PLACEMENT)
    assert second.body_site is None


@pytest.mark.parametrize("board", NOTIONS)
def test_notion_rows_are_identifiable_but_do_not_inherit_crown_units(board: BoardIds) -> None:
    """Equal row counts across three headsets must not imply common positions or units."""
    descriptor = BoardShim.get_board_descr(board.value)
    rows = descriptor["eeg_channels"]
    sites = fixed_montage_sites(board.value, rows)
    assert sites == dict(zip(rows, BoardShim.get_eeg_names(board.value), strict=True))
    assert fixed_montage_sites(board.value, rows[::-1]) == {}
    assert parse_brainflow_descriptor(0, descriptor, board_id=board.value) is None
    assert parse_brainflow_descriptor(0, descriptor, board_id=BoardIds.CROWN_BOARD.value) is None


def test_crown_requires_its_own_clock_and_montage() -> None:
    """A Notion rate or montage must not leak into a nominal Crown descriptor."""
    crown = BoardIds.CROWN_BOARD.value
    descriptor = BoardShim.get_board_descr(crown)
    notion = BoardShim.get_board_descr(BoardIds.NOTION_1_BOARD.value)
    for key in ("name", "sampling_rate", "eeg_names"):
        changed = descriptor | {key: notion[key]}
        assert parse_brainflow_descriptor(0, changed, board_id=crown) is None
    assert parse_brainflow_descriptor(1, descriptor, board_id=crown) is None


def test_crown_does_not_accept_ignored_selectors() -> None:
    """Check the real connection plan without opening the OSC listener."""
    adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.NEUROSITY_CROWN])
    (layout,) = adapter.connection_layouts()
    assert layout.sample_rate_hz == 256
    assert layout.row_indices == (*range(1, 9), 11)
    with pytest.raises(RequestRefusal, match="Crown"):
        adapter.connection_layouts(serial_port="COM7")
    with pytest.raises(RequestRefusal, match="Crown"):
        adapter.connection_layouts(mac_address="00:11:22:33:44:55")
