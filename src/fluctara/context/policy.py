# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile policy
"""Minimised allowlists, purposes, and freshness limits for session context."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, PURPOSES
from fluctara.refusals import RequestRefusal

CONTEXT_SCHEMA_VERSION = "fluctara.context-profile.v1"
_SESSION = "PUR-SESSION"
_DEVICE = "PUR-DEVICE"
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_ACCESSIBILITY_MODES = frozenset(
    {"standard", "reduced_motion", "captions", "screen_reader", "keyboard_only"}
)


@dataclass(frozen=True)
class ContextFieldPolicy:
    """Executable purpose, provenance, shape, and TTL for one context field."""

    id: str
    path: str
    purpose_id: str
    sources: frozenset[str]
    qualities: frozenset[str]
    max_freshness_minutes: int
    required_for_readiness: bool
    value_kind: str
    allowed_values: frozenset[str] = frozenset()


_POLICIES = (
    ContextFieldPolicy(
        "CTX-ENV-NOISE",
        "context.environment_noise_band",
        _SESSION,
        frozenset({"self_report", "calibration"}),
        frozenset({"declared", "measured_with_quality"}),
        60,
        False,
        "enum",
        frozenset({"unknown", "quiet", "moderate", "loud"}),
    ),
    ContextFieldPolicy(
        "CTX-ENV-LIGHT",
        "context.environment_light_band",
        _SESSION,
        frozenset({"self_report", "calibration"}),
        frozenset({"declared", "measured_with_quality"}),
        60,
        False,
        "enum",
        frozenset({"unknown", "dim", "comfortable", "bright"}),
    ),
    ContextFieldPolicy(
        "CTX-DEVICE-CAPABILITIES",
        "context.device_capabilities_digest",
        _DEVICE,
        frozenset({"device_import"}),
        frozenset({"measured_with_quality"}),
        60,
        False,
        "digest",
    ),
    ContextFieldPolicy(
        "CTX-SETUP-STATE",
        "context.setup_state",
        _DEVICE,
        frozenset({"device_import", "session_request"}),
        frozenset({"declared", "measured_with_quality"}),
        60,
        False,
        "enum",
        frozenset({"unavailable", "unverified", "limited", "qualified"}),
    ),
    ContextFieldPolicy(
        "CTX-TIME-ZONE-OFFSET",
        "context.time_zone_offset_minutes",
        _SESSION,
        frozenset({"session_request", "platform_import"}),
        frozenset({"declared", "not_applicable"}),
        60,
        False,
        "offset",
    ),
    ContextFieldPolicy(
        "CTX-LOCAL-TIME-BAND",
        "context.local_time_band",
        _SESSION,
        frozenset({"session_request"}),
        frozenset({"not_applicable"}),
        60,
        False,
        "enum",
        frozenset({"morning", "afternoon", "evening", "night"}),
    ),
    ContextFieldPolicy(
        "CTX-POSTURE",
        "context.posture",
        _SESSION,
        frozenset({"self_report", "device_import"}),
        frozenset({"declared", "measured_with_quality"}),
        60,
        False,
        "enum",
        frozenset({"unknown", "seated", "standing", "lying"}),
    ),
    ContextFieldPolicy(
        "CTX-ACTIVITY",
        "context.activity",
        _SESSION,
        frozenset({"self_report", "device_import"}),
        frozenset({"declared", "measured_with_quality"}),
        60,
        True,
        "enum",
        frozenset({"unknown", "resting", "walking", "active"}),
    ),
    ContextFieldPolicy(
        "CTX-SELF-REPORT",
        "context.self_report_readiness",
        _SESSION,
        frozenset({"self_report"}),
        frozenset({"declared"}),
        60,
        True,
        "enum",
        frozenset({"ready", "unsure", "not_ready", "prefer_rest"}),
    ),
    ContextFieldPolicy(
        "CTX-RECENT-EXPOSURE",
        "context.minutes_since_last_session",
        _SESSION,
        frozenset({"session_request"}),
        frozenset({"declared", "not_applicable"}),
        60,
        False,
        "minutes",
    ),
    ContextFieldPolicy(
        "CTX-SENSOR-QUALITY",
        "context.sensor_quality",
        _DEVICE,
        frozenset({"device_import", "calibration"}),
        frozenset({"measured_with_quality"}),
        60,
        True,
        "enum",
        frozenset({"unavailable", "good", "degraded", "invalid", "conflicting"}),
    ),
    ContextFieldPolicy(
        "CTX-ACCESSIBILITY-MODE",
        "context.accessibility_modes",
        _SESSION,
        frozenset({"self_report", "platform_import", "session_request"}),
        frozenset({"declared", "not_applicable"}),
        24 * 60,
        False,
        "accessibility",
    ),
)

_BY_ID = {policy.id: policy for policy in _POLICIES}


def context_policies() -> dict[str, ContextFieldPolicy]:
    """Return the closed, executable context-field policy map."""
    return dict(_BY_ID)


def context_policy(field_id: str) -> ContextFieldPolicy:
    """Resolve one field or reject absent context authority."""
    try:
        return _BY_ID[field_id]
    except KeyError as exc:
        raise RequestRefusal("unknown context field") from exc


def validate_versions(schema_version: str, notice_version: str) -> None:
    """Reject clients compiled against a stale schema or a stale privacy registry.

    A context event can hold fields of several purposes, so it carries the version of the
    registry as a whole, which changes whenever any purpose's notice does.
    """
    if schema_version != CONTEXT_SCHEMA_VERSION:
        raise RequestRefusal("context schema version is stale")
    if notice_version != PURPOSE_REGISTRY_VERSION:
        raise RequestRefusal("privacy notice version is stale")


def required_purposes(field_ids: set[str]) -> tuple[str, ...]:
    """Return sorted processing purposes required by the selected fields."""
    purposes = {context_policy(field_id).purpose_id for field_id in field_ids}
    if not purposes <= PURPOSES.keys():
        raise RuntimeError("context policy references an unknown purpose")
    return tuple(sorted(purposes))


def validate_value(policy: ContextFieldPolicy, value: Any) -> None:
    """Validate one value against its minimised non-narrative wire shape."""
    if policy.value_kind == "enum":
        if not isinstance(value, str) or value not in policy.allowed_values:
            raise RequestRefusal("context value is outside its allowlist")
        return
    if policy.value_kind == "digest":
        if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
            raise RequestRefusal("device capability value must be a SHA-256 digest")
        return
    if policy.value_kind == "offset":
        if isinstance(value, bool) or not isinstance(value, int) or not -840 <= value <= 840:
            raise RequestRefusal("time-zone offset must be integer minutes in [-840, 840]")
        return
    if policy.value_kind == "minutes":
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            or not 0 <= float(value) <= 10_080
        ):
            raise RequestRefusal("recent exposure must be finite minutes in [0, 10080]")
        return
    if policy.value_kind == "accessibility":
        if not isinstance(value, list) or not 1 <= len(value) <= 5:
            raise RequestRefusal("accessibility modes must be a non-empty bounded list")
        if any(not isinstance(item, str) or item not in _ACCESSIBILITY_MODES for item in value):
            raise RequestRefusal("accessibility mode is outside its allowlist")
        if len(value) != len(set(value)):
            raise RequestRefusal("accessibility modes must be unique")
        if "standard" in value and len(value) != 1:
            raise RequestRefusal("standard accessibility mode cannot be combined")
        return
    raise RuntimeError("unsupported context value policy")
