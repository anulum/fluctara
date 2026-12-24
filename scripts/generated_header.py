# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ownership dates for generated public files
"""Retain the ownership year only for an identical existing file."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

_CONCEPTS = re.compile("© Concepts 1996–([0-9]{4}) Miroslav Šotek".encode())


def dated_output(target: Path | None, today: date | None, render: Callable[[int], str]) -> str:
    """Render with the UTC year unless an earlier render matches every byte.

    The first header line supplies a candidate year only. Rendering both
    ownership lines and comparing the complete file also checks the second
    year, notices, attribution dates and the payload.
    """
    # Calendar dates name a day directly. Instants must agree across build hosts.
    when = today if today is not None else datetime.now(UTC)
    current = when.astimezone(UTC).year if isinstance(when, datetime) else when.year
    if target is not None and target.is_file():
        with target.open("rb") as stream:
            match = _CONCEPTS.search(stream.read(512))
            if match and 2020 <= (year := int(match[1])) < current:
                previous = render(year)
                stream.seek(0)
                if previous.encode("utf-8") == stream.read():
                    return previous
    return render(current)
