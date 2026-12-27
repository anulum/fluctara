# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic closed-loop PCB-style A* route and rhythm generator
"""Generate deterministic closed-loop routes and illustrative rhythms for ``/sensory/``.

Each closed feedback loop runs ``measure marker -> decision node -> act marker(s)``.
Browser AudioWorklet slots 0–3 decide in the lower-left label column while the Tier-2
server loop decides in the lower-right column so every node remains clear of callout
labels across all figure variants, frame proportions, and anatomical views.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Final, Literal

from tools.public_sensory_anatomy import PROPORTION_MODES, ProportionId, ProportionSpec
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    LOOP_SPECS,
    BodyView,
    InterfaceSpec,
    LoopSpec,
    MarkerPlacement,
)
from tools.public_sensory_figure import (
    AXIS_X,
    VERTEX_Y,
    FigureVariantId,
    GeneratedFigure,
    Point2D,
    generate_all_figures,
)
from tools.public_sensory_grid import DECISION_NODES as DECISION_NODES
from tools.public_sensory_grid import GRID_NX as GRID_NX
from tools.public_sensory_grid import GRID_NY as GRID_NY
from tools.public_sensory_grid import GRID_STEP as GRID_STEP
from tools.public_sensory_grid import NODE_H as NODE_H
from tools.public_sensory_grid import NODE_W as NODE_W
from tools.public_sensory_grid import VIEWBOX_BOUNDS as VIEWBOX_BOUNDS
from tools.public_sensory_grid import X_MAX as X_MAX
from tools.public_sensory_grid import X_MIN as X_MIN
from tools.public_sensory_grid import Y_MAX as Y_MAX
from tools.public_sensory_grid import Y_MIN as Y_MIN
from tools.public_sensory_grid import (
    alternative_grid,
    blocked_grid,
    free_cells,
    scaled_endpoints,
    silhouette_grid,
    snap,
)
from tools.public_sensory_grid import route_astar as route_astar
from tools.public_sensory_grid import scale_x_coord as scale_x_coord

LOOP_CHOREOGRAPHY_SCHEMA: Final[str] = "fluctara.loop-choreography.v1"

_DEFAULT_CHOREOGRAPHY: dict[str, object] | None = None
_DEFAULT_IFACE_KEY: Final[tuple[tuple[str, str, tuple[BodyView, ...]], ...]] = tuple(
    (spec.id, spec.short_label, spec.views) for spec in INTERFACE_SPECS
)

#: Illustrative rhythm timing for each closed loop (non-clinical schematics).
LOOP_RHYTHMS: Final[Mapping[str, Mapping[str, object]]] = {
    "server-macro": {
        "period_ms": 833,
        "mode": "real",
        "wave_profile": "beat",
        "pulses": {
            "measure_every_ms": 833,
            "decide_every": 8,
            "act": "ramp",
        },
        "caption": (
            "Illustrative timing: one pulse per heartbeat (72 bpm); every 8 beats the "
            "server nudges the beat frequency, slowly."
        ),
    },
    "sws-plas": {
        "period_ms": 1250,
        "mode": "real",
        "wave_profile": "slow-wave",
        "pulses": {
            "measure_every_ms": 1250,
            "decide_every": 1,
            "act": "burst-pair",
            "burst_gap_ms": 140,
            "latency_ms": 40,
        },
        "caption": (
            "Illustrative timing: one slow wave every 1.25 s; at each predicted up-state, "
            "two short pink-noise bursts within 40 ms."
        ),
    },
    "theta-gamma": {
        "period_ms": 1500,
        "mode": "symbolic",
        "wave_profile": "theta-gamma",
        "pulses": {
            "measure_every_ms": 1500,
            "decide_every": 1,
            "act": "gamma-train",
            "train": 5,
            "train_gap_ms": 90,
            "latency_ms": 40,
        },
        "caption": (
            "Slowed for viewing: real theta is 4–8 Hz. Each theta phase gates a short "
            "gamma-envelope train."
        ),
    },
    "rsa-01hz": {
        "period_ms": 10000,
        "mode": "real",
        "wave_profile": "resonance",
        "pulses": {
            "beat_ms_min": 760,
            "beat_ms_max": 1080,
            "decide_every_ms": 5000,
            "act": "breath-wave",
        },
        "caption": (
            "Illustrative timing: 0.1 Hz = one breath every 10 s; beats come faster on "
            "the in-breath and slower on the out-breath."
        ),
    },
    "breath-pacer": {
        "period_ms": 10000,
        "mode": "real",
        "wave_profile": "breath",
        "pulses": {
            "measure_every_ms": 5000,
            "decide_every": 1,
            "act": "cue",
        },
        "caption": (
            "Illustrative timing: six breaths a minute; each in-breath and out-breath "
            "phase sets the next pacing cue."
        ),
    },
}


def _headband_arch(ear_a: Point2D, ear_b: Point2D) -> list[Point2D]:
    """Route the bilateral ear-to-ear branch as a chamfered headphone arch over the vertex."""

    top_y = VERTEX_Y - 12.0
    out = 10.0
    chamfer = 16.0
    side = 1.0 if ear_a[0] > AXIS_X else -1.0
    x1 = ear_a[0] + side * out
    x2 = ear_b[0] - side * out
    return [
        ear_a,
        (x1, ear_a[1] - out),
        (x1, top_y + chamfer),
        (x1 - side * chamfer, top_y),
        (x2 + side * chamfer, top_y),
        (x2, top_y + chamfer),
        (x2, ear_b[1] - out),
        ear_b,
    ]


def _simplify_polyline(pts: Sequence[Point2D]) -> list[list[float]]:
    """Keep endpoints and direction changes while dropping intermediate grid cells."""
    out: list[Point2D] = [pts[0]]
    for idx in range(1, len(pts) - 1):
        a = out[-1]
        b = pts[idx]
        c = pts[idx + 1]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(cross) > 1e-6:
            out.append(b)
    out.append(pts[-1])
    return [[round(x, 1), round(y, 1)] for x, y in out]


def _controller_side(loop: LoopSpec) -> Literal["left", "right"]:
    """Keep the server controller opposite the local audio controllers."""
    return "right" if loop.id == "server-macro" else "left"


def _node_port(side: Literal["left", "right"]) -> Point2D:
    """Locate the connection beside the inside edge of each controller."""
    nx, ny = DECISION_NODES[side]
    port_x = nx + NODE_W + 2.0 if side == "left" else nx - 2.0
    return (port_x, ny + NODE_H / 2.0)


def _measurement_origin(marker: MarkerPlacement, scale_x: float, port: Point2D) -> Point2D:
    """Pick the closest visible electrode on a paired marker."""
    return min(scaled_endpoints(marker, scale_x), key=lambda pt: math.dist(pt, port))


def _measurement_route(
    loop_id: str,
    source: str,
    start: Point2D,
    port: Point2D,
    blocked: bytearray,
    body: bytearray,
) -> dict[str, object]:
    """Route a single sensor to the controller, with no link to another sensor."""
    raw = route_astar(
        blocked, body, start, port, free_cells(*start, 16.0) + free_cells(*port, 10.0)
    )
    if raw is None:
        raise ValueError(f"loop {loop_id!r}: unable to route measure segment from {source!r}")
    return {
        "stage": 0,
        "kind": "measure",
        "to": "node",
        "pts": _simplify_polyline(raw),
        "arrow": True,
        "branch_from": None,
    }


def _output_targets(
    loop: LoopSpec, placements: Mapping[str, MarkerPlacement], scale_x: float, port: Point2D
) -> list[tuple[str, Point2D]]:
    """Connect the nearest actuator first, then the other declared output markers."""
    target_ids: list[str] = [loop.target_id]
    sec = loop.secondary_target_id
    if sec is not None and sec in placements:
        target_ids.append(sec)
    targets: list[tuple[str, Point2D]] = [
        (tid, pt) for tid in target_ids for pt in scaled_endpoints(placements[tid], scale_x)
    ]
    first_target = min(
        targets, key=lambda item: math.hypot(item[1][0] - port[0], item[1][1] - port[1])
    )
    return [first_target, *[t for t in targets if t != first_target]]


def _route_one_loop(
    loop: LoopSpec,
    placements: Mapping[str, MarkerPlacement],
    short_labels: Mapping[str, str],
    body: bytearray,
    scale_x: float,
) -> dict[str, object] | None:
    """Compute measure and act segments for one loop in one figure/proportion/view state."""

    src = loop.source_id
    dst = loop.target_id
    sec = loop.secondary_target_id
    if src not in placements or dst not in placements:
        return None

    side = _controller_side(loop)
    involved_ids = {src, dst}
    if sec is not None and sec in placements:
        involved_ids.add(sec)
    blocked = blocked_grid(placements, short_labels, frozenset(involved_ids), scale_x)

    nx, ny = DECISION_NODES[side]
    port = _node_port(side)
    port_free = free_cells(port[0], port[1], 10.0)

    origin = _measurement_origin(placements[src], scale_x, port)
    segments = [_measurement_route(loop.id, src, origin, port, blocked, body)]

    tree: list[Point2D] = []
    prev_target_id = ""
    prev_end: Point2D | None = None
    for tid, end_pt in _output_targets(loop, placements, scale_x, port):
        branch_from: list[float] | None
        if not tree:
            start_pt = port
            branch_from = None
            raw_act = route_astar(
                blocked,
                body,
                start_pt,
                end_pt,
                port_free + free_cells(end_pt[0], end_pt[1], 16.0),
            )
        elif tid == "ears-audio" and prev_target_id == "ears-audio" and prev_end is not None:
            raw_act = _headband_arch(prev_end, end_pt)
            branch_from = [round(prev_end[0], 1), round(prev_end[1], 1)]
        else:
            start_pt = min(tree, key=lambda pt: math.hypot(pt[0] - end_pt[0], pt[1] - end_pt[1]))
            branch_from = [round(start_pt[0], 1), round(start_pt[1], 1)]
            raw_act = route_astar(
                blocked,
                body,
                start_pt,
                end_pt,
                port_free
                + free_cells(start_pt[0], start_pt[1], 6.0)
                + free_cells(end_pt[0], end_pt[1], 16.0),
            )

        if raw_act is None:
            raise ValueError(f"loop {loop.id!r}: unable to route act segment to {tid!r}")

        tree.extend(pt for pt in raw_act if math.hypot(pt[0] - port[0], pt[1] - port[1]) > 24.0)
        kind = "secondary" if sec is not None and tid == sec else "act"
        segments.append(
            {
                "stage": 2,
                "kind": kind,
                "to": tid,
                "pts": _simplify_polyline(raw_act),
                "arrow": True,
                "branch_from": branch_from,
            }
        )
        prev_target_id = tid
        prev_end = end_pt

    alternative = loop.secondary_source_id
    if alternative is not None and alternative in placements:
        origin = _measurement_origin(placements[alternative], scale_x, port)
        obstacles = blocked_grid(placements, short_labels, frozenset({alternative}), scale_x)
        alternate = _measurement_route(
            loop.id, alternative, origin, port, obstacles, alternative_grid(body, segments, port)
        )
        segments.insert(1, alternate)

    return {
        "decision_pos": {"x": round(nx + NODE_W / 2.0, 1), "y": round(ny + NODE_H / 2.0, 1)},
        "node": [nx, ny, NODE_W, NODE_H],
        "port": [round(port[0], 1), round(port[1], 1)],
        "segments": segments,
    }


def _figure_routes(
    loop: LoopSpec,
    figures: Mapping[FigureVariantId, GeneratedFigure],
    proportions: Sequence[ProportionSpec],
    short_labels: Mapping[str, str],
    body_cache: Mapping[tuple[FigureVariantId, str], bytearray],
) -> dict[str, object]:
    """Project one routing problem over all supported figure views."""
    by_figure: dict[str, object] = {}
    for variant_id, fig in figures.items():
        by_prop: dict[str, object] = {}
        for prop in proportions:
            body = body_cache[(variant_id, prop.id)]
            by_view: dict[str, object] = {}
            for view in ("front", "back"):
                view_key: BodyView = view
                routed = _route_one_loop(
                    loop,
                    fig.placements[view_key],
                    short_labels,
                    body,
                    prop.scale_x,
                )
                if routed is not None:
                    by_view[view_key] = routed
            by_prop[prop.id] = by_view
        by_figure[variant_id] = by_prop
    return by_figure


def build_loop_choreography(
    *,
    figures: Mapping[FigureVariantId, GeneratedFigure] | None = None,
    proportions: Sequence[ProportionSpec] = PROPORTION_MODES,
    interfaces: Sequence[InterfaceSpec] = INTERFACE_SPECS,
    loops: Sequence[LoopSpec] = LOOP_SPECS,
) -> dict[str, object]:
    """Build deterministic loop routes and rhythm payloads across all 18 figure states."""

    global _DEFAULT_CHOREOGRAPHY
    use_default = (
        figures is None
        and tuple(proportions) == tuple(PROPORTION_MODES)
        and tuple((s.id, s.short_label, s.views) for s in interfaces) == _DEFAULT_IFACE_KEY
        and tuple(loops) == tuple(LOOP_SPECS)
    )
    if use_default and _DEFAULT_CHOREOGRAPHY is not None:
        return copy.deepcopy(_DEFAULT_CHOREOGRAPHY)

    resolved_figures = (
        figures
        if figures is not None
        else generate_all_figures({spec.id: spec.views for spec in interfaces})
    )
    short_labels = {spec.id: spec.short_label for spec in interfaces}

    body_cache: dict[tuple[FigureVariantId, str], bytearray] = {}
    for variant_id, fig in resolved_figures.items():
        for prop in proportions:
            body_cache[(variant_id, prop.id)] = silhouette_grid(fig.silhouette_front, prop.scale_x)

    # Within this build all loops see the same figures and obstacles.
    # Titles and rhythms differ even when the full routing problem is identical.
    geometry: dict[tuple[str, str, str | None, str, str | None], dict[str, object]] = {}
    loops_out: dict[str, object] = {}
    for loop in loops:
        side = _controller_side(loop)
        key = (
            side,
            loop.source_id,
            loop.secondary_source_id,
            loop.target_id,
            loop.secondary_target_id,
        )
        if key in geometry:
            by_figure = copy.deepcopy(geometry[key])
        else:
            by_figure = _figure_routes(
                loop, resolved_figures, proportions, short_labels, body_cache
            )
            geometry[key] = by_figure
        loops_out[loop.id] = {
            "title": loop.decision_title,
            "sub": loop.decision_sub,
            "side": side,
            "from": loop.source_id,
            "by_figure": by_figure,
        }

    payload: dict[str, object] = {
        "schema": LOOP_CHOREOGRAPHY_SCHEMA,
        "rhythm": copy.deepcopy(LOOP_RHYTHMS),
        "loops": loops_out,
    }
    validate_loop_choreography(
        payload, loops=loops, proportions=proportions, figures=resolved_figures
    )
    if use_default:
        _DEFAULT_CHOREOGRAPHY = copy.deepcopy(payload)
    return payload


def _checked_points(loop_id: str, segment: object) -> list[Point2D]:
    """Bound all coordinates before computing distances or generating any samples."""
    if not isinstance(segment, Mapping):
        raise ValueError(f"loop {loop_id!r}: every segment must be a mapping")
    points = segment.get("pts")
    if not isinstance(points, Sequence) or isinstance(points, str) or len(points) < 2:
        raise ValueError(f"loop {loop_id!r}: segment must carry at least 2 points")
    checked: list[Point2D] = []
    x0, y0, x1, y1 = VIEWBOX_BOUNDS
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise ValueError(f"loop {loop_id!r}: route point must be an (x, y) pair")
        x, y = pt
        if type(x) not in (float, int) or type(y) not in (float, int):
            raise ValueError(f"loop {loop_id!r}: route point must use numbers")
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            raise ValueError(f"loop {loop_id!r}: route point ({x}, {y}) outside viewBox")
        checked.append((x, y))
    return checked


def _check_measurement(
    loop_id: str,
    segment: Mapping[str, object],
    points: Sequence[Point2D],
    origin: Point2D,
    port: Point2D,
) -> None:
    """Require an independent stage-zero path from the intended marker to the port."""
    if (
        type(segment.get("stage")) is not int
        or segment.get("stage") != 0
        or segment.get("kind") != "measure"
        or segment.get("to") != "node"
        or segment.get("arrow") is not True
        or segment.get("branch_from", False) is not None
        or points[0] != snap(origin)
        or points[-1] != snap(port)
    ):
        raise ValueError(f"loop {loop_id!r}: measurement route does not match its source and port")


def _check_controller(
    loop_id: str, side: Literal["left", "right"], state_obj: Mapping[str, object]
) -> None:
    """Require the decision anchor at the centre and the port beside the inner edge."""
    node = state_obj.get("node")
    if not isinstance(node, Sequence) or isinstance(node, str) or len(node) != 4:
        raise ValueError(f"loop {loop_id!r}: node must be [x, y, w, h]")
    if any(type(x) not in (float, int) for x in node):
        raise ValueError(f"loop {loop_id!r}: decision node must use numbers")
    nx, ny, nw, nh = node
    vx0, vy0, vx1, vy1 = VIEWBOX_BOUNDS
    if nx < vx0 or nx + nw > vx1 or ny < vy0 or ny + nh > vy1:
        raise ValueError(f"loop {loop_id!r}: decision node {node} clips outside viewBox")

    if (
        (nx, ny) != DECISION_NODES[side]
        or (nw, nh) != (NODE_W, NODE_H)
        or state_obj.get("decision_pos") != {"x": nx + nw / 2, "y": ny + nh / 2}
        or state_obj.get("port") != list(_node_port(side))
    ):
        raise ValueError(f"loop {loop_id!r}: measurement port does not match the decision node")


def _validate_state_routes(
    loop_id: str,
    side: Literal["left", "right"],
    state_obj: Mapping[str, object],
    *,
    origins: Sequence[Point2D],
    targets: Sequence[tuple[str, Point2D]],
    secondary_target: str | None,
    non_involved_centres: Sequence[tuple[str, Point2D]] = (),
    min_marker_clearance: float = 5.0,
) -> None:
    """Verify measurement order, output branches and marker clearance for one view."""
    _check_controller(loop_id, side, state_obj)
    other_side: Literal["left", "right"] = "left" if side == "right" else "right"
    ox, oy = DECISION_NODES[other_side]

    segments = state_obj.get("segments")
    if not isinstance(segments, Sequence) or isinstance(segments, str) or len(segments) < 2:
        raise ValueError(f"loop {loop_id!r}: expected at least 2 routed segments")
    port = _node_port(side)
    outputs: list[list[Point2D]] = []
    for index, seg in enumerate(segments):
        pts = _checked_points(loop_id, seg)
        _check_clearance(loop_id, pts, (ox, oy), non_involved_centres, min_marker_clearance)
        if index < len(origins):
            _check_measurement(loop_id, seg, pts, origins[index], port)
        elif seg.get("stage") == 0 or seg.get("kind") == "measure":
            raise ValueError(f"loop {loop_id!r}: unexpected measurement route")
        else:
            _check_output(loop_id, seg, pts, outputs, targets, secondary_target, port)
            outputs.append(pts)
    if len(outputs) != len(targets):
        raise ValueError(f"loop {loop_id!r}: missing output route")


def _check_output(
    loop_id: str,
    segment: Mapping[str, object],
    points: Sequence[Point2D],
    outputs: Sequence[Sequence[Point2D]],
    targets: Sequence[tuple[str, Point2D]],
    secondary: str | None,
    port: Point2D,
) -> None:
    """Bind each cue to a single visible actuator and its preceding path."""
    if len(outputs) >= len(targets):
        raise ValueError(f"loop {loop_id!r}: unexpected output route")
    destination, end = targets[len(outputs)]
    kind = "secondary" if destination == secondary else "act"
    if (
        type(segment.get("stage")) is not int
        or segment.get("stage") != 2
        or segment.get("to") != destination
        or segment.get("kind") != kind
        or segment.get("arrow") is not True
        or points[-1] not in (end, snap(end))
    ):
        raise ValueError(f"loop {loop_id!r}: output does not match actuator {destination!r}")
    branch = segment.get("branch_from", False)
    if not outputs:
        connected = branch is None and points[0] == snap(port)
    else:
        # The headband arch starts at the exact ear while its incoming line is on the grid.
        connected = branch == list(points[0]) and any(
            _segment_distance_sq(points[0], a, b) <= GRID_STEP**2 / 2
            for path in outputs
            for a, b in pairwise(path)
        )
    if not connected:
        raise ValueError(f"loop {loop_id!r}: disconnected output route")


def _segment_distance_sq(point: Point2D, a: Point2D, b: Point2D) -> float:
    """Return the squared distance to the closest point of a finite segment."""
    x, y = point[0] - a[0], point[1] - a[1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    length_sq = dx * dx + dy * dy
    if not length_sq:
        return x * x + y * y
    fraction = max(0.0, min(1.0, (x * dx + y * dy) / length_sq))
    return (x - fraction * dx) ** 2 + (y - fraction * dy) ** 2


def _crosses_node(a: Point2D, b: Point2D, corner: Point2D) -> bool:
    """Clip the segment against the opposite controller's two axis intervals."""
    enter, leave = 0.0, 1.0
    for start, end, lower, size in zip(a, b, corner, (NODE_W, NODE_H), strict=True):
        delta = end - start
        if not delta:
            if not lower <= start <= lower + size:
                return False
            continue
        first, last = (lower - start) / delta, (lower + size - start) / delta
        enter = max(enter, min(first, last))
        leave = min(leave, max(first, last))
        if enter > leave:
            return False
    return True


def _check_clearance(
    loop_id: str,
    pts: Sequence[Point2D],
    opposite: Point2D,
    non_involved_centres: Sequence[tuple[str, Point2D]],
    min_marker_clearance: float,
) -> None:
    """Reject even a brief crossing between grid samples."""
    r = min_marker_clearance
    for a, b in pairwise(pts):
        if _crosses_node(a, b, opposite):
            raise ValueError(f"loop {loop_id!r}: route enters opposite decision node")
        left, right = min(a[0], b[0]) - r, max(a[0], b[0]) + r
        top, bottom = min(a[1], b[1]) - r, max(a[1], b[1]) + r
        for other_id, centre in non_involved_centres:
            if not (left < centre[0] < right and top < centre[1] < bottom):
                continue
            if _segment_distance_sq(centre, a, b) < r * r:
                raise ValueError(
                    f"loop {loop_id!r}: route violates clearance to marker {other_id!r}"
                )


def _validate_projection(
    loop: LoopSpec,
    side: Literal["left", "right"],
    state: Mapping[str, object],
    markers: Mapping[str, MarkerPlacement],
    scale: float,
) -> None:
    """Match the visible alternatives to their scaled anatomical anchors in declaration order."""
    sources = [loop.source_id]
    if loop.secondary_source_id is not None and loop.secondary_source_id in markers:
        sources.append(loop.secondary_source_id)
    involved = {*sources, loop.target_id, loop.secondary_target_id}
    port = _node_port(side)
    _validate_state_routes(
        loop.id,
        side,
        state,
        origins=[_measurement_origin(markers[s], scale, port) for s in sources],
        targets=_output_targets(loop, markers, scale, port),
        secondary_target=loop.secondary_target_id,
        non_involved_centres=[
            (sid, pt)
            for sid, marker in markers.items()
            if sid not in involved
            for pt in scaled_endpoints(marker, scale)
        ],
    )


def _loop_projection(
    loop: LoopSpec, entry: object
) -> tuple[Literal["left", "right"], Mapping[FigureVariantId, object]]:
    """Check the controller metadata before reading its per-figure routes."""
    loop_id = loop.id
    if not isinstance(entry, Mapping):
        raise ValueError(f"loop {loop_id!r}: loop entry must be a mapping")
    side = entry.get("side")
    if side not in ("left", "right"):
        raise ValueError(f"loop {loop_id!r}: side must be 'left' or 'right'")
    by_figure = entry.get("by_figure")
    if not isinstance(by_figure, Mapping) or set(by_figure.keys()) != {
        "neutral",
        "female",
        "male",
    }:
        raise ValueError(f"loop {loop_id!r}: by_figure must provide neutral/female/male")
    if side != _controller_side(loop) or (entry.get("title"), entry.get("sub")) != (
        loop.decision_title,
        loop.decision_sub,
    ):
        raise ValueError(f"loop {loop_id!r}: incorrect controller metadata")
    if entry.get("from") != loop.source_id:
        raise ValueError(f"loop {loop_id!r}: incorrect primary measurement source")
    return side, by_figure


def _validate_loop_views(
    loop: LoopSpec,
    entry: object,
    scales: Mapping[ProportionId, float],
    figures: Mapping[FigureVariantId, GeneratedFigure],
) -> None:
    """Check the three figures, their proportions and all supplied routes."""
    loop_id = loop.id
    side, by_figure = _loop_projection(loop, entry)
    for variant_id, by_prop in by_figure.items():
        if not isinstance(by_prop, Mapping) or set(by_prop) != set(scales):
            raise ValueError(f"loop {loop_id!r}/{variant_id}: missing proportion routes")
        placements = figures[variant_id].placements
        expected = {
            view
            for view, markers in placements.items()
            if loop.source_id in markers and loop.target_id in markers
        }
        for prop_id, by_view in by_prop.items():
            label = f"{loop_id!r}/{variant_id}/{prop_id}"
            if not isinstance(by_view, Mapping) or "front" not in by_view:
                raise ValueError(f"loop {label}: missing front route")
            if set(by_view) != expected:
                raise ValueError(f"loop {label}: views do not match available markers")
            for view in sorted(expected):
                state = by_view[view]
                if not isinstance(state, Mapping):
                    raise ValueError(f"loop {label}/{view}: state route must be a mapping")
                _validate_projection(loop, side, state, placements[view], scales[prop_id])


def _validate_rhythm(loop_id: str, rhythm: object) -> None:
    """Match the timing to the declared signal, including integer pulse counts."""
    if not isinstance(rhythm, Mapping) or not str(rhythm.get("caption", "")).strip():
        raise ValueError(f"loop {loop_id!r}: rhythm entry requires an illustrative caption")
    pulses = rhythm.get("pulses")
    if (
        rhythm != LOOP_RHYTHMS.get(loop_id)
        or type(rhythm.get("period_ms")) is not int
        or not isinstance(pulses, Mapping)
        or any(type(value) not in (str, int) for value in pulses.values())
    ):
        raise ValueError(f"loop {loop_id!r}: rhythm does not match the illustrative timing")


def validate_loop_choreography(
    payload: Mapping[str, object],
    *,
    loops: Sequence[LoopSpec] = LOOP_SPECS,
    proportions: Sequence[ProportionSpec] = PROPORTION_MODES,
    figures: Mapping[FigureVariantId, GeneratedFigure] | None = None,
) -> None:
    """Refuse missing loops, rhythms, or out-of-bounds / colliding route geometry."""

    if payload.get("schema") != LOOP_CHOREOGRAPHY_SCHEMA:
        raise ValueError(f"loop_choreography.schema must equal {LOOP_CHOREOGRAPHY_SCHEMA!r}")

    rhythm = payload.get("rhythm")
    if not isinstance(rhythm, Mapping):
        raise ValueError("loop_choreography.rhythm must be a mapping")
    loops_map = payload.get("loops")
    if not isinstance(loops_map, Mapping):
        raise ValueError("loop_choreography.loops must be a mapping")

    loops_by_id = {loop.id: loop for loop in loops}
    expected_ids = set(loops_by_id)
    if set(rhythm.keys()) != expected_ids:
        raise ValueError("loop_choreography.rhythm ids do not match LOOP_SPECS")
    if set(loops_map.keys()) != expected_ids:
        raise ValueError("loop_choreography.loops ids do not match LOOP_SPECS")

    scales = {prop.id: prop.scale_x for prop in proportions}
    if figures is None:
        figures = generate_all_figures({spec.id: spec.views for spec in INTERFACE_SPECS})
    for loop_id, spec in loops_by_id.items():
        _validate_rhythm(loop_id, rhythm[loop_id])
        _validate_loop_views(spec, loops_map[loop_id], scales, figures)
