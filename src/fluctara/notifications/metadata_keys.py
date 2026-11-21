# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every key of a notification's metadata, at any depth
"""Walk the keys of a notification's metadata, including those of nested objects and lists.

A caller can keep a body reading under a nested key (``{"vitals": {"heart_rate": 72}}``) or in
a list of objects, so checks and the withdrawal walk look at every level. The walk is iterative:
stored metadata as deep as the JSON parser accepts cannot exhaust the call stack.
"""

from __future__ import annotations

from collections.abc import Iterator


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
    pending: list[object] = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            yield from (str(key) for key in item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
