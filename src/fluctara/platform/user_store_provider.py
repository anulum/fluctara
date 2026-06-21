# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared user-store provider
"""Single process-wide :class:`UserStore` instance.

Auth credentials live in their own SQLite store (``auth.db``), deliberately
separate from the ORM database. Both the auth routes and the ORM identity
bridge must read the *same* store instance — otherwise an in-memory store used
in tests would hold users in one instance and be queried through another. This
module owns that single instance and the env-derived path resolution.
"""

from __future__ import annotations

import os
from pathlib import Path

from fluctara.platform.store import UserStore

_store: UserStore | None = None


def _resolve_db_path() -> str:
    """``auth.db`` beside the ORM database, or ``:memory:`` in dev/test."""
    base_db = os.environ.get("FLUCTARA_DB_PATH", ":memory:")
    if base_db == ":memory:":
        return ":memory:"
    return str(Path(base_db).parent / "auth.db")


def get_user_store() -> UserStore:
    """Return the process-wide user store, creating it on first use."""
    global _store
    if _store is None:
        _store = UserStore(db_path=_resolve_db_path())
    return _store


def reset_user_store() -> None:
    """Drop the cached store so the next :func:`get_user_store` rebuilds it.

    Test hook only — lets a test isolate its own in-memory user store.
    """
    global _store
    _store = None
