# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optional-narrowing test helper
"""Assert-narrow Optionals in tests.

Store and service APIs return ``X | None`` for missing entities; a test that
just indexed the result relied on the happy path and would die with a
``TypeError`` if a regression returned ``None``. ``must()`` states the
expectation explicitly: the test setup guarantees the value exists, and a
regression to ``None`` now fails with a clear ``AssertionError`` at the exact
call site.
"""

from __future__ import annotations

from typing import TypeVar

T = TypeVar("T")


def must(value: T | None) -> T:
    """Return ``value``, asserting the test setup produced a non-None result."""
    assert value is not None
    return value
