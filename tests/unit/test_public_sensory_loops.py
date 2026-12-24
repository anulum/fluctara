# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for deterministic closed-loop PCB routing and rhythms
"""Verify all 18 figure states, clearance invariants, and every refusal guard."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

import pytest
from tools import public_sensory_loops as loops_mod
from tools.public_sensory_content import INTERFACE_SPECS, LOOP_SPECS, MarkerPlacement
from tools.public_sensory_figure import generate_all_figures
from tools.public_sensory_loops import (
    DECISION_NODES,
    LOOP_CHOREOGRAPHY_SCHEMA,
    LOOP_RHYTHMS,
    NODE_H,
    NODE_W,
    build_loop_choreography,
    route_astar,
    scale_x_coord,
    validate_loop_choreography,
)


def _clone_chor() -> dict[str, Any]:
    return copy.deepcopy(build_loop_choreography())


def test_build_loop_choreography_is_deterministic_cached_and_clearance_clean() -> None:
    """All 5 loops route cleanly across all 18 states with zero collisions or clips."""

    first = build_loop_choreography()
    second = build_loop_choreography()
    assert first == second
    assert first["schema"] == LOOP_CHOREOGRAPHY_SCHEMA

    figs = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    validate_loop_choreography(first, figures=figs)

    # Non-default explicit figures path bypasses default cache and yields identical output.
    rebuilt = build_loop_choreography(figures=figs)
    assert rebuilt == first

    loops_map = first["loops"]
    assert isinstance(loops_map, Mapping)
    assert set(loops_map.keys()) == {loop.id for loop in LOOP_SPECS}
    assert set(LOOP_RHYTHMS.keys()) == {loop.id for loop in LOOP_SPECS}

    for loop_id, entry in loops_map.items():
        assert isinstance(entry, Mapping)
        expected_side = "right" if loop_id == "server-macro" else "left"
        assert entry["side"] == expected_side
        by_fig = entry["by_figure"]
        assert isinstance(by_fig, Mapping)
        assert set(by_fig.keys()) == {"neutral", "female", "male"}
        for by_prop in by_fig.values():
            assert isinstance(by_prop, Mapping)
            assert set(by_prop.keys()) == {"standard", "compact", "broad"}
            for by_view in by_prop.values():
                assert isinstance(by_view, Mapping)
                assert "front" in by_view

    # The two scalp-to-ear loops have distinct timing and independently editable paths.
    sleep = loops_map["sws-plas"]["by_figure"]
    theta = loops_map["theta-gamma"]["by_figure"]
    assert sleep == theta
    sleep["neutral"]["standard"]["front"]["segments"].clear()
    assert theta["neutral"]["standard"]["front"]["segments"]
    assert build_loop_choreography() == second

    assert scale_x_coord(230.0, 1.08) == 230.0
    assert scale_x_coord(330.0, 0.92) == 322.0


def test_route_preserves_a_straight_exit_after_an_equal_cost_arrival() -> None:
    """The arrival heading at (4, 3) determines whether the last step costs a turn."""
    width = loops_mod.GRID_NX
    blocked = bytearray([1]) * (width * loops_mod.GRID_NY)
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


def test_astar_unroutable_headband_and_missing_endpoint_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cover A* blocked exhaustion, bilateral arch symmetry, and unroutable errors."""

    full_blocked = bytearray(loops_mod._GRID_CELLS)
    full_blocked[:] = b"\x01" * loops_mod._GRID_CELLS
    empty_body = bytearray(loops_mod._GRID_CELLS)
    assert route_astar(full_blocked, empty_body, (0.0, 100.0), (400.0, 100.0), ()) is None

    # Exercise boundary clamping and stale-cost heap skip in route_astar.
    open_blocked = bytearray(loops_mod._GRID_CELLS)
    edge_path = route_astar(open_blocked, empty_body, (-140.0, 4.0), (-124.0, 20.0), ())
    assert edge_path is not None and len(edge_path) >= 2

    # Exercise both left->right and right->left headband arches plus polyline simplification.
    arch_lr = loops_mod._headband_arch((180.0, 90.0), (280.0, 90.0))
    arch_rl = loops_mod._headband_arch((280.0, 90.0), (180.0, 90.0))
    assert arch_lr[0] == (180.0, 90.0) and arch_lr[-1] == (280.0, 90.0)
    assert arch_rl[0] == (280.0, 90.0) and arch_rl[-1] == (180.0, 90.0)
    simplified = loops_mod._simplify_polyline([(0.0, 0.0), (5.0, 0.0), (10.0, 0.0), (10.0, 10.0)])
    assert simplified == [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]]

    # Missing source or target in placements returns None.
    assert loops_mod._route_one_loop(LOOP_SPECS[0], {}, {}, empty_body, 1.0) is None

    # Measure routing failure raises ValueError.
    minimal_placements: dict[str, MarkerPlacement] = {
        LOOP_SPECS[0].source_id: MarkerPlacement(200.0, 200.0, 32.0, 200.0, "end"),
        LOOP_SPECS[0].target_id: MarkerPlacement(260.0, 220.0, 428.0, 220.0, "start"),
    }
    monkeypatch.setattr(loops_mod, "route_astar", lambda *_a, **_kw: None)
    with pytest.raises(ValueError, match="unable to route measure segment"):
        loops_mod._route_one_loop(LOOP_SPECS[0], minimal_placements, {}, empty_body, 1.0)

    # Act routing failure raises ValueError when measure succeeds but act fails.
    calls = {"n": 0}

    def _only_measure(*_a: object, **_kw: object) -> list[tuple[float, float]] | None:
        calls["n"] += 1
        return [(200.0, 200.0), (26.0, 575.0)] if calls["n"] == 1 else None

    monkeypatch.setattr(loops_mod, "route_astar", _only_measure)
    with pytest.raises(ValueError, match="unable to route act segment"):
        loops_mod._route_one_loop(LOOP_SPECS[0], minimal_placements, {}, empty_body, 1.0)


def test_validate_loop_choreography_refuses_every_malformed_or_colliding_case() -> None:
    """Every validation guard refuses malformed schemas, bounds clips, and collisions."""

    base = _clone_chor()
    figs = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})

    with pytest.raises(ValueError, match="loop_choreography.schema"):
        validate_loop_choreography({**base, "schema": "bad"})
    with pytest.raises(ValueError, match="rhythm must be a mapping"):
        validate_loop_choreography({**base, "rhythm": []})
    with pytest.raises(ValueError, match="loops must be a mapping"):
        validate_loop_choreography({**base, "loops": []})
    with pytest.raises(ValueError, match="rhythm ids do not match"):
        validate_loop_choreography({**base, "rhythm": {"server-macro": {}}})
    with pytest.raises(ValueError, match="loops ids do not match"):
        validate_loop_choreography({**base, "loops": {"server-macro": {}}})

    bad_rhythm = _clone_chor()
    bad_rhythm["rhythm"]["rsa-01hz"] = {"caption": "   "}
    with pytest.raises(ValueError, match="illustrative caption"):
        validate_loop_choreography(bad_rhythm)

    bad_loop = _clone_chor()
    bad_loop["loops"]["rsa-01hz"] = "broken"
    with pytest.raises(ValueError, match="loop entry must be a mapping"):
        validate_loop_choreography(bad_loop)

    bad_side = _clone_chor()
    bad_side["loops"]["rsa-01hz"]["side"] = "centre"
    with pytest.raises(ValueError, match="side must be 'left' or 'right'"):
        validate_loop_choreography(bad_side)

    bad_fig = _clone_chor()
    bad_fig["loops"]["rsa-01hz"]["by_figure"] = {"neutral": {}}
    with pytest.raises(ValueError, match="neutral/female/male"):
        validate_loop_choreography(bad_fig)

    bad_prop = _clone_chor()
    bad_prop["loops"]["rsa-01hz"]["by_figure"]["neutral"] = {"standard": {}}
    with pytest.raises(ValueError, match="missing proportion routes"):
        validate_loop_choreography(bad_prop)

    bad_view = _clone_chor()
    bad_view["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"] = {"back": {}}
    with pytest.raises(ValueError, match="missing front route"):
        validate_loop_choreography(bad_view)

    bad_state = _clone_chor()
    bad_state["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"] = "bad"
    with pytest.raises(ValueError, match="state route must be a mapping"):
        validate_loop_choreography(bad_state)

    # Extra unknown view key without crash when figures provided.
    extra_view = _clone_chor()
    front_copy = copy.deepcopy(
        extra_view["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"]
    )
    extra_view["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["side"] = front_copy
    validate_loop_choreography(extra_view, figures=figs)

    # _validate_state_routes guards.
    for mut_name, mut_val, err_match in (
        ("node", "bad", "node must be"),
        ("node", [-200.0, 552.0, NODE_W, NODE_H], "clips outside viewBox"),
        ("segments", ["only-one"], "expected at least 2 routed segments"),
        ("segments", ["bad", "bad"], "every segment must be a mapping"),
        (
            "segments",
            [{"pts": [[0.0, 0.0]]}, {"pts": [[0.0, 0.0], [1.0, 1.0]]}],
            "at least 2 points",
        ),
    ):
        mut = _clone_chor()
        mut["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"][mut_name] = mut_val
        with pytest.raises(ValueError, match=err_match):
            validate_loop_choreography(mut)

    out_bounds = _clone_chor()
    out_bounds["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"]["segments"][0][
        "pts"
    ] = [[-500.0, 100.0], [0.0, 100.0]]
    with pytest.raises(ValueError, match="outside viewBox"):
        validate_loop_choreography(out_bounds)

    opp_node = _clone_chor()
    rx, ry = DECISION_NODES["right"]
    opp_node["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"]["segments"][0][
        "pts"
    ] = [[rx + 10.0, ry + 10.0], [rx + 20.0, ry + 10.0]]
    with pytest.raises(ValueError, match="enters opposite decision node"):
        validate_loop_choreography(opp_node)

    # Violating clearance to a non-involved marker (e.g., scalp-eeg on rsa-01hz).
    hit_marker = _clone_chor()
    eeg_pl = figs["neutral"].placements["front"]["scalp-eeg"]
    hit_marker["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"]["segments"][0][
        "pts"
    ] = [[eeg_pl.x, eeg_pl.y], [eeg_pl.x + 20.0, eeg_pl.y]]
    with pytest.raises(ValueError, match="violates clearance to marker 'scalp-eeg'"):
        validate_loop_choreography(hit_marker, figures=figs)


def test_route_retains_a_straight_exit_after_a_cheaper_arrival() -> None:
    """A single obstacle makes the approach direction matter at the final bend."""
    width = loops_mod.GRID_NX
    blocked = bytearray([1]) * (width * loops_mod.GRID_NY)
    for row in range(9):
        blocked[row * width : row * width + 9] = bytes(9)
    blocked[7 * width + 7] = 1
    body = bytearray(len(blocked))

    def point(x: int, y: int) -> tuple[float, float]:
        return (
            loops_mod.X_MIN + x * loops_mod.GRID_STEP,
            loops_mod.Y_MIN + y * loops_mod.GRID_STEP,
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
