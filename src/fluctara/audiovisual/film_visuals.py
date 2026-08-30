# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Channel film visual grammar
"""Mineral/cyan oscillator frames and truthful on-screen labels."""

from __future__ import annotations

from math import cos, pi, sin
from pathlib import Path
from typing import Final

import numpy as np
import numpy.typing as npt

from fluctara.audiovisual.film_timeline import FilmProfile, oscillator_frame

RgbFrame = npt.NDArray[np.uint8]

BACKGROUND: Final = (7, 13, 18)
GRID: Final = (17, 35, 42)
CYAN: Final = (0, 212, 255)
CYAN_SOFT: Final = (0, 145, 177)
MINERAL: Final = (72, 92, 101)
AMBER: Final = (231, 164, 62)
FONT_PATH: Final = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
FONT_LICENCE_PATH: Final = Path("/usr/share/doc/fonts-dejavu-core/copyright")


def _draw_points(
    frame: RgbFrame,
    x_values: npt.NDArray[np.int64],
    y_values: npt.NDArray[np.int64],
    colour: tuple[int, int, int],
    radius: int,
) -> None:
    height, width, _ = frame.shape
    for offset_y in range(-radius, radius + 1):
        for offset_x in range(-radius, radius + 1):
            if offset_x * offset_x + offset_y * offset_y > radius * radius:
                continue
            x = np.clip(x_values + offset_x, 0, width - 1)
            y = np.clip(y_values + offset_y, 0, height - 1)
            frame[y, x] = colour


def _draw_polyline(
    frame: RgbFrame,
    x_values: npt.NDArray[np.float64],
    y_values: npt.NDArray[np.float64],
    colour: tuple[int, int, int],
    radius: int = 1,
) -> None:
    x = np.rint(x_values).astype(np.int64)
    y = np.rint(y_values).astype(np.int64)
    steps = np.maximum(np.abs(np.diff(x)), np.abs(np.diff(y)))
    dense_x: list[int] = []
    dense_y: list[int] = []
    for index, step in enumerate(steps):
        count = max(1, int(step))
        dense_x.extend(np.rint(np.linspace(x[index], x[index + 1], count + 1)).astype(int))
        dense_y.extend(np.rint(np.linspace(y[index], y[index + 1], count + 1)).astype(int))
    _draw_points(
        frame,
        np.asarray(dense_x, dtype=np.int64),
        np.asarray(dense_y, dtype=np.int64),
        colour,
        radius,
    )


def render_mathematical_frame(profile: FilmProfile, frame_index: int) -> RgbFrame:
    """Render one low-flash oscillator and phase-wheel frame as RGB pixels."""

    state = oscillator_frame(frame_index, profile)
    frame = np.empty((profile.height, profile.width, 3), dtype=np.uint8)
    frame[:] = BACKGROUND
    grid_step = max(24, profile.width // 16)
    frame[:, ::grid_step] = GRID
    frame[::grid_step, :] = GRID

    vertical = profile.vertical
    plot_left = int(profile.width * (0.08 if not vertical else 0.10))
    plot_right = int(profile.width * (0.64 if not vertical else 0.90))
    plot_top = int(profile.height * (0.22 if not vertical else 0.12))
    plot_bottom = int(profile.height * (0.76 if not vertical else 0.45))
    x = np.linspace(
        plot_left,
        plot_right,
        max(64, plot_right - plot_left),
        dtype=np.float64,
    )
    phase_x = np.linspace(0.0, 8.0 * pi, x.size, dtype=np.float64)
    colours = (CYAN, CYAN_SOFT, MINERAL, AMBER)
    amplitude = (plot_bottom - plot_top) * (0.12 + 0.11 * state.coherence_control)
    centre = (plot_top + plot_bottom) / 2.0
    for phase, colour in zip(state.phases, colours, strict=True):
        y = np.asarray(centre + np.sin(phase_x + phase) * amplitude, dtype=np.float64)
        _draw_polyline(frame, x, y, colour)

    wheel_cx = int(profile.width * (0.82 if not vertical else 0.50))
    wheel_cy = int(profile.height * (0.47 if not vertical else 0.66))
    wheel_radius = int(min(profile.width, profile.height) * (0.17 if not vertical else 0.28))
    angle = np.linspace(0.0, 2.0 * pi, 480)
    _draw_polyline(
        frame,
        wheel_cx + np.cos(angle) * wheel_radius,
        wheel_cy + np.sin(angle) * wheel_radius,
        MINERAL,
    )
    for phase, colour in zip(state.phases, colours, strict=True):
        dot_x = wheel_cx + cos(phase) * wheel_radius
        dot_y = wheel_cy + sin(phase) * wheel_radius
        _draw_polyline(
            frame,
            np.asarray([wheel_cx, dot_x], dtype=np.float64),
            np.asarray([wheel_cy, dot_y], dtype=np.float64),
            colour,
        )
        _draw_points(
            frame,
            np.asarray([int(dot_x)], dtype=np.int64),
            np.asarray([int(dot_y)], dtype=np.int64),
            colour,
            max(2, min(profile.width, profile.height) // 180),
        )

    bar_left = int(profile.width * 0.10)
    bar_right = int(profile.width * 0.90)
    bar_top = int(profile.height * 0.88)
    bar_height = max(4, profile.height // 100)
    frame[bar_top : bar_top + bar_height, bar_left:bar_right] = MINERAL
    filled = bar_left + int((bar_right - bar_left) * state.order_parameter)
    frame[bar_top : bar_top + bar_height, bar_left:filled] = CYAN
    return frame


def escape_drawtext(value: str) -> str:
    """Escape one literal for ffmpeg's drawtext filter syntax."""

    return value.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def text_filters(profile: FilmProfile) -> str:
    """Return the shared factual title and boundary label filters."""

    font = escape_drawtext(str(FONT_PATH))
    status = escape_drawtext(profile.status_label)
    title = escape_drawtext(profile.title)
    boundary_filters: tuple[str, ...]
    if profile.vertical:
        size = max(5, min(profile.height // 32, profile.width // 18))
        small = max(5, min(profile.height // 56, profile.width // 30))
        boundary_filters = (
            (
                f"drawtext=fontfile='{font}':text='Not EEG. Not a brain measurement.':"
                f"fontcolor=0xe7a43e:fontsize={small}:x=w*0.06:y=h*0.80:"
                f"enable='gte(t,{max(0.0, profile.duration_s - 8.0):.3f})'"
            ),
            (
                f"drawtext=fontfile='{font}':text='No personal outcome claimed.':"
                f"fontcolor=0xe7a43e:fontsize={small}:x=w*0.06:y=h*0.835:"
                f"enable='gte(t,{max(0.0, profile.duration_s - 8.0):.3f})'"
            ),
        )
    else:
        size = max(18, profile.height // 28)
        small = max(14, profile.height // 44)
        boundary = escape_drawtext("Not EEG. Not a brain measurement. No personal outcome claimed.")
        boundary_filters = (
            (
                f"drawtext=fontfile='{font}':text='{boundary}':"
                f"fontcolor=0xe7a43e:fontsize={small}:x=w*0.06:y=h*0.81:"
                f"enable='gte(t,{max(0.0, profile.duration_s - 8.0):.3f})'"
            ),
        )
    common = (
        f"drawtext=fontfile='{font}':text='{status}':fontcolor=0x00d4ff:fontsize={small}:x=w*0.06:y=h*0.07",
        f"drawtext=fontfile='{font}':text='{title}':fontcolor=0xe8eff0:fontsize={size}:x=w*0.06:y=h*0.12:enable='between(t,0,8)'",
        (
            f"drawtext=fontfile='{font}':text='R = |mean(exp(i theta))|':"
            f"fontcolor=0xe8eff0:fontsize={size}:x=w*0.06:y=h*0.12:"
            "enable='between(t,8,28)'"
        ),
    )
    return ",".join((*common, *boundary_filters))
