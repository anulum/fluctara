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
from dataclasses import replace
from typing import Any

import pytest
from tools.public_sensory_anatomy import PROPORTION_MODES
from tools.public_sensory_content import INTERFACE_SPECS, LOOP_SPECS
from tools.public_sensory_figure import generate_all_figures
from tools.public_sensory_loops import (
    DECISION_NODES,
    GRID_STEP,
    LOOP_CHOREOGRAPHY_SCHEMA,
    LOOP_RHYTHMS,
    NODE_H,
    NODE_W,
    build_loop_choreography,
    scale_x_coord,
    validate_loop_choreography,
)


def _clone_chor() -> dict[str, Any]:
    """Return a separate copy of the loop choreography for mutation tests."""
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


def test_ear_branches_start_at_the_near_ear_for_both_controller_sides() -> None:
    """A real headband route crosses above the scalp and ends on the far ear."""
    figures = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    marker = figures["neutral"].placements["front"]["ears-audio"]
    assert marker.x2 is not None and marker.y2 is not None
    left, right = [marker.x, marker.y], [marker.x2, marker.y2]
    paths = _clone_chor()["loops"]
    for loop, start, end in (("server-macro", right, left), ("sws-plas", left, right)):
        route = paths[loop]["by_figure"]["neutral"]["standard"]["front"]
        span = route["segments"][-1]
        assert span["to"] == "ears-audio"
        assert span["branch_from"] == span["pts"][0] == start
        assert span["pts"][-1] == end
        assert (
            min(y for _, y in span["pts"]) < figures["neutral"].placements["front"]["scalp-eeg"].y
        )


@pytest.mark.parametrize("stage", ["measure", "act"])
def test_choreography_refuses_an_endpoint_enclosed_by_labels(stage: str) -> None:
    """Real label collisions can enclose the sensor or the nearer of the two ears."""
    figures = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    neutral = figures["neutral"]
    front = dict(neutral.placements["front"])
    if stage == "measure":
        x, y = front["chest-ecg"].x, front["chest-ecg"].y
    else:
        ear = front["ears-audio"]
        assert ear.x2 is not None and ear.y2 is not None
        x, y = ear.x2, ear.y2
    for site, offset in (("forehead-fnirs", -12.0), ("forehead-ppg", 12.0)):
        front[site] = replace(front[site], lx=x - 44, ly=y + offset, align="start")
    figures["neutral"] = replace(
        neutral, placements={"front": front, "back": neutral.placements["back"]}
    )
    with pytest.raises(ValueError, match=f"server-macro.*unable to route {stage} segment"):
        build_loop_choreography(figures=figures, proportions=PROPORTION_MODES[:1])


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

    # The exported views must agree with the schema and available endpoints.
    extra_view = _clone_chor()
    front_copy = copy.deepcopy(
        extra_view["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"]
    )
    extra_view["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["side"] = front_copy
    with pytest.raises(ValueError, match="views"):
        validate_loop_choreography(extra_view, figures=figs)

    missing_back = _clone_chor()
    del missing_back["loops"]["sws-plas"]["by_figure"]["neutral"]["standard"]["back"]
    with pytest.raises(ValueError, match="views"):
        validate_loop_choreography(missing_back, figures=figs)

    # Malformed controllers and segment lists.
    for mut_name, mut_val, err_match in (
        ("node", "bad", "node must be"),
        ("node", [False, 552, NODE_W, NODE_H], "node must use numbers"),
        ("node", [-124, 552, NODE_W, NODE_H], "measurement port"),
        ("port", [50, 575], "measurement port"),
        ("decision_pos", {"x": 200, "y": 575}, "measurement port"),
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


def test_breath_pacer_routes_both_alternative_inputs_to_one_controller() -> None:
    """Both front markers lead to the same decision with one outgoing visual cue."""
    figures = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    choreography = _clone_chor()
    validate_loop_choreography(choreography, figures=figures)
    paths = choreography["loops"]["breath-pacer"]["by_figure"]
    for variant, figure in figures.items():
        for proportion in PROPORTION_MODES:
            views = paths[variant][proportion.id]
            assert set(views) == {"front"}
            route = views["front"]
            segments = route["segments"]
            assert [s["kind"] for s in segments] == ["measure", "measure", "act"]
            assert segments[2]["to"] == "eyes-visual"
            for segment, source in zip(segments[:2], ("chest-breath", "mouth-breath"), strict=True):
                marker = figure.placements["front"][source]
                expected = (scale_x_coord(marker.x, proportion.scale_x), marker.y)
                assert segment["pts"][0] == pytest.approx(expected, abs=GRID_STEP / 2)
                assert segment["pts"][-1] == pytest.approx(route["port"], abs=GRID_STEP / 2)
                assert segment["stage"] == 0 and segment["to"] == "node"
                assert segment["arrow"] is True and segment["branch_from"] is None


@pytest.mark.parametrize(
    "fault", ["missing", "extra", "role", "source", "arrival", "branch", "order"]
)
def test_export_rejects_inconsistent_breath_inputs(fault: str) -> None:
    """Keep the belt and acoustic alternatives distinct and attached to the correct anatomy."""
    chor = _clone_chor()
    states = chor["loops"]["breath-pacer"]["by_figure"]["female"]["compact"]
    segments = states["front"]["segments"]
    if fault == "missing":
        segments[:] = [segments[0], segments[-1]]
    elif fault == "extra":
        segments.insert(2, copy.deepcopy(segments[0]))
    elif fault == "role":
        segments[0]["stage"] = False
    elif fault == "source":
        segments[0]["pts"][0] = [230.0, 350.0]
    elif fault == "arrival":
        segments[0]["pts"][-1] = [42.0, 581.0]
    elif fault == "branch":
        del segments[0]["branch_from"]
    else:
        segments[:2] = reversed(segments[:2])
    with pytest.raises(ValueError, match="measurement"):
        validate_loop_choreography(chor)


def test_shared_route_cache_distinguishes_alternative_measurements() -> None:
    """A second source changes the routing problem even if all other endpoints match."""
    variants = tuple(
        replace(loop, secondary_source_id="mouth-breath") if loop.id == "theta-gamma" else loop
        for loop in LOOP_SPECS
    )
    generated = build_loop_choreography(loops=variants, proportions=PROPORTION_MODES[:1])
    routes = generated["loops"]
    assert isinstance(routes, dict)
    key = PROPORTION_MODES[0].id
    for name, count in (("theta-gamma", 2), ("sws-plas", 1)):
        front = routes[name]["by_figure"]["neutral"][key]["front"]
        assert sum(segment["stage"] == 0 for segment in front["segments"]) == count


@pytest.mark.parametrize(
    "fault", ["missing", "extra", "target", "origin", "endpoint", "branch", "detached", "kind"]
)
def test_choreography_rejects_detached_or_misdirected_outputs(fault: str) -> None:
    """Every output belongs to its declared actuator and connects to the signal tree."""
    chor = _clone_chor()
    route = chor["loops"]["rsa-01hz"]["by_figure"]["neutral"]["standard"]["front"]
    segments = route["segments"]
    if fault == "missing":
        segments.pop()
    elif fault == "extra":
        segments.append(copy.deepcopy(segments[-1]))
    elif fault == "target":
        segments[1]["to"] = "eyes-visual"
    elif fault == "origin":
        segments[1]["pts"][0] = [10.0, 570.0]
    elif fault == "endpoint":
        segments[-1]["pts"][-1] = [260.0, 110.0]
    elif fault == "branch":
        del segments[1]["branch_from"]
    elif fault == "detached":
        segments[2]["pts"][0] = segments[2]["branch_from"] = [175.0, 330.0]
    else:
        segments[2]["kind"] = "act"
    with pytest.raises(ValueError, match="output"):
        validate_loop_choreography(chor)


@pytest.mark.parametrize("point", [[0], [1, True], [None, 42], [float("nan"), 150]])
def test_choreography_rejects_malformed_points_before_sampling(point: list[object]) -> None:
    """Reject invalid geometry at the export boundary with a route-specific error."""
    chor = _clone_chor()
    state = chor["loops"]["breath-pacer"]["by_figure"]["male"]["broad"]["front"]
    state["segments"][0]["pts"][1] = point
    with pytest.raises(ValueError, match="route point"):
        validate_loop_choreography(chor)


def test_route_clearance_is_continuous_between_grid_points() -> None:
    """A four-unit line can graze a marker with both ends outside its clearance."""
    figures = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    centre = figures["neutral"].placements["front"]["chest-motion"]
    chor = _clone_chor()
    path = chor["loops"]["breath-pacer"]["by_figure"]["neutral"]["standard"]["front"]
    pts = path["segments"][0]["pts"]
    pts[1:1] = [[centre.x + 2, centre.y + 5], [centre.x - 2, centre.y + 5], [222, 280]]
    validate_loop_choreography(chor, figures=figures)
    pts[1][1] = pts[2][1] = centre.y + 4.9
    with pytest.raises(ValueError, match="violates clearance to marker 'chest-motion'"):
        validate_loop_choreography(chor, figures=figures)


def test_repeated_waypoint_preserves_exact_clearance() -> None:
    """A pause on the five-unit boundary is valid, a point just inside is not."""
    figures = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    centre = figures["neutral"].placements["front"]["chest-motion"]
    chor = _clone_chor()
    state = chor["loops"]["breath-pacer"]["by_figure"]["neutral"]["standard"]["front"]
    pts = state["segments"][0]["pts"]
    # The offset is a 3-4-5 triangle. Both incident edges leave the marker.
    corner = [centre.x + 3, centre.y + 4]
    pts[1:1] = [corner, corner.copy(), pts[0].copy()]
    validate_loop_choreography(chor, figures=figures)
    pts[1][1] = pts[2][1] = centre.y + 3.9
    with pytest.raises(ValueError, match="violates clearance to marker 'chest-motion'"):
        validate_loop_choreography(chor, figures=figures)


def test_route_cannot_cut_the_corner_of_another_controller() -> None:
    """A segment totalling less than one grid step can still enter a decision box."""
    chor = _clone_chor()
    state = chor["loops"]["breath-pacer"]["by_figure"]["neutral"]["standard"]["front"]
    x, y = DECISION_NODES["right"]
    state["segments"][0]["pts"][1:1] = [[x - 1, y + 1.5], [x + 1.5, y - 1]]
    with pytest.raises(ValueError, match="opposite decision node"):
        validate_loop_choreography(chor)


def test_exported_rhythm_is_independent_of_the_authoring_table() -> None:
    """Editing a nested pulse in one build cannot change other builds or the authoring data."""
    payload = build_loop_choreography(proportions=PROPORTION_MODES[:1])
    rhythm = payload["rhythm"]
    assert isinstance(rhythm, dict)
    for name, spec in LOOP_RHYTHMS.items():
        assert rhythm[name]["pulses"] == spec["pulses"]
        assert rhythm[name]["pulses"] is not spec["pulses"]


@pytest.mark.parametrize("field", ["from", "title", "sub", "side", "pulse", "period"])
def test_loop_declaration_and_timing_cannot_drift_from_the_route(field: str) -> None:
    """Refuse a different controller, measurement or pulse timing on the exported route."""
    chor = _clone_chor()
    loop = "breath-pacer"
    if field == "pulse":
        chor["rhythm"][loop]["pulses"]["decide_every"] = True
    elif field == "period":
        chor["rhythm"][loop]["period_ms"] = 0
    else:
        chor["loops"][loop][field] = "right" if field == "side" else "changed"
    with pytest.raises(ValueError, match=loop):
        validate_loop_choreography(chor)
