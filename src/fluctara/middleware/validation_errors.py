# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Validation-Error Responses That Survive Non-Finite Input
"""Request-validation error responses that survive non-finite input echoes.

FastAPI's default ``RequestValidationError`` handler echoes the offending
``input`` value back inside the 422 detail. A client can put ``NaN`` or
``Infinity`` in a JSON body (``json.loads`` accepts the non-standard
literals), and when a Pydantic constraint rejects it — a bounded
``Field(ge=..., le=...)``, or ``allow_inf_nan=False`` — the echoed input is a
non-finite float that ``json.dumps(..., allow_nan=False)`` (Starlette's
``JSONResponse``) refuses to serialise. The validation error itself then
crashed with a 500, hiding the 422 from the client.

This handler mirrors the default 422 shape exactly, but replaces every
non-finite float in the encoded error payload with its string form
(``"nan"``/``"inf"``/``"-inf"``) so the response always serialises.
"""

from __future__ import annotations

import math
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def finite_safe(value: Any) -> Any:
    """Replace non-finite floats with their string form, recursively.

    Operates on the output of ``jsonable_encoder`` (plain dicts, lists and
    scalars), so only containers and floats need handling.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: finite_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite_safe(item) for item in value]
    return value


async def validation_error_response(request: Request, exc: Exception) -> JSONResponse:
    """422 handler mirroring FastAPI's default, with a serialisable detail.

    Typed ``(Request, Exception)`` to match ``add_exception_handler``; it is
    only ever registered for ``RequestValidationError``.
    """
    assert isinstance(exc, RequestValidationError)
    detail = finite_safe(jsonable_encoder(exc.errors()))
    return JSONResponse(status_code=422, content={"detail": detail})
