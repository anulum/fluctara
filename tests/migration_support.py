# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Migration round-trip test support
"""Name the newest Alembic revision that a downgrade round trip can start from.

The Studio project migration deliberately refuses every downgrade so retained
projects are never dropped by an application rollback. Round-trip tests of earlier
revisions therefore upgrade to the revision below it before downgrading, and may
still re-upgrade to ``head`` afterwards.
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

REPOSITORY = Path(__file__).resolve().parents[1]
IRREVERSIBLE_STUDIO_REVISION = "c0d1e2f3a4b5"


def _revision_below_studio() -> str:
    """Read the Studio migration's parent from the real script directory."""
    config = Config(str(REPOSITORY / "alembic.ini"))
    config.set_main_option("script_location", str(REPOSITORY / "src/fluctara/db/migrations"))
    studio = ScriptDirectory.from_config(config).get_revision(IRREVERSIBLE_STUDIO_REVISION)
    if studio is None or not isinstance(studio.down_revision, str):
        raise LookupError("the Studio migration must have exactly one parent revision")
    return studio.down_revision


REVERSIBLE_HEAD = _revision_below_studio()
