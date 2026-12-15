# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — JSON decoder depth test support
"""Which nesting depths this interpreter's ``json`` decoder takes, for deep-body tests.

From CPython 3.14 the C decoder is bounded by a guard on the real C stack, not by the
recursion limit. With the default 8 MiB stack it takes about 65,000 levels of arrays or
objects, in the main thread and in worker threads alike (measured on 3.14.10 and
3.15.2), and raises ``RecursionError`` beyond.

A body the decoder takes reaches validation, so a too-deep value gets the bounded
``422`` echo. A body it refuses never gets that far: FastAPI's body parser answers
any decoding failure other than a JSON syntax error with a fixed ``400``. Neither
path may answer ``5xx``.
"""

from __future__ import annotations

from httpx2 import Response

#: Depths the decoder takes on every supported interpreter.
DECODED_DEPTHS: tuple[int, ...] = (100, 5000, 20000)

#: A depth beyond the decoder: half as deep again as its limit, and shallow enough that
#: every test body built from it (at most eight bytes a level) stays under the 1 MiB
#: request ceiling, so the decoder and not the size check refuses it.
REFUSED_DEPTHS: tuple[int, ...] = (100_000,)

#: FastAPI's fixed answer when decoding a JSON body fails other than on syntax.
PARSE_REFUSAL = {"detail": "There was an error parsing the body"}


def assert_parse_refusal(response: Response) -> None:
    """Assert FastAPI's fixed ``400`` refusal of a body the decoder could not take."""
    assert response.status_code == 400, response.text
    assert response.json() == PARSE_REFUSAL
