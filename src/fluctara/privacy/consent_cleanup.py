# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Independent consent cleanup operations
"""Run all cleanup operations even if an earlier store failed."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_logger = logging.getLogger(__name__)


class CleanupFailed(RuntimeError):
    """One or more named stores could not complete cleanup."""


def run_cleanup(operations: Iterable[tuple[str, Callable[[], int]]], db: Session) -> dict[str, int]:
    """Attempt every operation, isolating failures on the shared session.

    Parameters
    ----------
    operations : Iterable[tuple[str, Callable[[], int]]]
        Static store names and their independent, repeatable operations.
    db : Session
        Session used by the operations. Each store commits its own changes.

    Returns
    -------
    dict[str, int]
        Counts by store when all operations completed.

    Raises
    ------
    CleanupFailed
        Lists failed stores without including exceptions or account details.
    """
    counts: dict[str, int] = {}
    failed: list[str] = []
    for name, operation in operations:
        try:
            counts[name] = operation()
        except Exception as error:
            failed.append(name)
            _logger.error("Consent cleanup failed for %s (%s)", name, type(error).__name__)
            try:
                db.rollback()
            except Exception as rollback_error:
                _logger.error(
                    "Consent cleanup rollback failed for %s (%s)",
                    name,
                    type(rollback_error).__name__,
                )
    if failed:
        raise CleanupFailed("Consent cleanup failed for " + ", ".join(failed))
    # A store that found nothing may leave its read open. End it, so that a repeated
    # cleanup sees what other requests have stored since.
    db.commit()
    return counts
