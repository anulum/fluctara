# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Route Warm-Up
"""Eager materialisation of FastAPI's lazy included-router tables.

FastAPI 0.139 wraps every ``include_router`` in a lazy ``_IncludedRouter``
proxy whose effective route table is built under a lock on the FIRST request
that walks past it (older FastAPI flattened at include time). For this app —
~190 routers, ~2,000 routes — that build costs ~16 s on a dev box and far
more on the 2-vCPU production host, so a cold server stalls its event loop
while the first request burst races the per-proxy build lock (measured: a
browser first-load left /health unanswered for 60 s+).

Walking the proxies once at startup (before the socket binds) restores the
eager semantics: the port opening again means "ready to serve".
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def materialise_included_routers(routes: Iterable[Any]) -> int:
    """Force every lazy included-router proxy in ``routes`` to build now.

    Duck-typed on ``effective_candidates`` so it is a no-op for plain routes
    and for FastAPI versions that flatten eagerly. Returns the number of
    proxies touched (0 when there is nothing lazy to materialise).
    """
    count = 0
    for route in routes:
        effective = getattr(route, "effective_candidates", None)
        if effective is None:
            continue
        count += 1 + materialise_included_routers(effective())
        route.effective_low_priority_routes()
    return count
