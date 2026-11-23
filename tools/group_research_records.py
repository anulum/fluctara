# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group Research Records Tool
"""Operator tool: write research records from ended collective sessions to a new file.

Run ``python tools/group_research_records.py --out records.json`` where the production
database and rights store are configured. Each participant counts only with an active
``PUR-RESEARCH`` grant that the processing gate allows for export, and a score only with an
allowing ``PUR-BIOMETRIC`` choice (:mod:`fluctara.sessions.group_research`). The gate fails
closed while the research retention profile is not approved, so until the owner decides it
the file holds no records. The salt for the pseudonyms is drawn fresh for every run and never
written or printed. The file is created new (an existing path is refused) and readable by its
owner only. No HTTP route offers this; handing the file to approved researchers is an operator
process.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, ProcessingAction
from fluctara.privacy.rights import ProcessingGate, RightsJobStore


def export_allowed(store: RightsJobStore, purpose: str) -> Callable[[str], bool]:
    """Return whether the processing gate allows exporting an account's data for ``purpose``.

    Parameters
    ----------
    store
        The rights store the gate reads grants from.
    purpose
        The purpose id, ``"PUR-RESEARCH"`` or ``"PUR-BIOMETRIC"``.

    Returns
    -------
    Callable[[str], bool]
        A predicate over account ids: the gate's export decision for that account.

    """
    gate = ProcessingGate(store)

    def allowed(user_id: str) -> bool:
        """Say whether ``user_id``'s grant for the purpose allows the export."""
        decision = gate.check(
            user_id,
            purpose,
            PURPOSE_REGISTRY_VERSION,
            ProcessingAction.EXPORT,
            requested_subject_id=user_id,
        )
        return decision.allowed

    return allowed


def write_records(path: Path, records: list[dict[str, Any]]) -> None:
    """Write ``{"sessions": records}`` to a new file readable by its owner only.

    Parameters
    ----------
    path
        Where to write; must not exist yet (``FileExistsError`` otherwise).
    records
        The research records to write.

    """
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"sessions": records}, handle, indent=2, sort_keys=True)
        handle.write("\n")


def main(argv: list[str] | None = None) -> int:
    """Write the research records of every ended room to ``--out``; return the exit code.

    Parameters
    ----------
    argv
        Command-line arguments; ``None`` reads them from ``sys.argv``.

    Returns
    -------
    int
        ``0`` once the file is written.

    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="new file to write")
    args = parser.parse_args(argv)

    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.db.engine import get_session
    from fluctara.sessions.group import GroupRoomManager
    from fluctara.sessions.group_research import research_records

    store = get_rights_store()
    db = get_session()
    try:
        rooms = GroupRoomManager(db).ended_rooms()
    finally:
        db.close()
    records = research_records(
        rooms,
        export_allowed(store, "PUR-RESEARCH"),
        export_allowed(store, "PUR-BIOMETRIC"),
        secrets.token_bytes(32),
    )
    write_records(args.out, records)
    print(f"{len(records)} record(s) from {len(rooms)} ended room(s) written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
