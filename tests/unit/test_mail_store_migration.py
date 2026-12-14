# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail store schema migration tests
"""Opening a mail database created before the outbox stored message bodies."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from fluctara.mail.schema import MAIL_SCHEMA_SQL
from fluctara.mail.sqlite_store import SQLiteMailStore


def _outbox_columns(path: Path) -> set[str]:
    """Return the column names of the outbox table."""
    with closing(sqlite3.connect(path)) as connection, connection:
        return {str(row[1]) for row in connection.execute("PRAGMA table_info(mail_outbox)")}


def test_an_outbox_without_body_columns_gains_them_on_open(tmp_path: Path) -> None:
    """The store adds the text and HTML body columns to an older outbox table, once."""
    database = tmp_path / "mail.db"
    legacy_schema = re.sub(r"\n\s*(text_body|html_body) TEXT,", "", MAIL_SCHEMA_SQL)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executescript(legacy_schema)
    assert {"text_body", "html_body"}.isdisjoint(_outbox_columns(database))

    SQLiteMailStore(str(database)).close()
    assert {"text_body", "html_body"} <= _outbox_columns(database)

    SQLiteMailStore(str(database)).close()
    assert {"text_body", "html_body"} <= _outbox_columns(database)
