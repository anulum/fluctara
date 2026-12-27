# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Per-account effectiveness test histories
"""Keep other callers' session data alive while an account test runs."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from fluctara.api.v1.effectiveness_compat import forget_effectiveness


@contextmanager
def isolated_scores(
    *accounts: str, clear_sessions: tuple[Callable[[str], int], ...] = ()
) -> Iterator[None]:
    """Clear only the named accounts before and after a scoring flow.

    Parameters
    ----------
    *accounts : str
        Token subjects used by the test.
    clear_sessions : tuple[Callable[[str], int], ...]
        Account erasers for any accompanying gamma or EEG sessions.

    Yields
    ------
    None
        Run the test with empty histories for these subjects.
    """

    def clear() -> None:
        """Use the same per-account operations as a withdrawal or erasure."""
        with Session() as db:
            for subject in accounts:
                forget_effectiveness(subject, db)
                for erase in clear_sessions:
                    erase(subject)

    clear()
    try:
        yield
    finally:
        clear()
