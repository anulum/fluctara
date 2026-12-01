# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — JSON decoder depth test support
"""Which nesting depths this interpreter's ``json`` decoder takes, for deep-body tests.

CPython 3.11's C decoder counts every nesting level against the recursion limit
(1000), so it decodes at most about 990 levels and raises ``RecursionError`` beyond.
Since 3.12 built-in functions no longer use that limit (a separate C-stack guard
protects them) and the decoder takes about 10000 levels. Production runs 3.12.

A body the decoder takes reaches validation, so a too-deep value gets the bounded
``422`` echo. A body it refuses never gets that far: FastAPI's body parser answers
any decoding failure other than a JSON syntax error with a fixed ``400``. Neither
path may answer ``5xx``.
"""

from __future__ import annotations

import sys

from httpx2 import Response

#: Whether this interpreter decodes a depth-5000 body (CPython 3.12 and later).
DECODES_DEPTH_5000 = sys.version_info >= (3, 12)

#: Depths every supported interpreter decodes, plus 5000 where the decoder takes it.
DECODED_DEPTHS: tuple[int, ...] = (100, 5000) if DECODES_DEPTH_5000 else (100,)

#: Depths beyond this interpreter's decoder: 20000 on every interpreter, 5000 on 3.11.
REFUSED_DEPTHS: tuple[int, ...] = (20000,) if DECODES_DEPTH_5000 else (5000, 20000)

#: FastAPI's fixed answer when decoding a JSON body fails other than on syntax.
PARSE_REFUSAL = {"detail": "There was an error parsing the body"}


def assert_parse_refusal(response: Response) -> None:
    """Assert FastAPI's fixed ``400`` refusal of a body the decoder could not take."""
    assert response.status_code == 400, response.text
    assert response.json() == PARSE_REFUSAL
