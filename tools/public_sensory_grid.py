# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Anatomy-aware routing grid for the Sensory diagrams
"""Convert SVG geometry into obstacles and route paths between sensor sites."""

from __future__ import annotations

import heapq
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Final, Literal

from tools.public_sensory_content import MarkerPlacement
from tools.public_sensory_figure import AXIS_X, HEAD_SITE_IDS, LANDMARK_Y, Point2D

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

# Existing paths have a higher crossing cost than the head or torso. A path
# can still reach the shared port when the surrounding obstacles leave no gap.
_TRACE_CELL: Final[int] = 3
_CELL_COST: Final[Mapping[int, float]] = {1: 1.0, 2: 5.0, _TRACE_CELL: 24.0}


def scale_x_coord(raw_x: float, scale_x: float) -> float:
    """Scale one anatomical horizontal coordinate around the body midline."""
    return round(AXIS_X + (raw_x - AXIS_X) * scale_x, 1)


def snap(point: Point2D) -> Point2D:
    """Project a marker or port onto the same grid used by the router."""
    return _pos(_cell(*point))


def _cell(x: float, y: float) -> tuple[int, int]:
    """Snap the SVG coordinate to its nearest in-bounds column and row."""
    cx = min(GRID_NX - 1, max(0, round((x - X_MIN) / GRID_STEP)))
    cy = min(GRID_NY - 1, max(0, round((y - Y_MIN) / GRID_STEP)))
    return (cx, cy)


def _pos(cell_xy: tuple[int, int]) -> Point2D:
    """Return the SVG coordinates of a grid cell."""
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
    """Bound each peripheral callout using its label text and alignment."""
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


def silhouette_grid(path_d: str, scale_x: float) -> bytearray:
    """Scanline-rasterise torso (1) and cranial (2) penalty cells for one silhouette."""
    poly = _sample_silhouette_polygon(path_d, scale_x)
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


def blocked_grid(
    placements: Mapping[str, MarkerPlacement],
    short_labels: Mapping[str, str],
    involved: frozenset[str],
    scale_x: float,
) -> bytearray:
    """Block callout label boxes, non-involved markers, and decision node boxes."""
    blocked = bytearray(_GRID_CELLS)

    def block_rect(x0: float, y0: float, x1: float, y1: float) -> None:
        """Mark all cells in a rectangle, including both edges."""
        a = _cell(x0, y0)
        b = _cell(x1, y1)
        for ix in range(a[0], b[0] + 1):
            for iy in range(a[1], b[1] + 1):
                blocked[iy * GRID_NX + ix] = 1

    for box in _label_boxes(placements, short_labels):
        block_rect(*box)

    for sid, placement in placements.items():
        if sid in involved:
            continue
        radius = 11.5 * (0.68 if sid in HEAD_SITE_IDS else 1.0) + 6.0
        for x, y in scaled_endpoints(placement, scale_x):
            for ix, iy in free_cells(x, y, radius):
                blocked[iy * GRID_NX + ix] = 1

    for nx, ny in DECISION_NODES.values():
        block_rect(nx - 4.0, ny - 4.0, nx + NODE_W + 4.0, ny + NODE_H + 4.0)

    return blocked


def free_cells(cx: float, cy: float, radius: float) -> list[tuple[int, int]]:
    """Find the cells in the marker or port access disc."""
    a = _cell(cx - radius, cy - radius)
    b = _cell(cx + radius, cy + radius)
    return [
        (ix, iy)
        for ix in range(a[0], b[0] + 1)
        for iy in range(a[1], b[1] + 1)
        if math.hypot(_pos((ix, iy))[0] - cx, _pos((ix, iy))[1] - cy) <= radius
    ]


def _reconstruct_path(state: int, previous: Mapping[int, int]) -> list[Point2D]:
    """Walk the predecessor chain from the goal back to the first grid cell."""
    states = [state]
    while state in previous:
        state = previous[state]
        states.append(state)
    return [_pos(((st // 9) % GRID_NX, (st // 9) // GRID_NX)) for st in reversed(states)]


def route_astar(
    blocked: bytearray,
    body: bytearray,
    start: Point2D,
    goal: Point2D,
    free: Sequence[tuple[int, int]],
) -> list[Point2D] | None:
    """Route an eight-direction path with a turn cost and marker exemptions.

    The obstacle and penalty grids share row-major SVG cells. An exemption
    opens only its own blocked cell. The penalty grid influences path cost
    without making a cell impassable. Return None for an unreachable goal.
    """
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
    cell_cost = _CELL_COST.get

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
            return _reconstruct_path(state_id, came_from)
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
            turn = turn_cost if prev_slot and prev_slot != slot else 0.0
            step = base_step + turn + cell_cost(body[ncid], 0.0)
            next_cost = cost + step
            # Two arrivals differ only in the first turn they would
            # pay on departure. Keep ties in the original heap order.
            if next_cost > arrival[ncid] + turn_cost:
                continue
            arrival[ncid] = min(arrival[ncid], next_cost)
            nstate = ncid * 9 + slot
            if next_cost < best.get(nstate, 1e18):
                best[nstate] = next_cost
                came_from[nstate] = state_id
                adx = abs(nx - gx)
                ady = abs(ny - gy)
                h = (adx + ady) - 0.586 * (adx if adx < ady else ady)
                heapq.heappush(open_heap, (next_cost + h, next_cost, nstate))
    return None


def scaled_endpoints(placement: MarkerPlacement, scale_x: float) -> list[Point2D]:
    """Project the single or paired marker into the selected body frame."""
    pts: list[Point2D] = [(scale_x_coord(placement.x, scale_x), placement.y)]
    if placement.x2 is not None and placement.y2 is not None:
        pts.append((scale_x_coord(placement.x2, scale_x), placement.y2))
    return pts


def _iter_sampled_points(
    pts: Sequence[Sequence[float]], step: float = GRID_STEP
) -> Iterator[Point2D]:
    """Walk a path at most one grid step at a time to mark a soft obstacle."""
    for idx in range(len(pts) - 1):
        x0, y0 = float(pts[idx][0]), float(pts[idx][1])
        x1, y1 = float(pts[idx + 1][0]), float(pts[idx + 1][1])
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(math.ceil(dist / step)))
        for k in range(steps + 1):
            frac = k / steps
            yield (x0 + (x1 - x0) * frac, y0 + (y1 - y0) * frac)


def checked_route_points(context: str, segment: object) -> list[Point2D]:
    """Bound all coordinates before computing distances or generating any samples."""
    if not isinstance(segment, Mapping):
        raise ValueError(f"{context}: every segment must be a mapping")
    points = segment.get("pts")
    if not isinstance(points, Sequence) or isinstance(points, str) or len(points) < 2:
        raise ValueError(f"{context}: segment must carry at least 2 points")
    checked: list[Point2D] = []
    x0, y0, x1, y1 = VIEWBOX_BOUNDS
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise ValueError(f"{context}: route point must be an (x, y) pair")
        x, y = pt
        if type(x) not in (float, int) or type(y) not in (float, int):
            raise ValueError(f"{context}: route point must use numbers")
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            raise ValueError(f"{context}: route point ({x}, {y}) outside viewBox")
        checked.append((x, y))
    return checked


def alternative_grid(
    body: bytearray, segments: Sequence[Mapping[str, object]], port: Point2D
) -> bytearray:
    """Discourage retracing the primary and output paths on the way to the shared port."""
    costs = body.copy()
    for segment in segments:
        points = checked_route_points("alternative route", segment)
        for x, y in _iter_sampled_points(points):
            for ix, iy in free_cells(x, y, 8.0):
                if math.dist(_pos((ix, iy)), port) > 12.0:
                    costs[iy * GRID_NX + ix] = _TRACE_CELL
    return costs
