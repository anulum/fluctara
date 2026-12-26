# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Routes of the paid features
"""Bind the paid features of :mod:`fluctara.platform.membership` to the routes that run them.

What is paid is the work a feature does: computing a field, driving a loop, evaluating
sessions, exporting for research. A person's own entries are never paid, so reading,
exporting and deleting them, stopping or resetting a running tool, demonstrations and
reference lists are open on every plan and do not appear here.

Device integration has no route of its own in the table. It counts connections, which only
the connecting handler knows.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from starlette.routing import compile_path

from fluctara.platform.membership import FEATURE_GATES, Tier

_ANALYTICS_V1 = "/api/v1/analytics"
_ANALYTICS_V3 = "/api/v3/analytics"

_ROUTES_BY_FEATURE: Mapping[str, tuple[tuple[str, str], ...]] = {
    "tab:cymatics": (
        ("POST", "/api/v1/cymatics/cards"),
        ("POST", "/api/v1/cymatics/chladni"),
        ("POST", "/api/v1/cymatics/faraday"),
        ("POST", "/api/v1/cymatics/images"),
        ("POST", "/api/v1/cymatics/lissajous"),
        ("POST", "/api/v1/cymatics/oscilloscope"),
        ("POST", "/api/v1/cymatics/spectrum"),
        ("GET", "/api/v1/cymatics/scpn/{layer}"),
        ("PUT", "/api/v1/cymatics/workspace"),
        ("POST", "/api/v3/cymatics/generate"),
        ("GET", "/api/v3/cymatics/generate/image"),
        ("GET", "/api/v3/cymatics/presets/{preset_name}/image"),
        ("WS", "/ws/cymatics"),
    ),
    "tab:biofeedback": (
        ("POST", "/api/v1/closedloop/start"),
        ("POST", "/api/v2/closedloop/start"),
        ("POST", "/api/v2/arsis-closedloop/start"),
        ("POST", "/api/v2/arsis-closedloop/apply"),
        ("POST", "/api/v2/phase14/biofeedback"),
        ("POST", "/api/v1/biometrics/loop/start"),
        ("POST", "/api/v1/biometrics/loop/adapt"),
        ("WS", "/ws/closedloop"),
    ),
    "tab:analytics": (
        ("GET", f"{_ANALYTICS_V1}/metrics"),
        ("GET", f"{_ANALYTICS_V1}/metrics/{{path_user_id}}"),
        ("GET", f"{_ANALYTICS_V1}/trends"),
        ("GET", f"{_ANALYTICS_V1}/trends/{{path_user_id}}"),
        ("GET", f"{_ANALYTICS_V1}/insights"),
        ("GET", f"{_ANALYTICS_V1}/insights/{{path_user_id}}"),
        ("POST", f"{_ANALYTICS_V1}/charts"),
        ("GET", f"{_ANALYTICS_V1}/users/{{path_user_id}}/metrics"),
        ("GET", f"{_ANALYTICS_V1}/users/{{path_user_id}}/insights"),
        ("GET", f"{_ANALYTICS_V1}/users/{{path_user_id}}/statistics"),
        ("GET", f"{_ANALYTICS_V1}/users/{{path_user_id}}/frequency-distribution"),
        ("GET", f"{_ANALYTICS_V3}/metrics/{{user_id}}"),
        ("GET", f"{_ANALYTICS_V3}/metrics/{{user_id}}/summary"),
        ("GET", f"{_ANALYTICS_V3}/biometrics/{{user_id}}"),
        ("GET", f"{_ANALYTICS_V3}/trends/{{user_id}}"),
        ("GET", f"{_ANALYTICS_V3}/insights/{{user_id}}"),
        ("POST", f"{_ANALYTICS_V3}/insights/{{user_id}}/generate"),
        ("POST", f"{_ANALYTICS_V3}/charts"),
        ("GET", f"{_ANALYTICS_V3}/users/{{user_id}}/metrics"),
        ("GET", f"{_ANALYTICS_V3}/users/{{user_id}}/insights"),
        ("GET", f"{_ANALYTICS_V3}/users/{{user_id}}/statistics"),
        ("GET", f"{_ANALYTICS_V3}/users/{{user_id}}/frequency-distribution"),
    ),
    "scpn_live_bridge": (
        ("POST", "/api/v1/scpn/init"),
        ("POST", "/api/v1/scpn/step"),
        ("POST", "/api/v1/scpn/compile"),
        ("GET", "/api/v1/scpn/state"),
        ("GET", "/api/v1/scpn/audio"),
        ("GET", "/api/v1/scpn/sec"),
        ("GET", "/api/v1/scpn/topology"),
        ("POST", "/api/v3/scpn/init"),
        ("POST", "/api/v3/scpn/step"),
        ("POST", "/api/v3/scpn/evolve"),
        ("GET", "/api/v3/scpn/state"),
        ("WS", "/ws/scpn"),
    ),
    "tab:ssgf": (
        ("POST", "/api/v1/ssgf/init"),
        ("POST", "/api/v1/ssgf/step"),
        ("GET", "/api/v1/ssgf/state"),
        ("GET", "/api/v1/ssgf/audio"),
        ("GET", "/api/v1/ssgf/weights"),
        ("PUT", "/api/v1/ssgf/workspace"),
        ("POST", "/api/v3/ssgf/init"),
        ("POST", "/api/v3/ssgf/step"),
        ("GET", "/api/v3/ssgf/state"),
        ("GET", "/api/v3/ssgf/costs"),
        ("WS", "/ws/ssgf"),
    ),
    "research_export": (
        ("GET", "/api/v1/research/studies/{study_id}/export"),
        ("POST", "/api/v1/research/bids-export"),
        ("POST", "/api/v1/optical/bids-nirs-export"),
        ("POST", "/api/v2/research-export/export"),
        ("GET", "/api/v3/research/studies/{study_id}/export"),
        ("POST", "/api/v3/research-core/study/{study_id}/export"),
    ),
}

#: ``(method, route template)`` → feature identifier; a WebSocket has the method ``WS``.
PAID_ROUTES: Mapping[tuple[str, str], str] = MappingProxyType(
    {route: feature for feature, routes in _ROUTES_BY_FEATURE.items() for route in routes}
)

_PATTERNS = tuple(
    (compile_path(path)[0], method, feature) for (method, path), feature in PAID_ROUTES.items()
)


def paid_feature(method: str, path: str) -> str | None:
    """Name the paid feature that a request would run.

    Parameters
    ----------
    method : str
        HTTP method in capitals, or ``WS`` for a socket.
    path : str
        Concrete path of the request.

    Returns
    -------
    str | None
        Feature identifier, or None for a path that is open on every plan.
    """
    for pattern, bound, feature in _PATTERNS:
        if method == bound and pattern.match(path):
            return feature
    return None


def check_api_path(user_tier: Tier, path: str, method: str | None = None) -> bool:
    """Whether a tier may call a path of the interface.

    Parameters
    ----------
    user_tier : Tier
        Tier to compare.
    path : str
        Concrete path of a request, for example ``/api/v1/cymatics/chladni``.
    method : str | None
        HTTP method in capitals, or ``WS``. None asks for every method of the path.

    Returns
    -------
    bool
        False when a matching paid route needs a higher tier; every other path is open.
    """
    return all(
        user_tier >= FEATURE_GATES[feature]
        for pattern, bound, feature in _PATTERNS
        if method in (None, bound) and pattern.match(path)
    )
