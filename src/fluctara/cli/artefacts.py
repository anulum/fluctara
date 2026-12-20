# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Command-line evidence artefacts
"""Write the evidence artefacts of ops commands: never over an existing one, never partial.

Every ops command that records its result in an artefact (a receipt, report, inventory
or export) checks the path with :func:`new_artefact_path` before any other work and
writes it with :func:`write_json_atomic` at the end.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def new_artefact_path(value: str) -> Path:
    """Return ``value`` as the path of an evidence artefact that does not exist yet.

    Every ops command that writes an artefact calls this before any other work, so a
    migration, rollback, drill, probe or re-seal never runs only to be refused at
    the end, with its work done and no artefact recording it.

    Parameters
    ----------
    value : str
        The artefact path given on the command line.

    Returns
    -------
    Path
        ``value`` as a path.

    Notes
    -----
    ``RuntimeError`` — If the artefact or its temporary file already exists.
    """
    path = Path(value)
    refuse_existing_artefact(path)
    return path


def refuse_existing_artefact(path: Path) -> None:
    """Refuse an artefact path when it, or its temporary file, already exists.

    A symbolic link counts as existing even when its target does not: the final hard
    link and the exclusive create of the temporary file could not replace it either, so
    it is refused here, before any work, instead of after it.

    Parameters
    ----------
    path : Path
        The artefact path.

    Raises
    ------
    RuntimeError
        If ``path`` or its ``.<name>.tmp`` sibling exists, as a link included.
    """
    if os.path.lexists(path) or os.path.lexists(path.with_name(f".{path.name}.tmp")):
        raise RuntimeError(f"refusing to overwrite evidence artefact: {path}")


def write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    """Write one mode-0600 JSON artefact without exposing a partial file.

    The JSON goes to a mode-0600 temporary sibling first, is flushed and synced, and is
    then hard-linked to ``path``, so the artefact either appears complete or not at all.
    The temporary file is removed in every case.

    Parameters
    ----------
    path : Path
        The artefact path; its parent is created mode 0700 if missing.
    payload : dict[str, object]
        The JSON object to write, with sorted keys and two-space indentation.

    Raises
    ------
    RuntimeError
        If the artefact, or its temporary file, already exists.
    """
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    # The exclusive create arbitrates temporary-file collisions. The hard link
    # arbitrates final-path collisions, including writers racing the early check.
    if os.path.lexists(path):
        raise RuntimeError(f"refusing to overwrite evidence artefact: {path}")
    try:
        _publish_json(path, temporary, payload)
    except FileExistsError as exc:
        raise RuntimeError(f"refusing to overwrite evidence artefact: {path}") from exc


def _publish_json(path: Path, temporary: Path, payload: dict[str, object]) -> None:
    """Remove only the temporary file that this invocation exclusively created."""
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", closefd=False) as stream:
                json.dump(payload, stream, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            os.close(descriptor)
        temporary.chmod(0o600)
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
