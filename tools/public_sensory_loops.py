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
import heapq
import math
import re
from collections.abc import Mapping, Sequence
from typing import Final, Literal

from tools.public_sensory_anatomy import PROPORTION_MODES, ProportionSpec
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
    HEAD_SITE_IDS,
    LANDMARK_Y,
    VERTEX_Y,
    FigureVariantId,
    GeneratedFigure,
    Point2D,
    generate_all_figures,
)

LOOP_CHOREOGRAPHY_SCHEMA: Final[str] = "fluctara.loop-choreography.v1"

GRID_STEP: Final[float] = 4.0
X_MIN: Final[float] = -140.0
X_MAX: Final[float] = 600.0
Y_MIN: Final[float] = 4.0
Y_MAX: Final[float] = 756.0
GRID_NX: Final[int] = int((X_MAX - X_MIN) / GRID_STEP) + 1
GRID_NY: Final[int] = int((Y_MAX - Y_MIN) / GRID_STEP) + 1
_GRID_CELLS: Final[int] = GRID_NX * GRID_NY

VIEWBOX_BOUNDS: Final[tuple[float, float, float, float]] = (-166.0, 0.0, 626.0, 760.0)
NODE_W: Final[float] = 150.0
NODE_H: Final[float] = 46.0
DECISION_NODES: Final[Mapping[Literal["left", "right"], Point2D]] = {
    "left": (-126.0, 552.0),
    "right": (440.0, 552.0),
}

_DIR_STEPS: Final[tuple[tuple[int, int, int, float], ...]] = (
    (1, 1, 0, 1.0),
    (2, -1, 0, 1.0),
    (3, 0, 1, 1.0),
    (4, 0, -1, 1.0),
    (5, 1, 1, 1.414),
    (6, 1, -1, 1.414),
    (7, -1, 1, 1.414),
    (8, -1, -1, 1.414),
)
_NUM_RE: Final[re.Pattern[str]] = re.compile(r"-?\d+(?:\.\d+)?")
_CHIN_Y: Final[float] = LANDMARK_Y["chin"]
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


def scale_x_coord(raw_x: float, scale_x: float) -> float:
    """Scale one anatomical horizontal coordinate around the body midline."""

    return round(AXIS_X + (raw_x - AXIS_X) * scale_x, 1)


def _cell(x: float, y: float) -> tuple[int, int]:
    cx = min(GRID_NX - 1, max(0, round((x - X_MIN) / GRID_STEP)))
    cy = min(GRID_NY - 1, max(0, round((y - Y_MIN) / GRID_STEP)))
    return (cx, cy)


def _pos(cell_xy: tuple[int, int]) -> Point2D:
    return (X_MIN + cell_xy[0] * GRID_STEP, Y_MIN + cell_xy[1] * GRID_STEP)


def _sample_silhouette_polygon(path_d: str, scale_x: float) -> list[Point2D]:
    """Sample a closed cubic Bezier silhouette path into a scaled polygon."""

    nums = [float(val) for val in _NUM_RE.findall(path_d)]
    p0 = (scale_x_coord(nums[0], scale_x), nums[1])
    out: list[Point2D] = [p0]
    idx = 2
    while idx + 6 <= len(nums):
        c1 = (scale_x_coord(nums[idx], scale_x), nums[idx + 1])
        c2 = (scale_x_coord(nums[idx + 2], scale_x), nums[idx + 3])
        p3 = (scale_x_coord(nums[idx + 4], scale_x), nums[idx + 5])
        for step in range(1, 7):
            t = step / 6.0
            u = 1.0 - t
            px = u**3 * p0[0] + 3.0 * u * u * t * c1[0] + 3.0 * u * t * t * c2[0] + t**3 * p3[0]
            py = u**3 * p0[1] + 3.0 * u * u * t * c1[1] + 3.0 * u * t * t * c2[1] + t**3 * p3[1]
            out.append((px, py))
        p0 = p3
        idx += 6
    return out


def _label_boxes(
    placements: Mapping[str, MarkerPlacement],
    short_labels: Mapping[str, str],
) -> list[tuple[float, float, float, float]]:
    boxes: list[tuple[float, float, float, float]] = []
    for sid, placement in placements.items():
        label = short_labels.get(sid, sid)
        width = max(len(label) * 7.6, 84.0)
        if placement.align == "start":
            boxes.append(
                (
                    placement.lx + 3.0,
                    placement.ly - 17.0,
                    placement.lx + 9.0 + width,
                    placement.ly + 16.0,
                )
            )
        else:
            boxes.append(
                (
                    placement.lx - 9.0 - width,
                    placement.ly - 17.0,
                    placement.lx - 3.0,
                    placement.ly + 16.0,
                )
            )
    return boxes


def _build_body_grid(poly: Sequence[Point2D]) -> bytearray:
    """Scanline-rasterise torso (1) and cranial (2) penalty cells for one silhouette."""

    body = bytearray(_GRID_CELLS)
    edges = [(poly[idx - 1], poly[idx]) for idx in range(len(poly))]
    min_y = min(pt[1] for pt in poly)
    max_y = max(pt[1] for pt in poly)
    for iy in range(GRID_NY):
        y = Y_MIN + iy * GRID_STEP
        if y < min_y or y > max_y:
            continue
        xs: list[float] = []
        for (x1, y1), (x2, y2) in edges:
            if (y1 > y) != (y2 > y):
                xs.append(x1 + (x2 - x1) * (y - y1) / (y2 - y1))
        xs.sort()
        val = 2 if y < _CHIN_Y else 1
        row_off = iy * GRID_NX
        for k in range(0, len(xs) - 1, 2):
            ix0 = max(0, math.ceil((xs[k] - X_MIN) / GRID_STEP))
            ix1 = min(GRID_NX - 1, math.floor((xs[k + 1] - X_MIN) / GRID_STEP))
            for ix in range(ix0, ix1 + 1):
                body[row_off + ix] = val
    return body


def _build_blocked_grid(
    placements: Mapping[str, MarkerPlacement],
    short_labels: Mapping[str, str],
    involved: frozenset[str],
    scale_x: float,
) -> bytearray:
    """Block callout label boxes, non-involved markers, and decision node boxes."""

    blocked = bytearray(_GRID_CELLS)

    def block_rect(x0: float, y0: float, x1: float, y1: float) -> None:
        a = _cell(x0, y0)
        b = _cell(x1, y1)
        for ix in range(a[0], b[0] + 1):
            for iy in range(a[1], b[1] + 1):
                blocked[iy * GRID_NX + ix] = 1

    def block_circle(cx: float, cy: float, radius: float) -> None:
        a = _cell(cx - radius, cy - radius)
        b = _cell(cx + radius, cy + radius)
        for ix in range(a[0], b[0] + 1):
            for iy in range(a[1], b[1] + 1):
                px, py = _pos((ix, iy))
                if math.hypot(px - cx, py - cy) <= radius:
                    blocked[iy * GRID_NX + ix] = 1

    for box in _label_boxes(placements, short_labels):
        block_rect(*box)

    for sid, placement in placements.items():
        if sid in involved:
            continue
        radius = 11.5 * (0.68 if sid in HEAD_SITE_IDS else 1.0) + 6.0
        block_circle(scale_x_coord(placement.x, scale_x), placement.y, radius)
        if placement.x2 is not None and placement.y2 is not None:
            block_circle(scale_x_coord(placement.x2, scale_x), placement.y2, radius)

    for nx, ny in DECISION_NODES.values():
        block_rect(nx - 4.0, ny - 4.0, nx + NODE_W + 4.0, ny + NODE_H + 4.0)

    return blocked


def _free_cells(cx: float, cy: float, radius: float) -> list[tuple[int, int]]:
    a = _cell(cx - radius, cy - radius)
    b = _cell(cx + radius, cy + radius)
    return [
        (ix, iy)
        for ix in range(a[0], b[0] + 1)
        for iy in range(a[1], b[1] + 1)
        if math.hypot(_pos((ix, iy))[0] - cx, _pos((ix, iy))[1] - cy) <= radius
    ]


def route_astar(
    blocked: bytearray,
    body: bytearray,
    start: Point2D,
    goal: Point2D,
    free: Sequence[tuple[int, int]],
) -> list[Point2D] | None:
    """Find a deterministic 8-direction chamfered PCB route avoiding obstacles."""

    sx, sy = _cell(*start)
    gx, gy = _cell(*goal)
    start_cid = sy * GRID_NX + sx
    goal_cid = gy * GRID_NX + gx
    free_ids = {cy * GRID_NX + cx for cx, cy in free}

    start_state = start_cid * 9
    best: dict[int, float] = {start_state: 0.0}
    came_from: dict[int, int] = {}
    expanded = [math.inf] * _GRID_CELLS
    arrival = [math.inf] * _GRID_CELLS
    arrival[start_cid] = 0.0
    turn_cost = 2.5

    adx0 = abs(sx - gx)
    ady0 = abs(sy - gy)
    h0 = (adx0 + ady0) - 0.586 * (adx0 if adx0 < ady0 else ady0)
    open_heap: list[tuple[float, float, int]] = [(h0, 0.0, start_state)]

    while open_heap:
        _, cost, state_id = heapq.heappop(open_heap)
        if cost > best.get(state_id, 1e18):
            continue
        cid = state_id // 9
        if cid == goal_cid:
            states = [state_id]
            cur_st = state_id
            while cur_st in came_from:
                cur_st = came_from[cur_st]
                states.append(cur_st)
            return [_pos(((st // 9) % GRID_NX, (st // 9) // GRID_NX)) for st in reversed(states)]
        prev_slot = state_id % 9
        cx = cid % GRID_NX
        cy = cid // GRID_NX
        # A cheaper or equal arrival has already tried every exit here.
        # Only continuing straight can avoid a turn it had to pay for.
        # The start has no incoming direction and is expanded first.
        if cost < expanded[cid]:
            expanded[cid] = cost
            moves = _DIR_STEPS
        else:
            moves = (_DIR_STEPS[prev_slot - 1],)
        for slot, dx, dy, base_step in moves:
            nx = cx + dx
            ny = cy + dy
            if not (0 <= nx < GRID_NX and 0 <= ny < GRID_NY):
                continue
            ncid = ny * GRID_NX + nx
            if blocked[ncid] and ncid not in free_ids:
                continue
            step = base_step
            if prev_slot != 0 and prev_slot != slot:
                step += turn_cost
            body_kind = body[ncid]
            if body_kind == 2:
                step += 5.0
            elif body_kind == 1:
                step += 1.0
            next_cost = cost + step
            # Two arrivals differ only in the first turn they would
            # pay on departure. Keep ties in the original heap order.
            if next_cost > arrival[ncid] + turn_cost:
                continue
            if next_cost < arrival[ncid]:
                arrival[ncid] = next_cost
            nstate = ncid * 9 + slot
            if next_cost < best.get(nstate, 1e18):
                best[nstate] = next_cost
                came_from[nstate] = state_id
                adx = abs(nx - gx)
                ady = abs(ny - gy)
                h = (adx + ady) - 0.586 * (adx if adx < ady else ady)
                heapq.heappush(open_heap, (next_cost + h, next_cost, nstate))
    return None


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


def _node_port(side: Literal["left", "right"]) -> Point2D:
    nx, ny = DECISION_NODES[side]
    port_x = nx + NODE_W + 2.0 if side == "left" else nx - 2.0
    return (port_x, ny + NODE_H / 2.0)


def _scaled_endpoints(placement: MarkerPlacement, scale_x: float) -> list[Point2D]:
    pts: list[Point2D] = [(scale_x_coord(placement.x, scale_x), placement.y)]
    if placement.x2 is not None and placement.y2 is not None:
        pts.append((scale_x_coord(placement.x2, scale_x), placement.y2))
    return pts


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

    side: Literal["left", "right"] = "right" if loop.id == "server-macro" else "left"
    involved_ids = {src, dst}
    if sec is not None and sec in placements:
        involved_ids.add(sec)
    blocked = _build_blocked_grid(placements, short_labels, frozenset(involved_ids), scale_x)

    nx, ny = DECISION_NODES[side]
    port = _node_port(side)
    port_free = _free_cells(port[0], port[1], 10.0)

    src_pts = _scaled_endpoints(placements[src], scale_x)
    meas_from = min(src_pts, key=lambda pt: math.hypot(pt[0] - port[0], pt[1] - port[1]))
    meas_raw = route_astar(
        blocked,
        body,
        meas_from,
        port,
        _free_cells(meas_from[0], meas_from[1], 16.0) + port_free,
    )
    if meas_raw is None:
        raise ValueError(f"loop {loop.id!r}: unable to route measure segment from {src!r}")

    segments: list[dict[str, object]] = [
        {
            "stage": 0,
            "kind": "measure",
            "to": "node",
            "pts": _simplify_polyline(meas_raw),
            "arrow": True,
            "branch_from": None,
        }
    ]

    target_ids: list[str] = [dst]
    if sec is not None and sec in placements:
        target_ids.append(sec)
    targets: list[tuple[str, Point2D]] = [
        (tid, pt) for tid in target_ids for pt in _scaled_endpoints(placements[tid], scale_x)
    ]
    first_target = min(
        targets, key=lambda item: math.hypot(item[1][0] - port[0], item[1][1] - port[1])
    )
    ordered_targets = [first_target, *[t for t in targets if t != first_target]]

    tree: list[Point2D] = []
    prev_target_id = ""
    prev_end: Point2D | None = None
    for tid, end_pt in ordered_targets:
        branch_from: list[float] | None
        if not tree:
            start_pt = port
            branch_from = None
            raw_act = route_astar(
                blocked,
                body,
                start_pt,
                end_pt,
                port_free + _free_cells(end_pt[0], end_pt[1], 16.0),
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
                + _free_cells(start_pt[0], start_pt[1], 6.0)
                + _free_cells(end_pt[0], end_pt[1], 16.0),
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

    return {
        "decision_pos": {"x": round(nx + NODE_W / 2.0, 1), "y": round(ny + NODE_H / 2.0, 1)},
        "node": [nx, ny, NODE_W, NODE_H],
        "port": [round(port[0], 1), round(port[1], 1)],
        "segments": segments,
    }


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
            poly = _sample_silhouette_polygon(fig.silhouette_front, prop.scale_x)
            body_cache[(variant_id, prop.id)] = _build_body_grid(poly)

    # Within this build all loops see the same figures and obstacles.
    # Titles and rhythms differ even when the full routing problem is identical.
    geometry: dict[tuple[str, str, str, str | None], dict[str, object]] = {}
    loops_out: dict[str, object] = {}
    for loop in loops:
        side: Literal["left", "right"] = "right" if loop.id == "server-macro" else "left"
        key = (side, loop.source_id, loop.target_id, loop.secondary_target_id)
        if key in geometry:
            by_figure = copy.deepcopy(geometry[key])
        else:
            by_figure = {}
            for variant_id, fig in resolved_figures.items():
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
        "rhythm": {k: dict(v) for k, v in LOOP_RHYTHMS.items()},
        "loops": loops_out,
    }
    validate_loop_choreography(payload, loops=loops, proportions=proportions)
    if use_default:
        _DEFAULT_CHOREOGRAPHY = copy.deepcopy(payload)
    return payload


def _iter_sampled_points(pts: Sequence[Sequence[float]], step: float = 4.0) -> list[Point2D]:
    sampled: list[Point2D] = []
    for idx in range(len(pts) - 1):
        x0, y0 = float(pts[idx][0]), float(pts[idx][1])
        x1, y1 = float(pts[idx + 1][0]), float(pts[idx + 1][1])
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(math.ceil(dist / step)))
        for k in range(steps + 1):
            frac = k / steps
            sampled.append((x0 + (x1 - x0) * frac, y0 + (y1 - y0) * frac))
    return sampled


def _validate_state_routes(
    loop_id: str,
    side: str,
    state_obj: Mapping[str, object],
    *,
    non_involved_centres: Sequence[tuple[str, Point2D]] = (),
    min_marker_clearance: float = 5.0,
) -> None:
    node = state_obj.get("node")
    if not isinstance(node, Sequence) or isinstance(node, str) or len(node) != 4:
        raise ValueError(f"loop {loop_id!r}: node must be [x, y, w, h]")
    nx, ny, nw, nh = (float(node[0]), float(node[1]), float(node[2]), float(node[3]))
    vx0, vy0, vx1, vy1 = VIEWBOX_BOUNDS
    if nx < vx0 or nx + nw > vx1 or ny < vy0 or ny + nh > vy1:
        raise ValueError(f"loop {loop_id!r}: decision node {node} clips outside viewBox")

    other_side: Literal["left", "right"] = "left" if side == "right" else "right"
    ox, oy = DECISION_NODES[other_side]

    segments = state_obj.get("segments")
    if not isinstance(segments, Sequence) or isinstance(segments, str) or len(segments) < 2:
        raise ValueError(f"loop {loop_id!r}: expected at least 2 routed segments")
    for seg in segments:
        if not isinstance(seg, Mapping):
            raise ValueError(f"loop {loop_id!r}: every segment must be a mapping")
        pts = seg.get("pts")
        if not isinstance(pts, Sequence) or isinstance(pts, str) or len(pts) < 2:
            raise ValueError(f"loop {loop_id!r}: segment must carry at least 2 points")
        for px, py in _iter_sampled_points(pts):
            if not (vx0 <= px <= vx1 and vy0 <= py <= vy1):
                raise ValueError(f"loop {loop_id!r}: route point ({px}, {py}) outside viewBox")
            if ox <= px <= ox + NODE_W and oy <= py <= oy + NODE_H:
                raise ValueError(f"loop {loop_id!r}: route enters opposite decision node")
            for other_id, (mx, my) in non_involved_centres:
                if math.hypot(px - mx, py - my) < min_marker_clearance:
                    raise ValueError(
                        f"loop {loop_id!r}: route violates clearance to marker {other_id!r}"
                    )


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

    prop_scale_by_id = {prop.id: prop.scale_x for prop in proportions}
    prop_ids = set(prop_scale_by_id)
    for loop_id, loop_spec in loops_by_id.items():
        r_item = rhythm[loop_id]
        if not isinstance(r_item, Mapping) or not str(r_item.get("caption", "")).strip():
            raise ValueError(f"loop {loop_id!r}: rhythm entry requires an illustrative caption")
        entry = loops_map[loop_id]
        if not isinstance(entry, Mapping):
            raise ValueError(f"loop {loop_id!r}: loop entry must be a mapping")
        side = str(entry.get("side", ""))
        if side not in ("left", "right"):
            raise ValueError(f"loop {loop_id!r}: side must be 'left' or 'right'")
        by_figure = entry.get("by_figure")
        if not isinstance(by_figure, Mapping) or set(by_figure.keys()) != {
            "neutral",
            "female",
            "male",
        }:
            raise ValueError(f"loop {loop_id!r}: by_figure must provide neutral/female/male")
        involved = {
            sid
            for sid in (loop_spec.source_id, loop_spec.target_id, loop_spec.secondary_target_id)
            if sid is not None
        }
        for variant_id, by_prop in by_figure.items():
            if not isinstance(by_prop, Mapping) or set(by_prop.keys()) != prop_ids:
                raise ValueError(f"loop {loop_id!r}/{variant_id}: missing proportion routes")
            fig_obj = figures[variant_id] if figures is not None else None
            for prop_id, by_view in by_prop.items():
                if not isinstance(by_view, Mapping) or "front" not in by_view:
                    raise ValueError(
                        f"loop {loop_id!r}/{variant_id}/{prop_id}: missing front route"
                    )
                scale_x = prop_scale_by_id[prop_id]
                for view_name, state_obj in by_view.items():
                    if not isinstance(state_obj, Mapping):
                        raise ValueError(
                            f"loop {loop_id!r}/{variant_id}/{prop_id}/{view_name}: "
                            "state route must be a mapping"
                        )
                    non_involved: list[tuple[str, Point2D]] = []
                    if fig_obj is not None and view_name in ("front", "back"):
                        vkey: BodyView = "front" if view_name == "front" else "back"
                        for sid, pl in fig_obj.placements[vkey].items():
                            if sid not in involved:
                                for pt in _scaled_endpoints(pl, scale_x):
                                    non_involved.append((sid, pt))
                    _validate_state_routes(
                        loop_id,
                        side,
                        state_obj,
                        non_involved_centres=non_involved,
                    )
