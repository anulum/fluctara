# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification keys and numbers at every depth
"""Inspect the keys and numbers in notification metadata, including nested objects and lists.

A caller can keep a body reading under a nested key (``{"vitals": {"heart_rate": 72}}``) or in
a list of objects, so checks and the withdrawal walk look at every level. The walk is iterative:
stored metadata as deep as the JSON parser accepts cannot exhaust the call stack.
"""

from __future__ import annotations

import math
from collections.abc import Iterator


def _items(value: object) -> Iterator[object]:
    """Walk a decoded JSON value without recursion."""
    pending = [value]
    while pending:
        item = pending.pop()
        yield item
        if isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def metadata_number_problem(value: object) -> str | None:
    """Check the numbers before rendering a notification or changing the inbox.

    Parameters
    ----------
    value : object
        The context or metadata supplied by the caller.

    Returns
    -------
    str | None
        A fixed refusal for a non-finite number at any depth, otherwise None.
    """
    for item in _items(value):
        if isinstance(item, float) and not math.isfinite(item):
            return "Notification metadata must contain only finite numbers"
    return None


def nested_keys(value: object) -> Iterator[str]:
    """Yield every key of every object in ``value``, descending into objects and lists.

    Parameters
    ----------
    value : object
        Decoded JSON metadata, or a request's free-form dictionary.

    Yields
    ------
    str
        Each key once per object it appears in; values that are neither objects nor lists
        contribute nothing.
    """
    for item in _items(value):
        if isinstance(item, dict):
            yield from (str(key) for key in item)
