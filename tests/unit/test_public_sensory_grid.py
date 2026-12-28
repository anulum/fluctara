# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensory routing grid tests
"""Exercise the public SVG route planner on constrained and anatomical paths."""

from __future__ import annotations

import pytest
from tools import public_sensory_grid as grid
from tools.public_sensory_content import INTERFACE_SPECS, LOOP_SPECS
from tools.public_sensory_figure import generate_all_figures
from tools.public_sensory_grid import GRID_STEP, route_astar
from tools.public_sensory_loops import build_loop_choreography


def test_route_preserves_a_straight_exit_after_an_equal_cost_arrival() -> None:
    """The arrival heading at (4, 3) determines whether the last step costs a turn."""
    width = grid.GRID_NX
    blocked = bytearray([1]) * (width * grid.GRID_NY)
    for y in range(6):
        blocked[y * width : y * width + 6] = bytes(6)
    blocked[4 * width + 4] = 1
    body = bytearray(len(blocked))

    assert route_astar(blocked, body, (-140.0, 4.0), (-120.0, 20.0), []) == [
        (-140.0, 4.0),
        (-136.0, 4.0),
        (-132.0, 8.0),
        (-128.0, 12.0),
        (-124.0, 16.0),
        (-120.0, 20.0),
    ]


def test_astar_refuses_an_enclosed_start_and_routes_along_the_grid_edge() -> None:
    """Closed cells prevent departure and open boundary cells permit a diagonal path."""
    cells = grid.GRID_NX * grid.GRID_NY
    blocked = bytearray([1]) * cells
    empty = bytearray(cells)
    assert route_astar(blocked, empty, (0.0, 100.0), (400.0, 100.0), ()) is None
    edge = route_astar(empty, empty, (-140.0, 4.0), (-124.0, 20.0), ())
    assert edge == [(-140.0 + i * GRID_STEP, 4.0 + i * GRID_STEP) for i in range(5)]


def test_route_retains_a_straight_exit_after_a_cheaper_arrival() -> None:
    """A single obstacle makes the approach direction matter at the final bend."""
    width = grid.GRID_NX
    blocked = bytearray([1]) * (width * grid.GRID_NY)
    for row in range(9):
        blocked[row * width : row * width + 9] = bytes(9)
    blocked[7 * width + 7] = 1
    body = bytearray(len(blocked))

    def point(x: int, y: int) -> tuple[float, float]:
        """Convert a grid cell to figure coordinates."""
        return (
            grid.X_MIN + x * grid.GRID_STEP,
            grid.Y_MIN + y * grid.GRID_STEP,
        )

    start, goal = point(0, 0), point(8, 8)
    # Going diagonally to (6, 6) first would need three turns instead of two.
    assert route_astar(blocked, body, start, goal, ()) == [
        start,
        *(point(i, i + 1) for i in range(8)),
        goal,
    ]
    assert route_astar(blocked, body, start, goal, [(7, 7)]) == [point(i, i) for i in range(9)]
    assert route_astar(blocked, body, goal, goal, ()) == [goal]


def test_anatomical_grid_keeps_the_alternative_track_off_the_belt_path() -> None:
    """Reuse the real front view and mark the existing belt and output traces."""
    figures = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    figure = figures["neutral"]
    sites = figure.placements["front"]
    body = grid.silhouette_grid(figure.silhouette_front, 1.0)
    saved = bytes(body)
    loop = next(spec for spec in LOOP_SPECS if spec.id == "breath-pacer")
    assert loop.secondary_source_id
    labels = {spec.id: spec.short_label for spec in INTERFACE_SPECS}
    blocked = grid.blocked_grid(sites, labels, frozenset({loop.secondary_source_id}), 1.0)
    paths = build_loop_choreography()["loops"]
    assert isinstance(paths, dict)
    state = paths[loop.id]["by_figure"]["neutral"]["standard"]["front"]
    belt, acoustic, cue = state["segments"]
    port = (state["port"][0], state["port"][1])
    costs = grid.alternative_grid(body, [belt, cue], port)
    assert saved == body and costs != body
    origin = grid.scaled_endpoints(sites[loop.secondary_source_id], 1.0)[0]
    free = grid.free_cells(*origin, 16) + grid.free_cells(*port, 10)
    path = route_astar(blocked, costs, origin, port, free)
    assert path is not None
    assert path[0] == grid.snap(origin) and path[-1] == grid.snap(port)
    assert [cell for cell in path if list(cell) in acoustic["pts"]] == [
        tuple(cell) for cell in acoustic["pts"]
    ]
    assert not set(path[:-4]).intersection(tuple(pt) for pt in belt["pts"][:-1])


@pytest.mark.parametrize(
    "points",
    [
        None,
        [],
        [[228, 300]],
        [[228, 300], [True, 240]],
        [[228, 300], [float("nan"), 240]],
        [[228, 300], [627, 240]],
    ],
)
def test_alternative_grid_rejects_invalid_obstacles_before_sampling(points: object) -> None:
    """An incomplete trace must not silently leave a clear path for the second input."""
    figure = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})["neutral"]
    body = grid.silhouette_grid(figure.silhouette_front, 1.0)
    saved = bytes(body)
    paths = build_loop_choreography()["loops"]
    assert isinstance(paths, dict)
    state = paths["breath-pacer"]["by_figure"]["neutral"]["standard"]["front"]
    belt, _, cue = state["segments"]
    port = (state["port"][0], state["port"][1])
    with pytest.raises(ValueError, match="alternative route"):
        grid.alternative_grid(body, [cue, {**belt, "pts": points}], port)
    assert body == saved
