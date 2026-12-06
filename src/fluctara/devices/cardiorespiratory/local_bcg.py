# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local-LAN JSON Ballistocardiography (BCG) Stream Bridge
"""Generic local-LAN HTTP/JSON Ballistocardiography (BCG) bridge parser and poller.

Defines Fluctara's generic local-LAN JSON BCG telemetry contract
(``local_lan_json_bcg``), strictly enforcing
:func:`fluctara.config.local_hardware_transports_enabled` and restricting HTTP
fetches to loopback or RFC 1918 private LAN addresses so no public-internet SSRF
or hosted-production hardware pull can occur.

Notes
-----
Emfit QS under-mattress BCG hardware (``emfit_qs_bcg``) is explicitly marked
``NOT_INTEGRATED`` in :data:`BCG_DEVICE_PROFILES`: Emfit's vendor-documented
Status API and Live Data API are authenticated HTTPS cloud APIs (requiring
authorisation headers or OAuth, out of scope for local-only transports), whereas
community local-network scrapers poll an undocumented ``/dvmstatus.htm`` HTML
key-value page rather than a vendor-specified JSON schema. Callers running a
local bridge that serialises BCG readings into Fluctara's JSON schema may connect
via :func:`fetch_local_bcg_snapshot`.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from fluctara.config import local_hardware_transports_enabled
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError

MAX_LOCAL_BCG_RESPONSE_BYTES = 1_048_576
"""Hard 1 MiB response ceiling when polling a local-LAN JSON BCG bridge endpoint."""


@dataclass(frozen=True)
class BcgDeviceProfile:
    """Reference descriptor for one ballistocardiography (BCG) acquisition path."""

    profile_id: str
    display_name: str
    nominal_rate_hz: float
    transport: str
    qualification_status: str


BCG_DEVICE_PROFILES: tuple[BcgDeviceProfile, ...] = (
    BcgDeviceProfile(
        profile_id="local_lan_json_bcg",
        display_name="Local-LAN JSON Ballistocardiography Bridge",
        nominal_rate_hz=100.0,
        transport="local_lan_http_json",
        qualification_status="ADAPTER_IMPLEMENTED_UNQUALIFIED",
    ),
    BcgDeviceProfile(
        profile_id="emfit_qs_bcg",
        display_name="Emfit QS Under-Mattress BCG",
        nominal_rate_hz=100.0,
        transport="cloud_oauth",
        qualification_status="NOT_INTEGRATED",
    ),
)
"""BCG profiles (generic local JSON bridge implemented; Emfit cloud API not integrated)."""


@dataclass(frozen=True)
class LocalBcgFrame:
    """Validated ballistocardiography snapshot from a local-LAN JSON BCG bridge.

    Attributes
    ----------
    timestamp_s : float
        Frame timestamp in Unix or monotonic seconds.
    heart_rate_bpm : float
        Measured BCG heart rate in beats per minute (``0.0`` when unoccupied).
    respiratory_rate_bpm : float
        Measured BCG breathing rate in breaths per minute (``0.0`` when unoccupied).
    actigraphy_au : float
        Non-negative movement/actigraphy index in arbitrary units.
    signal_quality : float
        Normalised BCG signal quality in ``[0.0, 1.0]``.
    bed_occupied : bool
        Whether the sensor reports occupancy.
    bcg_samples : tuple[float, ...]
        Optional raw finite BCG waveform chunk.
    """

    timestamp_s: float
    heart_rate_bpm: float
    respiratory_rate_bpm: float
    actigraphy_au: float
    signal_quality: float
    bed_occupied: bool
    bcg_samples: tuple[float, ...] = ()


def _require_finite_number(payload: Mapping[str, Any], key: str) -> float:
    """Extract a finite numeric field (rejecting booleans and missing keys)."""
    if key not in payload:
        raise ValueError(f"Local BCG payload missing required field {key!r}.")
    val = payload[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Local BCG field {key!r} must be a number.")
    num = float(val)
    if not math.isfinite(num):
        raise ValueError(f"Local BCG field {key!r} must be finite.")
    return num


def parse_local_bcg_payload(payload: Mapping[str, Any]) -> LocalBcgFrame:
    """Parse and strictly validate one generic local-LAN JSON BCG frame.

    Parameters
    ----------
    payload : Mapping[str, Any]
        Decoded JSON mapping from a local-LAN JSON BCG bridge endpoint.

    Returns
    -------
    LocalBcgFrame
        Validated BCG telemetry frame.

    Raises
    ------
    ValueError
        When any required field is absent, non-numeric, non-finite, or out of range.
    """
    ts = _require_finite_number(payload, "timestamp_s")
    hr = _require_finite_number(payload, "heart_rate_bpm")
    rr = _require_finite_number(payload, "respiratory_rate_bpm")
    act = _require_finite_number(payload, "actigraphy_au")
    qual = _require_finite_number(payload, "signal_quality")

    if ts < 0.0:
        raise ValueError("Local BCG timestamp_s must be non-negative.")
    if hr < 0.0 or hr > 260.0:
        raise ValueError("Local BCG heart_rate_bpm must be within [0.0, 260.0].")
    if rr < 0.0 or rr > 90.0:
        raise ValueError("Local BCG respiratory_rate_bpm must be within [0.0, 90.0].")
    if act < 0.0:
        raise ValueError("Local BCG actigraphy_au must be non-negative.")
    if not (0.0 <= qual <= 1.0):
        raise ValueError("Local BCG signal_quality must be within [0.0, 1.0].")

    occupied_raw = payload.get("bed_occupied", True)
    if not isinstance(occupied_raw, bool):
        raise ValueError("Local BCG bed_occupied must be a boolean.")

    raw_samples = payload.get("bcg_samples", ())
    if not isinstance(raw_samples, (list, tuple)):
        raise ValueError("Local BCG bcg_samples must be a sequence of finite numbers.")
    samples: list[float] = []
    for item in raw_samples:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("Local BCG bcg_samples must contain only numbers.")
        val = float(item)
        if not math.isfinite(val):
            raise ValueError("Local BCG bcg_samples values must be finite.")
        samples.append(val)

    return LocalBcgFrame(
        timestamp_s=ts,
        heart_rate_bpm=hr,
        respiratory_rate_bpm=rr,
        actigraphy_au=act,
        signal_quality=qual,
        bed_occupied=occupied_raw,
        bcg_samples=tuple(samples),
    )


def _parse_local_bcg_url(url: str) -> tuple[str, str, int | None, str, str]:
    """Validate and decompose a loopback or private-LAN JSON BCG endpoint URL."""
    stripped = url.strip()
    parsed = urlparse(stripped)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Local BCG URL must use http:// or https:// with an explicit host.")
    port = parsed.port
    host = parsed.hostname.lower()
    if host != "localhost":
        try:
            addr = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError(
                "Local BCG URL host must be 'localhost' or a loopback/private LAN IP address."
            ) from exc
        is_allowed_private = (
            addr.is_private
            and not addr.is_link_local
            and not addr.is_unspecified
            and not addr.is_multicast
        )
        if not (addr.is_loopback or is_allowed_private):
            raise ValueError("Local BCG URL must not target a public or link-local address.")
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"
    return stripped, parsed.scheme, port, host, target


def validate_local_bcg_url(url: str) -> str:
    """Validate that a local BCG bridge URL targets loopback or private RFC 1918 LAN only.

    Parameters
    ----------
    url : str
        Candidate local HTTP/HTTPS endpoint URL.

    Returns
    -------
    str
        Validated URL string.

    Raises
    ------
    ValueError
        When scheme is not ``http``/``https``, port is invalid, or host is not a
        loopback or private LAN IP address.
    """
    stripped, _scheme, _port, _host, _target = _parse_local_bcg_url(url)
    return stripped


def fetch_local_bcg_snapshot(url: str, *, timeout_s: float = 2.0) -> LocalBcgFrame:
    """Fetch and validate one BCG JSON snapshot from a local-LAN JSON bridge endpoint.

    Uses :mod:`http.client` directly without automatic redirect following so a
    local endpoint cannot redirect the request to a public network host.

    Parameters
    ----------
    url : str
        Loopback or private LAN HTTP/HTTPS endpoint serving Fluctara JSON BCG frames.
    timeout_s : float
        Positive network read timeout in seconds.

    Returns
    -------
    LocalBcgFrame
        Validated BCG snapshot.

    Raises
    ------
    LocalHardwareRuntimeRequiredError
        When invoked under the hosted production profile.
    ValueError
        When ``url`` is non-local, ``timeout_s <= 0``, response status is not
        HTTP 200, response exceeds 1 MiB, transport fails, or payload is
        invalid UTF-8 JSON/schema.
    """
    if not local_hardware_transports_enabled():
        raise LocalHardwareRuntimeRequiredError()
    _stripped, scheme, port, host, target = _parse_local_bcg_url(url)
    if not math.isfinite(timeout_s) or timeout_s <= 0.0:
        raise ValueError("timeout_s must be positive and finite.")
    conn: http.client.HTTPConnection
    if scheme == "https":
        conn = http.client.HTTPSConnection(host, port=port, timeout=timeout_s)
    else:
        conn = http.client.HTTPConnection(host, port=port, timeout=timeout_s)
    try:
        conn.request("GET", target, headers={"Accept": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise ValueError(f"Local BCG endpoint returned HTTP {resp.status}.")
        raw = resp.read(MAX_LOCAL_BCG_RESPONSE_BYTES + 1)
    except (http.client.HTTPException, OSError) as exc:
        raise ValueError(f"Failed to read local BCG endpoint: {exc}") from exc
    finally:
        conn.close()
    if len(raw) > MAX_LOCAL_BCG_RESPONSE_BYTES:
        raise ValueError("Local BCG response exceeds maximum 1 MiB limit.")
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Local BCG endpoint did not return valid UTF-8 JSON.") from exc
    if not isinstance(decoded, dict):
        raise ValueError("Local BCG JSON payload must be an object.")
    return parse_local_bcg_payload(decoded)
