# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Observe device lifecycles
"""Observe calls at device boundaries without changing the driver or its caller."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import get_ident
from types import CodeType


@contextmanager
def at_entry(
    observe: Callable[[CodeType], None], *methods: CodeType, include_workers: bool = False
) -> Iterator[None]:
    """Observe real method entries on the caller and optionally its polling threads."""
    caller = get_ident()

    def entered(code: CodeType, _offset: int) -> None:
        if include_workers or get_ident() == caller:
            observe(code)

    monitor = sys.monitoring
    tool = next(number for number in (3, 4) if monitor.get_tool(number) is None)
    monitor.use_tool_id(tool, "device lifecycle checks")
    try:
        monitor.register_callback(tool, monitor.events.PY_START, entered)
        for method in methods:
            monitor.set_local_events(tool, method, monitor.events.PY_START)
        yield
    finally:
        monitor.clear_tool_id(tool)
        monitor.free_tool_id(tool)
