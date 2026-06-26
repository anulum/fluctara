# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite path helpers
"""Filesystem helpers for SQLite-backed platform stores."""

from __future__ import annotations

from pathlib import Path


def ensure_sqlite_parent(db_path: str | Path) -> None:
    """Create the parent directory for a file-backed SQLite database.

    Parameters
    ----------
    db_path:
        SQLite database path. The in-memory sentinel ``":memory:"`` is ignored.
    """
    if str(db_path) == ":memory:":
        return
    Path(db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
