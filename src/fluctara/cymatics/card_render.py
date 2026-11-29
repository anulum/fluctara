# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resonance Card wavefield and footer rendering
"""Render the card wavefield and paint its footer: title, duration, tier, study, key ID and code."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from fluctara.cymatics.card_models import ResonanceCardPayload
from fluctara.cymatics.catalogue import PALETTES
from fluctara.cymatics.images import (
    CurveValues,
    GridValues,
    Implementation,
    SpectrumValues,
    TraceValues,
    _curve_pixels,
    _grid_pixels,
    _trace_pixels,
)
from fluctara.cymatics.studies import (
    ChladniStudy,
    ColourScheme,
    FaradayStudy,
    LissajousStudy,
    OscilloscopeStudy,
    ScpnStudy,
    Study,
)
from fluctara.cymatics.ttf_raster import draw_unicode_text_line

# Compact 5x7 mixed-case ASCII + base64url bitmap glyphs (each row is a 5-bit mask, MSB left).
_FONT_5X7: dict[str, tuple[int, int, int, int, int, int, int]] = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "J": (0x07, 0x02, 0x02, 0x02, 0x12, 0x12, 0x0C),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11),
    "N": (0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11),
    "Y": (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F),
    "a": (0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F),
    "b": (0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x1E),
    "c": (0x00, 0x00, 0x0E, 0x10, 0x10, 0x11, 0x0E),
    "d": (0x01, 0x01, 0x0F, 0x11, 0x11, 0x11, 0x0F),
    "e": (0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E),
    "f": (0x06, 0x09, 0x08, 0x1C, 0x08, 0x08, 0x08),
    "g": (0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x0E),
    "h": (0x10, 0x10, 0x16, 0x19, 0x11, 0x11, 0x11),
    "i": (0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E),
    "j": (0x02, 0x00, 0x06, 0x02, 0x02, 0x12, 0x0C),
    "k": (0x10, 0x10, 0x12, 0x14, 0x18, 0x14, 0x12),
    "l": (0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "m": (0x00, 0x00, 0x1A, 0x15, 0x15, 0x15, 0x15),
    "n": (0x00, 0x00, 0x16, 0x19, 0x11, 0x11, 0x11),
    "o": (0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E),
    "p": (0x00, 0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10),
    "q": (0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x01),
    "r": (0x00, 0x00, 0x16, 0x19, 0x10, 0x10, 0x10),
    "s": (0x00, 0x00, 0x0F, 0x10, 0x0E, 0x01, 0x1E),
    "t": (0x08, 0x08, 0x1C, 0x08, 0x08, 0x09, 0x06),
    "u": (0x00, 0x00, 0x11, 0x11, 0x11, 0x13, 0x0D),
    "v": (0x00, 0x00, 0x11, 0x11, 0x11, 0x0A, 0x04),
    "w": (0x00, 0x00, 0x11, 0x11, 0x15, 0x15, 0x0A),
    "x": (0x00, 0x00, 0x11, 0x0A, 0x04, 0x0A, 0x11),
    "y": (0x00, 0x11, 0x11, 0x0F, 0x01, 0x11, 0x0E),
    "z": (0x00, 0x00, 0x1F, 0x02, 0x04, 0x08, 0x1F),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "2": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F),
    "3": (0x1E, 0x01, 0x01, 0x0E, 0x01, 0x01, 0x1E),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    "_": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C),
    ",": (0x00, 0x00, 0x00, 0x00, 0x04, 0x04, 0x08),
    ":": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00),
    "/": (0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10),
    "|": (0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "(": (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02),
    ")": (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08),
    "#": (0x0A, 0x0A, 0x1F, 0x0A, 0x1F, 0x0A, 0x0A),
    "+": (0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00),
    "=": (0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00),
    "'": (0x04, 0x04, 0x08, 0x00, 0x00, 0x00, 0x00),
    '"': (0x0A, 0x0A, 0x00, 0x00, 0x00, 0x00, 0x00),
    "!": (0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04),
    "?": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x00, 0x04),
}


def _to_bitmap_label(text: str) -> str:
    """Convert Unicode text to a deterministic ASCII fallback when no TTF font is installed."""
    stripped = text.strip()
    if not stripped:
        return "Resonance Card"
    parts: list[str] = []
    ascii_buf: list[str] = []
    for ch in stripped:
        if 32 <= ord(ch) <= 126:
            ascii_buf.append(ch)
        else:
            if ascii_buf:
                parts.append("".join(ascii_buf).strip())
                ascii_buf = []
            parts.append(f"U+{ord(ch):04X}")
    if ascii_buf:
        parts.append("".join(ascii_buf).strip())
    rendered = " ".join(part for part in parts if part)
    return rendered or "Resonance Card"


def _format_duration_label(duration_seconds: int) -> str:
    """Format duration in seconds into a concise footer readout (e.g. ``17m 00s``)."""
    mins, secs = divmod(duration_seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {mins:02d}m {secs:02d}s"
    if mins > 0:
        return f"{mins}m {secs:02d}s"
    return f"{secs}s"


def _draw_bitmap_line(
    canvas: NDArray[np.uint8],
    text: str,
    *,
    x0: int,
    y0: int,
    max_x: int,
    scale: int,
    colour: tuple[int, int, int],
) -> None:
    """Paint one crisp case-preserving bitmap text line inside ``[x0, max_x)``."""
    h, w, _ = canvas.shape
    step_x = 6 * scale
    rgb = np.asarray(colour, dtype=np.uint8)
    cx = x0
    for ch in text:
        if cx + 5 * scale > max_x or cx + 5 * scale > w:
            break
        glyph = _FONT_5X7.get(ch) or _FONT_5X7.get(ch.upper()) or _FONT_5X7["?"]
        for row_idx, bits in enumerate(glyph):
            ry = y0 + row_idx * scale
            if ry + scale > h:
                continue
            for col_idx in range(5):
                if (bits >> (4 - col_idx)) & 1:
                    rx = cx + col_idx * scale
                    canvas[ry : ry + scale, rx : rx + scale, :] = rgb
        cx += step_x


def _wrap_ttf_title_lines(
    title: str,
    *,
    usable_w: int,
    pixel_height: int,
    fonts: tuple[Any, ...],
) -> list[str]:
    """Wrap ``title`` across as many lines as needed so every glyph fits inside ``usable_w``."""
    lines: list[str] = []
    cur_chars: list[str] = []
    cur_w = 0
    for ch in title:
        glyph_ch = " " if ch in ("\r", "\n", "\t") else ch
        font = next((f for f in fonts if f.has_char(glyph_ch)), None)
        adv = (
            font.rasterise(glyph_ch, pixel_height).advance_px if font is not None else pixel_height
        )
        if cur_chars and cur_w + adv > usable_w:
            lines.append("".join(cur_chars).rstrip())
            cur_chars = []
            cur_w = 0
            if glyph_ch == " ":
                continue
        cur_chars.append(glyph_ch)
        cur_w += adv
    if cur_chars:
        lines.append("".join(cur_chars).rstrip())
    return [line for line in lines if line] or ["Resonance Card"]


def _wrap_fixed_width(text: str, chars_per_line: int) -> list[str]:
    """Wrap text into complete fixed-width chunks without dropping trailing characters."""
    width = max(1, chars_per_line)
    if not text:
        return []
    return [text[i : i + width] for i in range(0, len(text), width)]


@dataclass(frozen=True, slots=True)
class _FooterLayout:
    use_ttf: bool
    title_lines: tuple[str, ...]
    title_px: int
    title_scale: int
    title_line_step: int
    meta_1_lines: tuple[str, ...]
    meta_2_lines: tuple[str, ...]
    code_lines: tuple[str, ...]
    code_line_step: int
    required_height: int


def _plan_footer_layout(
    *,
    usable_w: int,
    payload: ResonanceCardPayload,
    token: str,
    fonts: tuple[Any, ...],
) -> _FooterLayout:
    """Compute exact footer wraps and height so title, tier, key ID and code never clip."""
    title_text = payload.p.strip() or "Resonance Card"
    chars_1x = max(16, usable_w // 6)
    can_render_native = bool(fonts) and all(
        ch.isspace() or any(font.has_char(ch) for font in fonts) for ch in title_text
    )
    if can_render_native:
        title_px = 18 if usable_w >= 320 else 13
        title_lines = _wrap_ttf_title_lines(
            title_text, usable_w=usable_w, pixel_height=title_px, fonts=fonts
        )
        if len(title_lines) > 2 and title_px > 13:
            title_px = 13
            title_lines = _wrap_ttf_title_lines(
                title_text, usable_w=usable_w, pixel_height=title_px, fonts=fonts
            )
        title_scale = 1
        title_line_step = title_px + 3
    else:
        title_label = _to_bitmap_label(title_text)
        chars_2x = max(12, usable_w // 12)
        if len(title_label) <= chars_2x * 2 and usable_w >= 320:
            title_scale = 2
            title_lines = _wrap_fixed_width(title_label, chars_2x)
            title_line_step = 9 * title_scale + 3
        else:
            title_scale = 1
            title_lines = _wrap_fixed_width(title_label, chars_1x)
            title_line_step = 9
        title_px = 7 * title_scale

    dur_label = _format_duration_label(payload.d)
    meta_1 = f"Duration: {dur_label} ({payload.d}s) | Tier: {payload.ev}"
    meta_2 = f"Study: {payload.k} | Card: {payload.id} | Key: {payload.kid}"
    meta_1_lines = _wrap_fixed_width(meta_1, chars_1x)
    meta_2_lines = _wrap_fixed_width(meta_2, chars_1x)
    code_lines = _wrap_fixed_width(f"Code: {token}", chars_1x)
    code_line_step = 9

    # Vertical budget: top pad (12) + header (12) + title lines + gap (2)
    # + meta_1 lines (9 ea) + meta_2 lines (9 ea) + verify URL (10) + code lines + bottom pad (12)
    required_height = (
        12
        + 12
        + len(title_lines) * title_line_step
        + 2
        + len(meta_1_lines) * 9
        + len(meta_2_lines) * 9
        + 10
        + len(code_lines) * code_line_step
        + 12
    )
    return _FooterLayout(
        use_ttf=can_render_native,
        title_lines=tuple(title_lines),
        title_px=title_px,
        title_scale=title_scale,
        title_line_step=title_line_step,
        meta_1_lines=tuple(meta_1_lines),
        meta_2_lines=tuple(meta_2_lines),
        code_lines=tuple(code_lines),
        code_line_step=code_line_step,
        required_height=required_height,
    )


def _paint_footer_metadata(
    canvas: NDArray[np.uint8],
    *,
    wave_h: int,
    footer_h: int,
    left_max_x: int,
    payload: ResonanceCardPayload,
    layout: _FooterLayout,
) -> None:
    """Paint complete programme title, duration, tier, study, and case-exact verification code."""
    x0 = 20
    max_y = wave_h + footer_h - 8
    y = wave_h + 12

    _draw_bitmap_line(
        canvas,
        "FLUCTARA RESONANCE CARD",
        x0=x0,
        y0=y,
        max_x=left_max_x,
        scale=1,
        colour=(84, 220, 238),
    )
    y += 12

    if layout.use_ttf:
        baseline_offset = max(9, int(round(layout.title_px * 0.82)))
        for line in layout.title_lines:
            if y + layout.title_px > max_y:
                break
            draw_unicode_text_line(
                canvas,
                line,
                x0=x0,
                baseline_y=y + baseline_offset,
                max_x=left_max_x,
                pixel_height=layout.title_px,
                colour=(244, 248, 252),
            )
            y += layout.title_line_step
    else:
        for line in layout.title_lines:
            if y + 7 * layout.title_scale > max_y:
                break
            _draw_bitmap_line(
                canvas,
                line,
                x0=x0,
                y0=y,
                max_x=left_max_x,
                scale=layout.title_scale,
                colour=(244, 248, 252),
            )
            y += layout.title_line_step
    y += 2

    _ = payload
    for chunk in layout.meta_1_lines:
        if y + 7 > max_y:
            break
        _draw_bitmap_line(
            canvas,
            chunk,
            x0=x0,
            y0=y,
            max_x=left_max_x,
            scale=1,
            colour=(196, 214, 226),
        )
        y += 9

    for chunk in layout.meta_2_lines:
        if y + 7 > max_y:
            break
        _draw_bitmap_line(
            canvas,
            chunk,
            x0=x0,
            y0=y,
            max_x=left_max_x,
            scale=1,
            colour=(168, 194, 210),
        )
        y += 9

    if y + 8 <= max_y:
        _draw_bitmap_line(
            canvas,
            "Verify: app.fluctara.com/verify/card",
            x0=x0,
            y0=y,
            max_x=left_max_x,
            scale=1,
            colour=(132, 162, 180),
        )
        y += 10

    # Complete case-exact wrapped verification code so every glyph fits inside the sized footer.
    for chunk in layout.code_lines:
        if y + 7 > max_y:
            break
        _draw_bitmap_line(
            canvas,
            chunk,
            x0=x0,
            y0=y,
            max_x=left_max_x,
            scale=1,
            colour=(126, 210, 224),
        )
        y += layout.code_line_step


def _render_wavefield_rgb(
    study: Study, colour_scheme: ColourScheme, width: int, height: int
) -> tuple[NDArray[np.uint8], Implementation]:
    from fluctara.cymatics.generator import CymaticsGenerator

    resolution = (
        study.resolution if isinstance(study, ChladniStudy | FaradayStudy | ScpnStudy) else 128
    )
    generator = CymaticsGenerator(resolution)
    if isinstance(study, ChladniStudy | FaradayStudy | ScpnStudy):
        if isinstance(study, ChladniStudy):
            result = generator.chladni(study.m, study.n, study.frequency)
        elif isinstance(study, FaradayStudy):
            result = generator.faraday(study.frequency, study.amplitude, study.viscosity)
        else:
            result = generator.scpn_mapped_pattern(study.layer, study.phase)
        grid = GridValues.model_validate(result)
        pixels = _grid_pixels(
            np.asarray(grid.data, dtype=np.float64), width, height, isinstance(study, FaradayStudy)
        )
        implementation = grid.implementation
    elif isinstance(study, LissajousStudy):
        curve = CurveValues.model_validate(
            generator.lissajous(study.freq_x, study.freq_y, study.phase, study.n_points)
        )
        pixels = _curve_pixels(curve.x, curve.y, width, height)
        implementation = curve.implementation
    elif isinstance(study, OscilloscopeStudy):
        trace = TraceValues.model_validate(
            generator.oscilloscope(
                study.frequencies, study.amplitudes, study.duration_ms, study.sample_rate
            )
        )
        pixels = _trace_pixels(trace.data, width, height, False)
        implementation = trace.implementation
    else:
        spectrum = SpectrumValues.model_validate(
            generator.spectrum(study.signal, study.frequencies, study.sample_rate)
        )
        pixels = _trace_pixels(spectrum.magnitude_db, width, height, True)
        implementation = spectrum.implementation

    stops = np.asarray(PALETTES[colour_scheme], dtype=np.float64)
    positions = np.linspace(0, 1, len(stops))
    rgb = np.stack([np.interp(pixels, positions, stops[:, ch]) for ch in range(3)], axis=-1)
    return np.rint(rgb).astype(np.uint8), implementation
