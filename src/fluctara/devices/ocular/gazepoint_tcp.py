# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gazepoint Open Gaze API v2.0 Local TCP Protocol Adapter
"""Safe single-tag Open Gaze API v2.0 TCP parser and local loopback/LAN reader.

Parses Gazepoint Open Gaze API v2.0 ``<REC ... />`` telemetry records using
deterministic regular-expression attribute extraction (zero XML entity
expansion), converts SI 3D eye pupil diameters (``LPUPILD``/``RPUPILD`` in
metres, gated by ``LPUPILV``/``RPUPILV``) to millimetres, enforces
:func:`fluctara.config.local_hardware_transports_enabled`, and restricts TCP
connections to loopback or RFC 1918 private LAN hosts.

References
----------
- *Open Gaze API by Gazepoint, Version 2.0* (revised 18 November 2013,
  ``https://www.gazept.com/dl/Gazepoint_API_v2.0.pdf``, retrieved 2026-12-06,
  SHA-256 ``027d7421f17d7db1d983bd3566eb3c10ce48f3c62c9d00a298410ab1fdb50d42``):

  - §3.1 ``ENABLE_SEND_DATA``, §3.3 ``ENABLE_SEND_TIME``, §3.5
    ``ENABLE_SEND_POG_FIX``, §3.9 ``ENABLE_SEND_PUPIL_LEFT``, §3.10
    ``ENABLE_SEND_PUPIL_RIGHT``, §3.11 ``ENABLE_SEND_EYE_LEFT``, and §3.12
    ``ENABLE_SEND_EYE_RIGHT``.
  - §5.3 Fixation POG (``FPOGX``, ``FPOGY`` as fractions of screen size, valid
    flag ``FPOGV``).
  - §5.8–§5.9 Left/Right Eye Pupil image data (``LPCX``/``LPCY``, ``LPD`` in
    pixels, ``LPS``, valid flag ``LPV``; right equivalents ``RPCX``..``RPV``).
  - §5.10–§5.11 Left/Right Eye 3D Data (``LEYEX``/``LEYEY``/``LEYEZ`` and
    ``LPUPILD`` in SI metres, valid flag ``LPUPILV``; right equivalents
    ``REYEX``..``RPUPILV``).

- ``psychopy-eyetracker-gazepoint`` 0.0.5
  (``gazepoint/gp3/eyetracker.py:467-471, 901``), confirming
  ``ENABLE_SEND_PUPIL_LEFT`` and ``ENABLE_SEND_EYE_LEFT`` are enabled to
  receive ``LPUPILD`` in SI metres.
"""

from __future__ import annotations

import ipaddress
import math
import re
import socket

from fluctara.config import local_hardware_transports_enabled
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.ocular.pupil_lsl import PupilGazeSample

DEFAULT_GAZEPOINT_PORT = 4242
"""Default local TCP port for Gazepoint Control Open Gaze API v2.0."""

MAX_GAZEPOINT_LINE_BYTES = 4096
"""Maximum permitted length in characters of a single Open Gaze record line."""

MAX_GAZEPOINT_READ_BYTES = 262_144
"""Maximum total byte budget read during one bounded Gazepoint TCP capture."""

_REC_TAG_RE = re.compile(r"^<REC\s+([^<>]*?)\s*/>$")
_ATTR_RE = re.compile(r'([A-Z0-9_]+)="([^"]*)"')

GAZEPOINT_ENABLE_COMMANDS = (
    b'<SET ID="ENABLE_SEND_TIME" STATE="1" />\r\n'
    b'<SET ID="ENABLE_SEND_POG_FIX" STATE="1" />\r\n'
    b'<SET ID="ENABLE_SEND_PUPIL_LEFT" STATE="1" />\r\n'
    b'<SET ID="ENABLE_SEND_PUPIL_RIGHT" STATE="1" />\r\n'
    b'<SET ID="ENABLE_SEND_EYE_LEFT" STATE="1" />\r\n'
    b'<SET ID="ENABLE_SEND_EYE_RIGHT" STATE="1" />\r\n'
    b'<SET ID="ENABLE_SEND_DATA" STATE="1" />\r\n'
)
"""Exact Open Gaze API v2.0 §3 configuration commands sent on local TCP connect."""


def _clamp_angle(deg: float) -> float:
    """Limit a gaze angle to the range from minus 90 to 90 degrees."""
    return max(-90.0, min(90.0, deg))


def _extract_rec_attrs(line: str) -> dict[str, str]:
    """Check the record length and extract attributes from a Gazepoint REC line."""
    if len(line) > MAX_GAZEPOINT_LINE_BYTES:
        raise ValueError("Gazepoint record line exceeds maximum permitted length.")
    match = _REC_TAG_RE.match(line.strip())
    if match is None:
        raise ValueError("Expected a single-tag Gazepoint <REC ... /> telemetry record.")
    return {m.group(1): m.group(2) for m in _ATTR_RE.finditer(match.group(1))}


def _parse_float_attr(attrs: dict[str, str], key: str) -> float:
    """Require a named Gazepoint attribute and parse it as a finite number."""
    if key not in attrs:
        raise ValueError(f"Gazepoint <REC> record missing required attribute {key!r}.")
    try:
        val = float(attrs[key])
    except ValueError as exc:
        raise ValueError(f"Gazepoint attribute {key!r} must be numeric.") from exc
    if not math.isfinite(val):
        raise ValueError(f"Gazepoint attribute {key!r} must be finite.")
    return val


def _pupil_mm(diameter_m: float, key: str) -> float:
    """Convert a pupil diameter from metres to millimetres; refuse one too large to convert."""
    diameter_mm = diameter_m * 1000.0
    if not math.isfinite(diameter_mm):
        raise ValueError(f"Gazepoint attribute {key!r} must be finite.")
    return diameter_mm


def parse_gazepoint_eye_3d_pupil_mm(line: str) -> tuple[float | None, float | None]:
    """Decode left and/or right 3D eye pupil diameters in millimetres from an Open Gaze v2.0 record.

    Directly decodes Open Gaze API v2.0 §5.10 (``LPUPILD`` in metres, gated by
    ``LPUPILV``) and/or §5.11 (``RPUPILD`` in metres, gated by ``RPUPILV``),
    including standalone per-eye records from the vendor specification.

    Parameters
    ----------
    line : str
        Single ASCII ``<REC ... />`` line containing left and/or right 3D eye fields.

    Returns
    -------
    tuple[float | None, float | None]
        ``(left_pupil_mm, right_pupil_mm)``, with ``None`` where that eye was
        absent, invalid (``*PUPILV < 0.5``), or non-positive.

    Raises
    ------
    ValueError
        When ``line`` is not a bounded ``<REC ... />`` tag, lacks both left and
        right 3D eye attribute pairs, or contains non-finite/non-numeric values.
    """
    attrs = _extract_rec_attrs(line)
    has_left = "LPUPILD" in attrs or "LPUPILV" in attrs
    has_right = "RPUPILD" in attrs or "RPUPILV" in attrs
    if not has_left and not has_right:
        raise ValueError(
            "Gazepoint 3D eye record must include LPUPILD/LPUPILV and/or RPUPILD/RPUPILV."
        )

    left_mm: float | None = None
    if has_left:
        lpupild_m = _parse_float_attr(attrs, "LPUPILD")
        lpupilv = _parse_float_attr(attrs, "LPUPILV")
        if lpupilv >= 0.5 and lpupild_m > 0.0:
            left_mm = _pupil_mm(lpupild_m, "LPUPILD")

    right_mm: float | None = None
    if has_right:
        rpupild_m = _parse_float_attr(attrs, "RPUPILD")
        rpupilv = _parse_float_attr(attrs, "RPUPILV")
        if rpupilv >= 0.5 and rpupild_m > 0.0:
            right_mm = _pupil_mm(rpupild_m, "RPUPILD")

    return left_mm, right_mm


def parse_gazepoint_rec_line(
    line: str,
    *,
    approx_fov_horizontal_deg: float = 50.0,
    approx_fov_vertical_deg: float = 30.0,
    screen_width_m: float | None = None,
    screen_height_m: float | None = None,
    viewing_distance_m: float | None = None,
) -> PupilGazeSample:
    """Parse one Gazepoint Open Gaze API v2.0 ``<REC ... />`` line into a :class:`PupilGazeSample`.

    Requires the attributes emitted by :data:`GAZEPOINT_ENABLE_COMMANDS`:
    ``TIME`` (§5.1), ``FPOGX``/``FPOGY``/``FPOGV`` (§5.3),
    ``LPUPILD``/``LPUPILV`` (§5.10), and ``RPUPILD``/``RPUPILV`` (§5.11).
    Optional ``LPV``/``RPV`` flags (§5.8–§5.9) are validated and respected when
    present.

    When ``screen_width_m``, ``screen_height_m``, and ``viewing_distance_m`` are
    all supplied in metres, ``FPOGX``/``FPOGY`` screen fractions are converted
    to exact trigonometric visual angles via ``atan2``. When physical display
    geometry is omitted, an explicit approximate linear screen-fraction FOV
    projection ``(FPOG − 0.5) * approx_fov_deg`` is computed instead.

    Parameters
    ----------
    line : str
        Single ASCII record line from the Gazepoint Open Gaze API v2.0 TCP stream.
    approx_fov_horizontal_deg : float
        Approximate horizontal field-of-view span in degrees (``(0, 180]``) used
        only when physical screen geometry is omitted.
    approx_fov_vertical_deg : float
        Approximate vertical field-of-view span in degrees (``(0, 180]``) used
        only when physical screen geometry is omitted.
    screen_width_m : float | None
        Optional physical display width in metres for exact ``atan2`` visual angle.
    screen_height_m : float | None
        Optional physical display height in metres for exact ``atan2`` visual angle.
    viewing_distance_m : float | None
        Optional viewer-to-screen distance in metres for exact ``atan2`` visual angle.

    Returns
    -------
    PupilGazeSample
        Validated gaze angle (degrees) and SI pupil diameter (millimetres).

    Raises
    ------
    ValueError
        When ``line`` exceeds :data:`MAX_GAZEPOINT_LINE_BYTES`, is not a valid
        ``<REC ... />`` tag, lacks required API v2.0 fields, supplies partial or
        invalid screen geometry, or contains non-finite values.
    """
    if not (
        math.isfinite(approx_fov_horizontal_deg)
        and 0.0 < approx_fov_horizontal_deg <= 180.0
        and math.isfinite(approx_fov_vertical_deg)
        and 0.0 < approx_fov_vertical_deg <= 180.0
    ):
        raise ValueError("Field-of-view angles must be finite and within (0.0, 180.0] degrees.")

    geom: tuple[float, float, float] | None = None
    if screen_width_m is not None or screen_height_m is not None or viewing_distance_m is not None:
        if screen_width_m is None or screen_height_m is None or viewing_distance_m is None:
            raise ValueError(
                "screen_width_m, screen_height_m, and viewing_distance_m must be provided together."
            )
        if not (
            math.isfinite(screen_width_m)
            and screen_width_m > 0.0
            and math.isfinite(screen_height_m)
            and screen_height_m > 0.0
            and math.isfinite(viewing_distance_m)
            and viewing_distance_m > 0.0
        ):
            raise ValueError(
                "Physical screen dimensions and viewing_distance_m must be positive and finite."
            )
        geom = (screen_width_m, screen_height_m, viewing_distance_m)

    attrs = _extract_rec_attrs(line)
    timestamp_s = _parse_float_attr(attrs, "TIME")
    if timestamp_s < 0.0:
        raise ValueError("Gazepoint TIME attribute must be non-negative.")

    fpogx = _parse_float_attr(attrs, "FPOGX")
    fpogy = _parse_float_attr(attrs, "FPOGY")
    fpogv = _parse_float_attr(attrs, "FPOGV")
    lpupild_m = _parse_float_attr(attrs, "LPUPILD")
    lpupilv = _parse_float_attr(attrs, "LPUPILV")
    rpupild_m = _parse_float_attr(attrs, "RPUPILD")
    rpupilv = _parse_float_attr(attrs, "RPUPILV")
    lpv = _parse_float_attr(attrs, "LPV") if "LPV" in attrs else None
    rpv = _parse_float_attr(attrs, "RPV") if "RPV" in attrs else None

    valid_pupils_mm: list[float] = []
    if lpupilv >= 0.5 and (lpv is None or lpv >= 0.5) and lpupild_m > 0.0:
        valid_pupils_mm.append(_pupil_mm(lpupild_m, "LPUPILD"))
    if rpupilv >= 0.5 and (rpv is None or rpv >= 0.5) and rpupild_m > 0.0:
        valid_pupils_mm.append(_pupil_mm(rpupild_m, "RPUPILD"))

    # Each share is divided first, so the sum of two finite diameters cannot overflow.
    pupil_mm = sum((mm / len(valid_pupils_mm) for mm in valid_pupils_mm), 0.0)
    confidence = 1.0 if (fpogv >= 0.5 and valid_pupils_mm) else 0.0

    if geom is not None:
        sw, sh, vd = geom
        az_deg = _clamp_angle(math.degrees(math.atan2((fpogx - 0.5) * sw, vd)))
        el_deg = _clamp_angle(math.degrees(math.atan2((fpogy - 0.5) * sh, vd)))
    else:
        az_deg = _clamp_angle((fpogx - 0.5) * approx_fov_horizontal_deg)
        el_deg = _clamp_angle((fpogy - 0.5) * approx_fov_vertical_deg)

    return PupilGazeSample(
        timestamp_s=timestamp_s,
        gaze_azimuth_deg=az_deg,
        gaze_elevation_deg=el_deg,
        pupil_diameter_mm=pupil_mm,
        confidence=confidence,
    )


def validate_local_gazepoint_host(host: str) -> str:
    """Validate that a Gazepoint TCP host targets loopback or RFC 1918 private LAN only.

    Parameters
    ----------
    host : str
        Hostname or IP literal.

    Returns
    -------
    str
        Normalised lowercase host string.

    Raises
    ------
    ValueError
        When ``host`` is empty or resolves outside ``localhost`` / loopback / private LAN.
    """
    cleaned = host.strip().lower()
    if not cleaned:
        raise ValueError("Gazepoint TCP host must be non-empty.")
    if cleaned == "localhost":
        return cleaned
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError as exc:
        raise ValueError(
            "Gazepoint TCP host must be 'localhost' or a loopback/private LAN IP address."
        ) from exc
    is_allowed_private = (
        addr.is_private
        and not addr.is_link_local
        and not addr.is_unspecified
        and not addr.is_multicast
    )
    if not (addr.is_loopback or is_allowed_private):
        raise ValueError("Gazepoint TCP host must not target a public or link-local address.")
    return cleaned


def read_local_gazepoint_tcp_samples(
    host: str,
    port: int = DEFAULT_GAZEPOINT_PORT,
    *,
    sample_count: int = 8,
    timeout_s: float = 2.0,
    screen_width_m: float | None = None,
    screen_height_m: float | None = None,
    viewing_distance_m: float | None = None,
) -> tuple[PupilGazeSample, ...]:
    """Read a bounded batch of Open Gaze API v2.0 ``<REC ... />`` samples over local TCP.

    Parameters
    ----------
    host : str
        Loopback or RFC 1918 private LAN IP (or ``"localhost"``).
    port : int
        TCP port in ``[1, 65535]`` (default ``4242``).
    sample_count : int
        Number of ``<REC ... />`` samples to collect (must be ``>= 1``).
    timeout_s : float
        Positive socket connect/read timeout in seconds.
    screen_width_m : float | None
        Optional physical display width in metres for exact ``atan2`` visual angle.
    screen_height_m : float | None
        Optional physical display height in metres for exact ``atan2`` visual angle.
    viewing_distance_m : float | None
        Optional viewer-to-screen distance in metres for exact ``atan2`` visual angle.

    Returns
    -------
    tuple[PupilGazeSample, ...]
        Collected numerical gaze and pupil samples.

    Raises
    ------
    LocalHardwareRuntimeRequiredError
        When invoked under the hosted production profile.
    ValueError
        When parameters are invalid, transport fails, the 256 KiB read cap is
        exceeded, or the stream terminates before ``sample_count`` records arrive.
    """
    if not local_hardware_transports_enabled():
        raise LocalHardwareRuntimeRequiredError()
    safe_host = validate_local_gazepoint_host(host)
    if not (1 <= port <= 65535):
        raise ValueError("Gazepoint TCP port must be within [1, 65535].")
    if sample_count < 1:
        raise ValueError("sample_count must be at least 1.")
    if not math.isfinite(timeout_s) or timeout_s <= 0.0:
        raise ValueError("timeout_s must be positive and finite.")

    collected: list[PupilGazeSample] = []
    buffer = ""
    total_bytes = 0
    try:
        with socket.create_connection((safe_host, port), timeout=timeout_s) as sock:
            sock.settimeout(timeout_s)
            sock.sendall(GAZEPOINT_ENABLE_COMMANDS)
            while len(collected) < sample_count:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_GAZEPOINT_READ_BYTES:
                    raise ValueError("Gazepoint TCP stream exceeded maximum 256 KiB read ceiling.")
                buffer += chunk.decode("ascii", errors="strict")
                while "\n" in buffer and len(collected) < sample_count:
                    raw_line, buffer = buffer.split("\n", 1)
                    stripped = raw_line.strip()
                    if not stripped or stripped.startswith("<ACK"):
                        continue
                    collected.append(
                        parse_gazepoint_rec_line(
                            stripped,
                            screen_width_m=screen_width_m,
                            screen_height_m=screen_height_m,
                            viewing_distance_m=viewing_distance_m,
                        )
                    )
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Failed to read local Gazepoint TCP endpoint: {exc}") from exc

    if len(collected) < sample_count:
        raise ValueError("Local Gazepoint TCP stream closed before delivering requested samples.")
    return tuple(collected)
