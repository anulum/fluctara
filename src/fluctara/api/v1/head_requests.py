# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Answer to a HEAD request
"""Keep a HEAD request from running a GET route.

FastAPI 0.170 answers HEAD on every GET route by running its function and sending the
headers only; older releases refused it. A paid GET route would then run for an account
without the plan, because the plan check knows a route by its method.

:func:`refuse_undeclared_head` runs before every other check of a route, so the answer is the
same with both releases: a route that wants HEAD declares it.
"""

from __future__ import annotations

from fastapi import HTTPException
from starlette.requests import HTTPConnection


async def refuse_undeclared_head(connection: HTTPConnection) -> None:
    """Answer 405 to a HEAD request for a route that does not declare HEAD.

    Parameters
    ----------
    connection : HTTPConnection
        Routed request or socket.

    Raises
    ------
    HTTPException
        Status 405 with the declared methods of the route in ``Allow``.
    """
    if connection.scope.get("method") != "HEAD":
        return
    methods = connection.scope["route"].methods
    if "HEAD" not in methods:
        raise HTTPException(405, headers={"Allow": ", ".join(sorted(methods))})
