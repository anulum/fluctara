# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pure-Python TrueType Unicode Glyph Rasteriser
"""Zero-dependency TrueType (``glyf``) Unicode glyph rasteriser for PNG card footers.

Parses standard SFNT TrueType files (``head``, ``maxp``, ``hhea``, ``hmtx``, ``cmap``
format 4 & 12, ``loca``, ``glyf`` simple and compound outlines) directly from system
fonts (such as ``DroidSansFallbackFull.ttf`` and ``DejaVuSans.ttf``) using only the
Python standard library and NumPy so localised scripts (Japanese, CJK, accented Latin,
Cyrillic, Greek, Arabic) render in their native script on exported PNG cards without
external imaging libraries.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

_SYSTEM_FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/truetype/takao-gothic/TakaoPGothic.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
)

_CURVE_STEPS = 6
_SUPERSAMPLE = 2


@dataclass(frozen=True, slots=True)
class RasterisedGlyph:
    """Anti-aliased monochrome bitmap and horizontal metrics for one Unicode glyph.

    Attributes
    ----------
    alpha : NDArray[np.float32]
        Coverage mask in ``[0.0, 1.0]`` with shape ``(height, width)``.
    x_offset : int
        Horizontal pixel bearing relative to the current pen x position.
    y_offset : int
        Vertical pixel offset from the text baseline (negative means above baseline).
    advance_px : int
        Horizontal pen advance in pixels.
    """

    alpha: NDArray[np.float32]
    x_offset: int
    y_offset: int
    advance_px: int


class TrueTypeFont:
    """Minimal read-only TrueType (``glyf``) parser and scanline rasteriser."""

    def __init__(self, data: bytes) -> None:
        """Load SFNT table directory, metrics, and Unicode cmap from raw TTF bytes."""
        self._data = data
        sfnt, num_tables = struct.unpack_from(">IH", data, 0)
        if sfnt not in (0x00010000, 0x74727565):
            raise ValueError("not a TrueType glyf font")
        self._tables: dict[str, tuple[int, int]] = {}
        for idx in range(num_tables):
            off = 12 + idx * 16
            tag = data[off : off + 4].decode("latin1")
            t_off, t_len = struct.unpack_from(">II", data, off + 8)
            self._tables[tag] = (t_off, t_len)
        for req in ("head", "maxp", "hhea", "hmtx", "cmap", "loca", "glyf"):
            if req not in self._tables:
                raise ValueError(f"font missing required table {req!r}")

        head_off, _ = self._tables["head"]
        self.units_per_em: int = struct.unpack_from(">H", data, head_off + 18)[0]
        self._index_to_loc_format: int = struct.unpack_from(">h", data, head_off + 50)[0]

        maxp_off, _ = self._tables["maxp"]
        self.num_glyphs: int = struct.unpack_from(">H", data, maxp_off + 4)[0]

        hhea_off, _ = self._tables["hhea"]
        self.ascent: int = struct.unpack_from(">h", data, hhea_off + 4)[0]
        self.descent: int = struct.unpack_from(">h", data, hhea_off + 6)[0]
        self._num_h_metrics: int = struct.unpack_from(">H", data, hhea_off + 34)[0]

        self._cmap: dict[int, int] = self._parse_cmap()
        self._glyph_cache: dict[tuple[int, int], RasterisedGlyph] = {}

    def _parse_cmap(self) -> dict[int, int]:
        """Parse the best Unicode ``cmap`` subtable (format 12 preferred, else format 4)."""
        cmap_off, _ = self._tables["cmap"]
        _, num_subtables = struct.unpack_from(">HH", self._data, cmap_off)
        fmt12_off: int | None = None
        fmt4_off: int | None = None
        for idx in range(num_subtables):
            rec_off = cmap_off + 4 + idx * 8
            platform_id, encoding_id, sub_rel = struct.unpack_from(">HHI", self._data, rec_off)
            sub_off = cmap_off + sub_rel
            fmt = struct.unpack_from(">H", self._data, sub_off)[0]
            is_unicode = platform_id == 0 or (platform_id == 3 and encoding_id in (1, 10))
            if not is_unicode:
                continue
            if fmt == 12 and fmt12_off is None:
                fmt12_off = sub_off
            elif fmt == 4 and fmt4_off is None:
                fmt4_off = sub_off
        if fmt12_off is not None:
            return self._parse_cmap_format12(fmt12_off)
        if fmt4_off is not None:
            return self._parse_cmap_format4(fmt4_off)
        return {}

    def _parse_cmap_format12(self, sub_off: int) -> dict[int, int]:
        """Decode segmented coverage format 12 (full Unicode BMP + astral planes)."""
        num_groups = struct.unpack_from(">I", self._data, sub_off + 12)[0]
        mapping: dict[int, int] = {}
        pos = sub_off + 16
        for _ in range(num_groups):
            start_cp, end_cp, start_gid = struct.unpack_from(">III", self._data, pos)
            pos += 12
            if end_cp - start_cp > 65536:
                continue
            for cp in range(start_cp, end_cp + 1):
                mapping[cp] = start_gid + (cp - start_cp)
        return mapping

    def _parse_cmap_format4(self, sub_off: int) -> dict[int, int]:
        """Decode segment-mapping-to-delta format 4 (Unicode BMP)."""
        seg_count_x2 = struct.unpack_from(">H", self._data, sub_off + 6)[0]
        seg_count = seg_count_x2 // 2
        end_off = sub_off + 14
        start_off = end_off + seg_count_x2 + 2
        delta_off = start_off + seg_count_x2
        range_off = delta_off + seg_count_x2
        mapping: dict[int, int] = {}
        for idx in range(seg_count):
            end_cp = struct.unpack_from(">H", self._data, end_off + idx * 2)[0]
            start_cp = struct.unpack_from(">H", self._data, start_off + idx * 2)[0]
            id_delta = struct.unpack_from(">h", self._data, delta_off + idx * 2)[0]
            id_range_pos = range_off + idx * 2
            id_range = struct.unpack_from(">H", self._data, id_range_pos)[0]
            if start_cp == 0xFFFF and end_cp == 0xFFFF:
                break
            for cp in range(start_cp, end_cp + 1):
                if id_range == 0:
                    gid = (cp + id_delta) & 0xFFFF
                else:
                    gid_addr = id_range_pos + id_range + (cp - start_cp) * 2
                    raw_gid = struct.unpack_from(">H", self._data, gid_addr)[0]
                    gid = 0 if raw_gid == 0 else (raw_gid + id_delta) & 0xFFFF
                if gid != 0:
                    mapping[cp] = gid
        return mapping

    def has_char(self, ch: str) -> bool:
        """Return whether this font contains a non-missing glyph for ``ch``."""
        if ch == " ":
            return True
        return self._cmap.get(ord(ch), 0) != 0

    def _advance_width(self, gid: int) -> int:
        """Return horizontal advance width in font design units for ``gid``."""
        hmtx_off, _ = self._tables["hmtx"]
        idx = min(gid, self._num_h_metrics - 1)
        return int(struct.unpack_from(">H", self._data, hmtx_off + idx * 4)[0])

    def _glyph_slice(self, gid: int) -> tuple[int, int]:
        """Return ``(offset, length)`` inside ``self._data`` for glyph ``gid``."""
        loca_off, _ = self._tables["loca"]
        glyf_off, _ = self._tables["glyf"]
        if self._index_to_loc_format == 0:
            g0 = struct.unpack_from(">H", self._data, loca_off + gid * 2)[0] * 2
            g1 = struct.unpack_from(">H", self._data, loca_off + (gid + 1) * 2)[0] * 2
        else:
            g0 = struct.unpack_from(">I", self._data, loca_off + gid * 4)[0]
            g1 = struct.unpack_from(">I", self._data, loca_off + (gid + 1) * 4)[0]
        return glyf_off + g0, max(0, g1 - g0)

    def _read_contours(self, gid: int, depth: int = 0) -> list[list[tuple[float, float, bool]]]:
        """Extract outline contours ``[(x, y, on_curve), ...]`` in font design units."""
        if depth > 6 or gid < 0 or gid >= self.num_glyphs:
            return []
        off, length = self._glyph_slice(gid)
        if length < 10:
            return []
        num_contours = struct.unpack_from(">h", self._data, off)[0]
        if num_contours == 0:
            return []
        if num_contours > 0:
            return self._read_simple_contours(off, num_contours)
        return self._read_compound_contours(off + 10, depth + 1)

    def _read_simple_contours(
        self, off: int, num_contours: int
    ) -> list[list[tuple[float, float, bool]]]:
        """Decode one TrueType simple glyph into point contours."""
        end_pts = list(struct.unpack_from(f">{num_contours}H", self._data, off + 10))
        num_pts = end_pts[-1] + 1
        pos = off + 10 + num_contours * 2
        inst_len = struct.unpack_from(">H", self._data, pos)[0]
        pos += 2 + inst_len

        flags: list[int] = []
        while len(flags) < num_pts:
            flag = self._data[pos]
            pos += 1
            flags.append(flag)
            if flag & 0x08:
                repeat = self._data[pos]
                pos += 1
                flags.extend([flag] * repeat)

        xs: list[int] = []
        cur_x = 0
        for flag in flags:
            if flag & 0x02:
                dx = self._data[pos]
                pos += 1
                cur_x += dx if (flag & 0x10) else -dx
            elif not (flag & 0x10):
                cur_x += struct.unpack_from(">h", self._data, pos)[0]
                pos += 2
            xs.append(cur_x)

        ys: list[int] = []
        cur_y = 0
        for flag in flags:
            if flag & 0x04:
                dy = self._data[pos]
                pos += 1
                cur_y += dy if (flag & 0x20) else -dy
            elif not (flag & 0x20):
                cur_y += struct.unpack_from(">h", self._data, pos)[0]
                pos += 2
            ys.append(cur_y)

        contours: list[list[tuple[float, float, bool]]] = []
        start_idx = 0
        for end_idx in end_pts:
            pts = [
                (float(xs[i]), float(ys[i]), bool(flags[i] & 0x01))
                for i in range(start_idx, end_idx + 1)
            ]
            if len(pts) >= 2:
                contours.append(pts)
            start_idx = end_idx + 1
        return contours

    def _read_compound_contours(
        self, pos: int, depth: int
    ) -> list[list[tuple[float, float, bool]]]:
        """Decode a TrueType compound glyph by transforming its component outlines."""
        contours: list[list[tuple[float, float, bool]]] = []
        while True:
            flags, comp_gid = struct.unpack_from(">HH", self._data, pos)
            pos += 4
            if flags & 0x0001:
                arg1, arg2 = struct.unpack_from(">hh", self._data, pos)
                pos += 4
            else:
                arg1, arg2 = struct.unpack_from(">bb", self._data, pos)
                pos += 2
            a, b, c, d = 1.0, 0.0, 0.0, 1.0
            if flags & 0x0008:
                s = struct.unpack_from(">h", self._data, pos)[0] / 16384.0
                pos += 2
                a, d = s, s
            elif flags & 0x0040:
                a = struct.unpack_from(">h", self._data, pos)[0] / 16384.0
                d = struct.unpack_from(">h", self._data, pos + 2)[0] / 16384.0
                pos += 4
            elif flags & 0x0080:
                a = struct.unpack_from(">h", self._data, pos)[0] / 16384.0
                b = struct.unpack_from(">h", self._data, pos + 2)[0] / 16384.0
                c = struct.unpack_from(">h", self._data, pos + 4)[0] / 16384.0
                d = struct.unpack_from(">h", self._data, pos + 6)[0] / 16384.0
                pos += 8
            dx, dy = (float(arg1), float(arg2)) if (flags & 0x0002) else (0.0, 0.0)
            for comp_contour in self._read_contours(comp_gid, depth):
                contours.append(
                    [
                        (a * x + c * y + dx, b * x + d * y + dy, on_curve)
                        for x, y, on_curve in comp_contour
                    ]
                )
            if not (flags & 0x0020):
                break
        return contours

    def rasterise(self, ch: str, pixel_height: int) -> RasterisedGlyph:
        """Rasterise ``ch`` at ``pixel_height`` pixels per em with 2x2 supersampling."""
        gid = self._cmap.get(ord(ch), 0)
        key = (gid, pixel_height)
        cached = self._glyph_cache.get(key)
        if cached is not None:
            return cached

        scale = pixel_height / float(self.units_per_em)
        advance_px = max(1, round(self._advance_width(gid) * scale))
        contours = self._read_contours(gid) if gid != 0 else []
        if not contours:
            empty = RasterisedGlyph(
                alpha=np.zeros((0, 0), dtype=np.float32),
                x_offset=0,
                y_offset=0,
                advance_px=advance_px,
            )
            self._glyph_cache[key] = empty
            return empty

        edges: list[tuple[float, float, float, float]] = []
        min_x = float("inf")
        max_x = float("-inf")
        min_y = float("inf")
        max_y = float("-inf")
        for contour in contours:
            poly = _flatten_contour(contour, scale)
            if len(poly) < 2:
                continue
            for idx in range(len(poly)):
                x0, y0 = poly[idx]
                x1, y1 = poly[(idx + 1) % len(poly)]
                # Flip y: font y increases upward, image y increases downward.
                iy0 = -y0
                iy1 = -y1
                min_x = min(min_x, x0, x1)
                max_x = max(max_x, x0, x1)
                min_y = min(min_y, iy0, iy1)
                max_y = max(max_y, iy0, iy1)
                if iy0 != iy1:
                    edges.append((x0, iy0, x1, iy1))

        if not edges or not np.isfinite(min_x):
            empty = RasterisedGlyph(
                alpha=np.zeros((0, 0), dtype=np.float32),
                x_offset=0,
                y_offset=0,
                advance_px=advance_px,
            )
            self._glyph_cache[key] = empty
            return empty

        bx0 = int(np.floor(min_x)) - 1
        by0 = int(np.floor(min_y)) - 1
        bw = max(1, int(np.ceil(max_x)) - bx0 + 1)
        bh = max(1, int(np.ceil(max_y)) - by0 + 1)

        ss = _SUPERSAMPLE
        sh = bh * ss
        sw = bw * ss
        hi = np.zeros((sh, sw), dtype=np.float32)

        for sy in range(sh):
            sample_y = by0 + (sy + 0.5) / ss
            xs_cross: list[float] = []
            for x0, y0, x1, y1 in edges:
                if (y0 <= sample_y < y1) or (y1 <= sample_y < y0):
                    t = (sample_y - y0) / (y1 - y0)
                    xs_cross.append(x0 + t * (x1 - x0))
            if len(xs_cross) < 2:
                continue
            xs_cross.sort()
            for pair in range(0, len(xs_cross) - 1, 2):
                c0 = max(0, int(np.floor((xs_cross[pair] - bx0) * ss)))
                c1 = min(sw, int(np.ceil((xs_cross[pair + 1] - bx0) * ss)))
                if c1 > c0:
                    hi[sy, c0:c1] = 1.0

        alpha = hi.reshape(bh, ss, bw, ss).mean(axis=(1, 3)).astype(np.float32)
        glyph = RasterisedGlyph(alpha=alpha, x_offset=bx0, y_offset=by0, advance_px=advance_px)
        self._glyph_cache[key] = glyph
        return glyph


def _flatten_contour(
    contour: list[tuple[float, float, bool]], scale: float
) -> list[tuple[float, float]]:
    """Expand TrueType quadratic Bezier contour into a closed polyline in pixel units."""
    n = len(contour)
    if n < 2:
        return []
    expanded: list[tuple[float, float, bool]] = []
    for idx in range(n):
        x0, y0, on0 = contour[idx]
        x1, y1, on1 = contour[(idx + 1) % n]
        expanded.append((x0 * scale, y0 * scale, on0))
        if not on0 and not on1:
            expanded.append(((x0 + x1) * 0.5 * scale, (y0 + y1) * 0.5 * scale, True))
    first_on = next((i for i, p in enumerate(expanded) if p[2]), None)
    if first_on is None:
        return [(p[0], p[1]) for p in expanded]
    ordered = expanded[first_on:] + expanded[:first_on]
    poly: list[tuple[float, float]] = []
    m = len(ordered)
    idx = 0
    while idx < m:
        px, py, _ = ordered[idx]
        nxt = ordered[(idx + 1) % m]
        if nxt[2]:
            poly.append((px, py))
            idx += 1
        else:
            cx, cy, _ = nxt
            ex, ey, _ = ordered[(idx + 2) % m]
            for step in range(_CURVE_STEPS):
                t = step / float(_CURVE_STEPS)
                inv = 1.0 - t
                qx = inv * inv * px + 2.0 * inv * t * cx + t * t * ex
                qy = inv * inv * py + 2.0 * inv * t * cy + t * t * ey
                poly.append((qx, qy))
            idx += 2
    return poly


@cache
def load_system_unicode_fonts() -> tuple[TrueTypeFont, ...]:
    """Load available system TrueType fonts with CJK/Unicode coverage, cached per process."""
    candidates: list[str] = []
    override = os.environ.get("FLUCTARA_CARD_FONT_PATH", "").strip()
    if override:
        candidates.append(override)
    candidates.extend(_SYSTEM_FONT_CANDIDATES)
    loaded: list[TrueTypeFont] = []
    seen: set[str] = set()
    for raw in candidates:
        if raw in seen:
            continue
        seen.add(raw)
        path = Path(raw)
        if not path.is_file():
            continue
        try:
            loaded.append(TrueTypeFont(path.read_bytes()))
        except (OSError, ValueError, struct.error):
            continue
    return tuple(loaded)


def draw_unicode_text_line(
    canvas: NDArray[np.uint8],
    text: str,
    *,
    x0: int,
    baseline_y: int,
    max_x: int,
    pixel_height: int,
    colour: tuple[int, int, int],
) -> tuple[bool, int]:
    """Paint ``text`` in its native Unicode script onto ``canvas`` using system TrueType fonts.

    Parameters
    ----------
    canvas : NDArray[np.uint8]
        RGB image buffer with shape ``(height, width, 3)``.
    text : str
        Unicode string to render (for example Japanese, accented Latin, Cyrillic, or ASCII).
    x0 : int
        Left starting pixel coordinate.
    baseline_y : int
        Vertical pixel coordinate of the typographic baseline.
    max_x : int
        Right clipping boundary (exclusive).
    pixel_height : int
        Target em-square height in pixels.
    colour : tuple[int, int, int]
        Foreground RGB colour in ``[0, 255]``.

    Returns
    -------
    tuple[bool, int]
        ``(rendered_all_non_space, chars_drawn)`` where ``rendered_all_non_space`` is
        ``True`` when every non-space character fitted and had a native font glyph.
    """
    fonts = load_system_unicode_fonts()
    if not fonts:
        return False, 0
    h, w, _ = canvas.shape
    limit_x = min(max_x, w)
    fg = np.asarray(colour, dtype=np.float32)
    pen_x = x0
    drawn = 0
    all_ok = True
    for ch in text:
        if ch in ("\r", "\n", "\t"):
            ch = " "
        font = next((f for f in fonts if f.has_char(ch)), None)
        if font is None:
            all_ok = False
            continue
        glyph = font.rasterise(ch, pixel_height)
        if pen_x + glyph.advance_px > limit_x:
            break
        if glyph.alpha.size > 0:
            gh, gw = glyph.alpha.shape
            dst_x0 = pen_x + glyph.x_offset
            dst_y0 = baseline_y + glyph.y_offset
            src_x0 = max(0, -dst_x0)
            src_y0 = max(0, -dst_y0)
            clip_x0 = max(0, dst_x0)
            clip_y0 = max(0, dst_y0)
            clip_x1 = min(limit_x, dst_x0 + gw)
            clip_y1 = min(h, dst_y0 + gh)
            if clip_x1 > clip_x0 and clip_y1 > clip_y0:
                patch = glyph.alpha[
                    src_y0 : src_y0 + (clip_y1 - clip_y0),
                    src_x0 : src_x0 + (clip_x1 - clip_x0),
                ][..., None]
                bg = canvas[clip_y0:clip_y1, clip_x0:clip_x1, :].astype(np.float32)
                blended = bg * (1.0 - patch) + fg * patch
                canvas[clip_y0:clip_y1, clip_x0:clip_x1, :] = np.clip(
                    np.rint(blended), 0, 255
                ).astype(np.uint8)
        pen_x += glyph.advance_px
        drawn += 1
    return all_ok and drawn > 0, drawn
