# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — What BrainFlow answers for every board
"""BrainFlow's own board descriptions have the shape that the adapter relies on."""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from brainflow.board_shim import BoardIds, BoardShim
from brainflow.exit_codes import BrainFlowError

BOARDS = [board for board in BoardIds if board is not BoardIds.NO_BOARD]


@pytest.mark.parametrize("board", BOARDS, ids=[board.name for board in BOARDS])
def test_every_board_lists_its_presets_and_describes_each(board: BoardIds) -> None:
    """The presets are a list of whole numbers and each description is a mapping."""
    presets = BoardShim.get_board_presets(board.value)
    assert isinstance(presets, list) and presets
    assert all(type(preset) is int for preset in presets)
    for preset in presets:
        assert isinstance(BoardShim.get_board_descr(board.value, preset), Mapping)


def test_the_member_that_names_no_board_is_refused() -> None:
    """It raises, so the adapter meets its error path and never an answer of another shape."""
    with pytest.raises(BrainFlowError):
        BoardShim.get_board_presets(BoardIds.NO_BOARD.value)
    with pytest.raises(BrainFlowError):
        BoardShim.get_board_descr(BoardIds.NO_BOARD.value, 0)
