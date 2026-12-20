# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pure-Python ISO/IEC 18004 Byte-mode QR encoder and visual Reed-Solomon decoder
"""Deterministic ISO/IEC 18004 QR code (ECC Level M, Versions 1–15) with GF(256) RS recovery.

Implemented without external dependencies so signed Resonance Cards embed scannable,
standards-compliant QR codes that survive lossy social-media JPEG re-encoding and can be
visually decoded and verified in tests without introducing unpinned imaging packages.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

# GF(256) arithmetic with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d).
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _gf_inv(a: int) -> int:
    return _GF_EXP[255 - _GF_LOG[a]]


def _poly_mul(p: list[int], q: list[int]) -> list[int]:
    out = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            out[i + j] ^= _gf_mul(a, b)
    return out


def _rs_generator(ec_count: int) -> list[int]:
    gen = [1]
    for i in range(ec_count):
        gen = _poly_mul(gen, [1, _GF_EXP[i]])
    return gen


def _rs_encode(data: bytes, ec_count: int) -> bytes:
    gen = _rs_generator(ec_count)
    rem = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return bytes(rem[len(data) :])


def _rs_decode(codeword: bytes, ec_count: int) -> bytes:
    """Correct up to ``ec_count // 2`` byte errors in ``codeword`` using Berlekamp-Massey."""
    n = len(codeword)
    msg = list(codeword)
    synd = [0] * ec_count
    has_err = False
    for i in range(ec_count):
        val = 0
        alpha = _GF_EXP[i]
        for byte in msg:
            val = _gf_mul(val, alpha) ^ byte
        synd[i] = val
        if val != 0:
            has_err = True
    if not has_err:
        return bytes(msg[: n - ec_count])

    # Berlekamp-Massey for error locator polynomial sigma(x).
    sigma = [1]
    prev = [1]
    shift = 1
    b_val = 1
    for step in range(ec_count):
        discrepancy = synd[step]
        for j in range(1, len(sigma)):
            discrepancy ^= _gf_mul(sigma[j], synd[step - j])
        if discrepancy == 0:
            shift += 1
        else:
            factor = _gf_mul(discrepancy, _gf_inv(b_val))
            shifted = [0] * shift + [_gf_mul(c, factor) for c in prev]
            new_sigma = sigma + [0] * max(0, len(shifted) - len(sigma))
            for idx, val in enumerate(shifted):
                new_sigma[idx] ^= val
            if 2 * (len(sigma) - 1) <= step:
                prev = sigma
                b_val = discrepancy
                shift = 1
            else:
                shift += 1
            sigma = new_sigma

    err_count = len(sigma) - 1
    if err_count > ec_count // 2:
        raise ValueError("Reed-Solomon errors exceed correction capacity")

    # Chien search for error positions.
    err_pos: list[int] = []
    for pos in range(n):
        inv_x = _GF_EXP[(255 - (n - 1 - pos)) % 255]
        acc = 0
        power = 1
        for coef in sigma:
            acc ^= _gf_mul(coef, power)
            power = _gf_mul(power, inv_x)
        if acc == 0:
            err_pos.append(pos)
    if len(err_pos) != err_count:
        raise ValueError("Reed-Solomon locator roots could not be resolved")

    # Forney algorithm for error magnitudes.
    omega = _poly_mul(synd, sigma)[:ec_count]
    for pos in err_pos:
        x_val = _GF_EXP[(n - 1 - pos) % 255]
        inv_x = _GF_EXP[(255 - (n - 1 - pos)) % 255]
        num = 0
        power = 1
        for coef in omega:
            num ^= _gf_mul(coef, power)
            power = _gf_mul(power, inv_x)
        den = 0
        power = 1
        for idx in range(1, len(sigma), 2):
            den ^= _gf_mul(sigma[idx], power)
            power = _gf_mul(power, _gf_mul(inv_x, inv_x))
        msg[pos] ^= _gf_mul(_gf_mul(x_val, num), _gf_inv(den))

    # Re-check syndromes to guarantee exact recovery.
    for i in range(ec_count):
        val = 0
        alpha = _GF_EXP[i]
        for byte in msg:
            val = _gf_mul(val, alpha) ^ byte
        if val != 0:
            raise ValueError("Reed-Solomon verification failed after correction")
    return bytes(msg[: n - ec_count])


@dataclass(frozen=True, slots=True)
class _QrVersionSpec:
    version: int
    ec_per_block: int
    g1_blocks: int
    g1_data: int
    g2_blocks: int
    g2_data: int
    align: tuple[int, ...]

    @property
    def size(self) -> int:
        return 17 + 4 * self.version

    @property
    def total_data_codewords(self) -> int:
        return self.g1_blocks * self.g1_data + self.g2_blocks * self.g2_data


# ISO/IEC 18004 Table 9 — ECC Level M (15% recovery), Versions 1..20.
_VERSION_SPECS: tuple[_QrVersionSpec, ...] = (
    _QrVersionSpec(1, 10, 1, 16, 0, 0, ()),
    _QrVersionSpec(2, 16, 1, 28, 0, 0, (6, 18)),
    _QrVersionSpec(3, 26, 1, 44, 0, 0, (6, 22)),
    _QrVersionSpec(4, 18, 2, 32, 0, 0, (6, 26)),
    _QrVersionSpec(5, 24, 2, 43, 0, 0, (6, 30)),
    _QrVersionSpec(6, 16, 4, 27, 0, 0, (6, 34)),
    _QrVersionSpec(7, 18, 4, 31, 0, 0, (6, 22, 38)),
    _QrVersionSpec(8, 22, 2, 38, 2, 39, (6, 24, 42)),
    _QrVersionSpec(9, 22, 3, 36, 2, 37, (6, 26, 46)),
    _QrVersionSpec(10, 26, 4, 43, 1, 44, (6, 28, 50)),
    _QrVersionSpec(11, 30, 1, 50, 4, 51, (6, 30, 54)),
    _QrVersionSpec(12, 22, 6, 36, 2, 37, (6, 32, 58)),
    _QrVersionSpec(13, 22, 8, 37, 1, 38, (6, 34, 62)),
    _QrVersionSpec(14, 24, 4, 40, 5, 41, (6, 26, 46, 66)),
    _QrVersionSpec(15, 24, 5, 41, 5, 42, (6, 26, 48, 70)),
    _QrVersionSpec(16, 28, 7, 45, 3, 46, (6, 26, 50, 74)),
    _QrVersionSpec(17, 28, 10, 46, 1, 47, (6, 30, 54, 78)),
    _QrVersionSpec(18, 26, 9, 43, 4, 44, (6, 30, 56, 82)),
    _QrVersionSpec(19, 26, 3, 44, 11, 45, (6, 30, 58, 86)),
    _QrVersionSpec(20, 26, 3, 41, 13, 42, (6, 34, 62, 90)),
)

_SPEC_BY_SIZE = {spec.size: spec for spec in _VERSION_SPECS}


def _format_bits_m(mask: int) -> int:
    """Compute ISO/IEC 18004 15-bit BCH format word for ECC Level M (0b00) and ``mask``."""
    data = mask & 0x7  # ECC M = 00 << 3 | mask
    rem = data << 10
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0x537 << shift
    return ((data << 10) | rem) ^ 0x5412


_FORMAT_TABLE_M: tuple[int, ...] = tuple(_format_bits_m(m) for m in range(8))


def _version_bits(version: int) -> int:
    """Compute ISO/IEC 18004 18-bit BCH version information word for ``version >= 7``."""
    rem = version << 12
    for shift in range(5, -1, -1):
        if rem & (1 << (shift + 12)):
            rem ^= 0x1F25 << shift
    return (version << 12) | rem


def _mask_bit(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _build_function_mask(spec: _QrVersionSpec) -> tuple[NDArray[np.uint8], NDArray[np.bool_]]:
    size = spec.size
    mat = np.zeros((size, size), dtype=np.uint8)
    reserved = np.zeros((size, size), dtype=np.bool_)

    def _finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = r0 + dr, c0 + dc
                if 0 <= rr < size and 0 <= cc < size:
                    reserved[rr, cc] = True
                    dark = (
                        0 <= dr <= 6
                        and 0 <= dc <= 6
                        and (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4))
                    )
                    mat[rr, cc] = 1 if dark else 0

    _finder(0, 0)
    _finder(0, size - 7)
    _finder(size - 7, 0)

    # Alignment patterns
    for ar in spec.align:
        for ac in spec.align:
            if reserved[ar, ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    reserved[ar + dr, ac + dc] = True
                    mat[ar + dr, ac + dc] = 1 if (max(abs(dr), abs(dc)) in (0, 2)) else 0

    # Timing patterns
    for i in range(8, size - 8):
        bit = 1 if i % 2 == 0 else 0
        reserved[6, i] = True
        mat[6, i] = bit
        reserved[i, 6] = True
        mat[i, 6] = bit

    # Dark module & format areas
    reserved[size - 8, 8] = True
    mat[size - 8, 8] = 1
    for i in range(9):
        if i != 6:
            reserved[8, i] = True
            reserved[i, 8] = True
    for i in range(8):
        reserved[8, size - 1 - i] = True
        reserved[size - 1 - i, 8] = True

    # Version information blocks for Version >= 7
    if spec.version >= 7:
        vbits = _version_bits(spec.version)
        for i in range(18):
            bit = (vbits >> i) & 1
            a, b = size - 11 + (i % 3), i // 3
            reserved[a, b] = True
            mat[a, b] = bit
            reserved[b, a] = True
            mat[b, a] = bit

    return mat, reserved


def _data_bit_coords(size: int, reserved: NDArray[np.bool_]) -> list[tuple[int, int]]:
    coords: list[tuple[int, int]] = []
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not reserved[r, c]:
                    coords.append((r, c))
        upward = not upward
        col -= 2
    return coords


def _write_format_bits(mat: NDArray[np.uint8], fmt: int) -> None:
    size = mat.shape[0]
    bits = [(fmt >> i) & 1 for i in range(15)]
    coords_a = [
        (8, 0),
        (8, 1),
        (8, 2),
        (8, 3),
        (8, 4),
        (8, 5),
        (8, 7),
        (8, 8),
        (7, 8),
        (5, 8),
        (4, 8),
        (3, 8),
        (2, 8),
        (1, 8),
        (0, 8),
    ]
    coords_b = [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + i) for i in range(8)]
    for idx in range(15):
        bit = bits[14 - idx]
        mat[coords_a[idx]] = bit
        mat[coords_b[idx]] = bit


def _read_format_mask_m(mat: NDArray[np.uint8]) -> int:
    size = mat.shape[0]
    coords_a = [
        (8, 0),
        (8, 1),
        (8, 2),
        (8, 3),
        (8, 4),
        (8, 5),
        (8, 7),
        (8, 8),
        (7, 8),
        (5, 8),
        (4, 8),
        (3, 8),
        (2, 8),
        (1, 8),
        (0, 8),
    ]
    coords_b = [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + i) for i in range(8)]
    best_mask = -1
    best_dist = 99
    for coords in (coords_a, coords_b):
        observed = 0
        for r, c in coords:
            observed = (observed << 1) | int(mat[r, c])
        for m, expected in enumerate(_FORMAT_TABLE_M):
            dist = (observed ^ expected).bit_count()
            if dist < best_dist:
                best_dist = dist
                best_mask = m
    if best_dist > 3:
        raise ValueError("QR format information could not be matched to ECC Level M")
    return best_mask


def _select_spec(payload_len: int) -> _QrVersionSpec:
    for spec in _VERSION_SPECS:
        count_bits = 8 if spec.version <= 9 else 16
        capacity_bits = spec.total_data_codewords * 8
        needed_bits = 4 + count_bits + payload_len * 8
        if needed_bits <= capacity_bits:
            return spec
    raise ValueError(f"QR payload of {payload_len} bytes exceeds Version 20 ECC-M capacity")


def encode_qr_matrix(text: str) -> NDArray[np.uint8]:
    """Encode ``text`` as an ISO/IEC 18004 Byte-mode ECC-M QR matrix of ``0``/``1`` modules.

    Parameters
    ----------
    text : str
        UTF-8 string to encode.

    Returns
    -------
    NDArray[np.uint8]
        Square ``(N, N)`` matrix where ``1`` is dark and ``0`` is light.
    """
    raw = text.encode("utf-8")
    spec = _select_spec(len(raw))
    count_bits = 8 if spec.version <= 9 else 16

    bits: list[int] = []

    def _append_bits(value: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((value >> shift) & 1)

    _append_bits(0b0100, 4)  # Byte mode
    _append_bits(len(raw), count_bits)
    for byte in raw:
        _append_bits(byte, 8)

    cap_bits = spec.total_data_codewords * 8
    term_len = min(4, cap_bits - len(bits))
    _append_bits(0, term_len)
    data_bytes = bytearray()
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        data_bytes.append(val)
    pad = (0xEC, 0x11)
    pad_idx = 0
    while len(data_bytes) < spec.total_data_codewords:
        data_bytes.append(pad[pad_idx & 1])
        pad_idx += 1

    # Split into RS blocks and interleave data + ECC codewords.
    blocks_data: list[bytes] = []
    blocks_ec: list[bytes] = []
    offset = 0
    for count, length in ((spec.g1_blocks, spec.g1_data), (spec.g2_blocks, spec.g2_data)):
        for _ in range(count):
            chunk = bytes(data_bytes[offset : offset + length])
            offset += length
            blocks_data.append(chunk)
            blocks_ec.append(_rs_encode(chunk, spec.ec_per_block))

    interleaved = bytearray()
    max_data = max(len(b) for b in blocks_data)
    for i in range(max_data):
        for blk in blocks_data:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(spec.ec_per_block):
        for ec in blocks_ec:
            interleaved.append(ec[i])

    stream_bits: list[int] = []
    for byte in interleaved:
        for shift in range(7, -1, -1):
            stream_bits.append((byte >> shift) & 1)

    base_mat, reserved = _build_function_mask(spec)
    coords = _data_bit_coords(spec.size, reserved)

    # Pick the mask minimising dark/light imbalance + adjacent-run penalty.
    best_mat: NDArray[np.uint8] | None = None
    best_score = 10**9
    for mask in range(8):
        cand = base_mat.copy()
        for idx, (r, c) in enumerate(coords):
            bit = stream_bits[idx] if idx < len(stream_bits) else 0
            cand[r, c] = bit ^ (1 if _mask_bit(mask, r, c) else 0)
        _write_format_bits(cand, _FORMAT_TABLE_M[mask])
        dark_ratio = abs(int(np.sum(cand)) * 2 - cand.size)
        row_diff = int(np.sum(cand[:, 1:] == cand[:, :-1]))
        col_diff = int(np.sum(cand[1:, :] == cand[:-1, :]))
        score = row_diff + col_diff + dark_ratio * 2
        if score < best_score:
            best_score = score
            best_mat = cand
    assert best_mat is not None
    return best_mat


def decode_qr_matrix(mat: NDArray[np.uint8]) -> str:
    """Decode an ECC-M Byte-mode QR matrix back to UTF-8 text with Reed-Solomon correction.

    Parameters
    ----------
    mat : NDArray[np.uint8]
        Square ``(N, N)`` binary module matrix (``1`` = dark, ``0`` = light).

    Returns
    -------
    str
        Decoded UTF-8 payload string.

    Raises
    ------
    ValueError
        If dimensions, format bits, Reed-Solomon syndromes, or byte framing are invalid.
    """
    if mat.ndim != 2 or mat.shape[0] != mat.shape[1] or mat.shape[0] not in _SPEC_BY_SIZE:
        raise ValueError("matrix dimensions do not match QR Versions 1..20")
    spec = _SPEC_BY_SIZE[mat.shape[0]]
    mask = _read_format_mask_m(mat)
    _, reserved = _build_function_mask(spec)
    coords = _data_bit_coords(spec.size, reserved)

    total_cw = spec.total_data_codewords + (spec.g1_blocks + spec.g2_blocks) * spec.ec_per_block
    raw_bytes = bytearray()
    for cw_idx in range(total_cw):
        byte_val = 0
        for bit_offset in range(8):
            r, c = coords[cw_idx * 8 + bit_offset]
            bit = int(mat[r, c]) ^ (1 if _mask_bit(mask, r, c) else 0)
            byte_val = (byte_val << 1) | bit
        raw_bytes.append(byte_val)

    # De-interleave blocks and run GF(256) Reed-Solomon error correction.
    block_lengths = [spec.g1_data] * spec.g1_blocks + [spec.g2_data] * spec.g2_blocks
    blocks_data = [bytearray() for _ in block_lengths]
    blocks_ec = [bytearray() for _ in block_lengths]
    cursor = 0
    max_data = max(block_lengths)
    for i in range(max_data):
        for b_idx, b_len in enumerate(block_lengths):
            if i < b_len:
                blocks_data[b_idx].append(raw_bytes[cursor])
                cursor += 1
    for _ in range(spec.ec_per_block):
        for b_idx in range(len(block_lengths)):
            blocks_ec[b_idx].append(raw_bytes[cursor])
            cursor += 1

    corrected = bytearray()
    for data_blk, ec_blk in zip(blocks_data, blocks_ec, strict=True):
        corrected.extend(_rs_decode(bytes(data_blk) + bytes(ec_blk), spec.ec_per_block))

    # Parse Byte-mode bit stream.
    bits = [(b >> shift) & 1 for b in corrected for shift in range(7, -1, -1)]
    mode = (bits[0] << 3) | (bits[1] << 2) | (bits[2] << 1) | bits[3]
    if mode != 0b0100:
        raise ValueError(f"unsupported QR mode indicator: {mode:#x}")
    count_bits = 8 if spec.version <= 9 else 16
    length = 0
    for b in bits[4 : 4 + count_bits]:
        length = (length << 1) | b
    start_bit = 4 + count_bits
    if start_bit + length * 8 > len(bits):
        raise ValueError("QR byte count exceeds decoded payload buffer")
    out = bytearray()
    for i in range(length):
        val = 0
        for b in bits[start_bit + i * 8 : start_bit + (i + 1) * 8]:
            val = (val << 1) | b
        out.append(val)
    return out.decode("utf-8")


def render_qr_rgb(
    text: str,
    *,
    module_px: int = 3,
    quiet_modules: int = 4,
) -> NDArray[np.uint8]:
    """Render ``text`` as a crisp high-contrast black-on-white RGB QR tile."""
    if module_px < 1 or quiet_modules < 2:
        raise ValueError("module_px must be >= 1 and quiet_modules >= 2")
    mat = encode_qr_matrix(text)
    padded = np.pad(mat, quiet_modules, mode="constant", constant_values=0)
    gray = np.where(padded == 1, np.uint8(0), np.uint8(255))
    tiled = np.repeat(np.repeat(gray, module_px, axis=0), module_px, axis=1)
    return np.stack((tiled, tiled, tiled), axis=-1)


def decode_qr_from_rgb_tile(rgb: NDArray[np.uint8]) -> str:
    """Locate the dark QR bounding box inside a bright-bordered RGB tile and decode it.

    Designed to survive lossy JPEG re-encoding: locates the outermost dark module bounds,
    infers the exact QR version grid size, averages interior pixels per module to suppress
    8x8 DCT ringing, and applies GF(256) Reed-Solomon error correction.
    """
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("rgb must have shape (H, W, 3)")
    luma = (
        0.2126 * rgb[..., 0].astype(np.float64)
        + 0.7152 * rgb[..., 1].astype(np.float64)
        + 0.0722 * rgb[..., 2].astype(np.float64)
    )
    threshold = 0.5 * (float(np.min(luma)) + float(np.max(luma)))
    dark = luma < threshold
    rows = np.flatnonzero(np.any(dark, axis=1))
    cols = np.flatnonzero(np.any(dark, axis=0))
    if rows.size == 0 or cols.size == 0:
        raise ValueError("no dark QR modules found in image tile")
    r0, r1 = int(rows[0]), int(rows[-1]) + 1
    c0, c1 = int(cols[0]), int(cols[-1]) + 1
    span_r = r1 - r0
    span_c = c1 - c0

    # Match the top-left 7-module finder pattern across candidate QR sizes.
    last_err: Exception | None = None
    for spec in _VERSION_SPECS:
        n = spec.size
        step_r = span_r / n
        step_c = span_c / n
        if step_r < 1.5 or step_c < 1.5:
            continue
        sampled = np.zeros((n, n), dtype=np.uint8)
        for rr in range(n):
            yr0 = r0 + int(round((rr + 0.25) * step_r))
            yr1 = max(yr0 + 1, r0 + int(round((rr + 0.75) * step_r)))
            for cc in range(n):
                xc0 = c0 + int(round((cc + 0.25) * step_c))
                xc1 = max(xc0 + 1, c0 + int(round((cc + 0.75) * step_c)))
                sampled[rr, cc] = 1 if float(np.mean(luma[yr0:yr1, xc0:xc1])) < threshold else 0
        # Quick finder-pattern check before running RS decode.
        if (
            int(sampled[0, 0]) == 1
            and int(sampled[3, 3]) == 1
            and int(sampled[1, 1]) == 0
            and int(sampled[0, n - 1]) == 1
            and int(sampled[n - 1, 0]) == 1
        ):
            try:
                return decode_qr_matrix(sampled)
            except ValueError as exc:
                last_err = exc
    raise ValueError(f"could not decode QR code from RGB tile: {last_err}")
