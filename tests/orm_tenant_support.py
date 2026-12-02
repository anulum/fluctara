# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM tenant storage test support
"""A file-backed ORM database whose tenant table a test can remove and restore."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


class OrmTenantStorage:
    """A fresh file-backed ORM database whose tenant table a test can remove and restore."""

    def __init__(self, path: Path) -> None:
        """Remember the bound ORM database file."""
        self.path = path

    def break_tenant_lookup(self) -> None:
        """Drop the ORM table behind tenant lookups, as a missing migration would leave it."""
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("DROP TABLE generic_store")

    def restore(self) -> None:
        """Recreate every ORM table on the bound engine."""
        from fluctara.db.engine import get_engine
        from fluctara.db.models import Base

        Base.metadata.create_all(bind=get_engine())
