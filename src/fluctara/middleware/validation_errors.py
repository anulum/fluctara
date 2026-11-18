# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Validation-Error Responses That Survive Unencodable Input Echoes
"""Request-validation error responses that survive unencodable input echoes.

FastAPI's default ``RequestValidationError`` handler echoes the offending
``input`` value back inside the 422 detail. Two kinds of client input cannot be
written back by Starlette's ``JSONResponse`` (``json.dumps(..., allow_nan=False)``
encoded as UTF-8):

- ``NaN`` or ``Infinity`` in a JSON body (``json.loads`` accepts the non-standard
  literals) rejected by a bounded ``Field(ge=..., le=...)`` or
  ``allow_inf_nan=False``; and
- a lone UTF-16 surrogate escape such as ``"\\ud800"`` in a JSON string, which
  ``json.loads`` decodes to a code point UTF-8 cannot encode and Pydantic rejects.

The validation error itself then crashed with a 500, hiding the 422 from the
client. This handler mirrors the default 422 shape exactly, but replaces every
non-finite float in the encoded error payload with its string form
(``"nan"``/``"inf"``/``"-inf"``) and every lone surrogate in a string or key with
U+FFFD REPLACEMENT CHARACTER, so the response always serialises.
"""

from __future__ import annotations

import math
import re
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

_LONE_SURROGATE = re.compile(f"[{chr(0xD800)}-{chr(0xDFFF)}]")
_REPLACEMENT_CHARACTER = chr(0xFFFD)


def json_safe(value: Any) -> Any:
    """Make an encoded error payload serialisable as strict UTF-8 JSON, recursively.

    Non-finite floats become their string form; lone surrogates in strings and
    keys become U+FFFD. ``json.loads`` joins valid surrogate pairs into one code
    point, so any surrogate left in a decoded string is unpaired. Operates on the
    output of ``jsonable_encoder`` (plain dicts, lists and scalars), so only
    containers, floats and strings need handling.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, str):
        return _LONE_SURROGATE.sub(_REPLACEMENT_CHARACTER, value)
    if isinstance(value, dict):
        return {json_safe(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


async def validation_error_response(request: Request, exc: Exception) -> JSONResponse:
    """422 handler mirroring FastAPI's default, with a serialisable detail.

    Typed ``(Request, Exception)`` to match ``add_exception_handler``; it is
    only ever registered for ``RequestValidationError``.
    """
    assert isinstance(exc, RequestValidationError)
    detail = json_safe(jsonable_encoder(exc.errors()))
    return JSONResponse(status_code=422, content={"detail": detail})
