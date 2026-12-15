# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — JSON decoder depth test support
"""Which nesting depths this interpreter's ``json`` decoder takes, for deep-body tests.

From CPython 3.14 the C decoder is bounded by a guard on the real C stack, not by the
recursion limit, so its limit depends on the stack and the build: about 65,000 levels
on the workstation's 3.14.10 and 3.15.2 with an 8 MiB stack, and more than 100,000 on
the hosted runners. The limit is therefore measured once, in a worker thread as the
test client decodes request bodies, for arrays and for objects.

A body the decoder takes reaches validation, so a too-deep value gets the bounded
``422`` echo. A body it refuses never gets that far: FastAPI's body parser answers
any decoding failure other than a JSON syntax error with a fixed ``400``. Neither
path may answer ``5xx``.
"""

from __future__ import annotations

import json
import threading

from httpx2 import Response

#: Deepest nesting the search tries; far beyond any decoder limit seen.
_SEARCH_CEILING = 4_000_000

#: Bytes a level costs in the largest test body built from a refused depth: an object
#: level and an array level side by side (``{"a":`` and ``}`` plus ``[`` and ``]``).
BYTES_PER_REFUSED_LEVEL = 8


def _decodes(depth: int, opening: str, closing: str) -> bool:
    """Return whether ``depth`` levels of ``opening``/``closing`` decode."""
    try:
        json.loads(opening * depth + "1" + closing * depth)
    except RecursionError:
        return False
    return True


def _limit(opening: str, closing: str) -> int:
    """Return the deepest nesting of one shape the decoder takes, to within 1 %."""
    low, high = 1_000, 2_000
    while _decodes(high, opening, closing):
        low, high = high, high * 2
        if high > _SEARCH_CEILING:
            return _SEARCH_CEILING
    while high - low > max(low // 100, 1):
        middle = (low + high) // 2
        if _decodes(middle, opening, closing):
            low = middle
        else:
            high = middle
    return low


def _measure() -> int:
    """Return the decoder limit for the deeper of arrays and objects, in a worker thread."""
    found: list[int] = []

    def measure() -> None:
        """Measure both shapes on this thread's stack."""
        found.append(max(_limit("[", "]"), _limit('{"a":', "}")))

    worker = threading.Thread(target=measure, name="json-depth-probe")
    worker.start()
    worker.join()
    return found[0]


#: Deepest nesting this interpreter's decoder takes, arrays or objects.
DECODER_LIMIT = _measure()

#: Depths the decoder takes on every supported interpreter.
DECODED_DEPTHS: tuple[int, ...] = (100, 5000, 20000)

#: A depth just beyond the measured limit, so the decoder refuses it.
REFUSED_DEPTHS: tuple[int, ...] = (DECODER_LIMIT + max(DECODER_LIMIT // 10, 1_000),)

#: FastAPI's fixed answer when decoding a JSON body fails other than on syntax.
PARSE_REFUSAL = {"detail": "There was an error parsing the body"}


def assert_parse_refusal(response: Response) -> None:
    """Assert FastAPI's fixed ``400`` refusal of a body the decoder could not take."""
    assert response.status_code == 400, response.text
    assert response.json() == PARSE_REFUSAL
