# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocols route table
"""The protocols routes keep their methods, paths, order and tag.

``fluctara.api.v1.protocols`` includes one router per protocol family in a fixed order.
That order decides the order of the OpenAPI operations and, for overlapping paths, which
route answers first, and every route carries the ``protocols`` tag. The table below is
the order of the single module the package replaced.
"""

from __future__ import annotations

from fastapi import FastAPI

from fluctara.api.v1.protocols import router

#: Every protocols operation in OpenAPI order, under the ``/api/v1/protocols`` prefix.
EXPECTED: list[tuple[str, str]] = [
    ("POST", "/gamma/generate"),
    ("POST", "/vagus/generate"),
    ("POST", "/hrv/generate"),
    ("POST", "/tinnitus/generate"),
    ("GET", "/info/{protocol_type}"),
    ("GET", "/types"),
    ("GET", "/templates"),
    ("GET", "/templates/categories"),
    ("GET", "/templates/popular"),
    ("GET", "/templates/search"),
    ("GET", "/templates/category/{category}"),
    ("GET", "/templates/{protocol_id}"),
    ("POST", "/templates/{protocol_id}/session/start"),
    ("POST", "/session/start/{protocol_id}"),
    ("GET", "/session/{session_id}"),
    ("GET", "/templates/session/{session_id}"),
    ("POST", "/session/{session_id}/next"),
    ("POST", "/templates/session/{session_id}/next"),
    ("POST", "/session/{session_id}/stop"),
    ("POST", "/templates/session/{session_id}/stop"),
    ("POST", "/templates/{protocol_id}/audio"),
    ("POST", "/iaf/estimate"),
    ("POST", "/iaf/from-eeg"),
    ("POST", "/theta-gamma/pac"),
    ("POST", "/theta-gamma/demo/pac"),
    ("GET", "/theta-gamma/modes"),
    ("POST", "/ans/select"),
    ("GET", "/ans/protocols"),
    ("POST", "/breath/start"),
    ("GET", "/breath/patterns"),
    ("POST", "/sessions/start"),
    ("POST", "/sessions/{session_id}/stop"),
    ("GET", "/sessions"),
]


def test_the_route_table_keeps_its_methods_paths_order_and_tag() -> None:
    """The app's OpenAPI lists exactly the expected operations, in order, each tagged."""
    app = FastAPI()
    app.include_router(router)
    operations = [
        (method.upper(), path, operation.get("tags"))
        for path, item in app.openapi()["paths"].items()
        for method, operation in item.items()
    ]
    assert [(method, path) for method, path, _ in operations] == [
        (method, f"/api/v1/protocols{path}") for method, path in EXPECTED
    ]
    assert {tuple(tags or ()) for _, _, tags in operations} == {("protocols",)}
