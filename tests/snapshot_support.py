# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Approval snapshots for reports and generated text
"""Compare generated text with an approved snapshot committed under ``tests/snapshots``.

A snapshot test renders a report or generated file deterministically and compares it, byte
for byte, with the approved copy. A difference fails with a unified diff, so the change is
reviewed as text. After reviewing an intended change, run the test once with
``FLUCTARA_UPDATE_SNAPSHOTS=1`` to write the new approved copy, and commit it with the
change that caused it. A missing snapshot fails unless that variable is set, so a new
snapshot is always a deliberate commit.
"""

from __future__ import annotations

import difflib
import os
from pathlib import Path

SNAPSHOTS = Path(__file__).resolve().parent / "snapshots"
UPDATE_VARIABLE = "FLUCTARA_UPDATE_SNAPSHOTS"


def assert_matches_snapshot(name: str, text: str, *, directory: Path = SNAPSHOTS) -> None:
    """Fail with a diff unless ``text`` equals the approved snapshot ``name``.

    Parameters
    ----------
    name : str
        File name of the snapshot below ``directory``.
    text : str
        Freshly generated text; it must end with a newline.
    directory : Path
        Folder holding the approved snapshots.

    Raises
    ------
    AssertionError
        If the text lacks its final newline, the snapshot is missing, or the two differ.
    """
    assert text.endswith("\n"), f"{name}: generated text must end with a newline"
    path = directory / name
    if os.environ.get(UPDATE_VARIABLE) == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    assert path.is_file(), (
        f"{name}: no approved snapshot; review the output and set {UPDATE_VARIABLE}=1"
    )
    approved = path.read_text(encoding="utf-8")
    if approved != text:
        diff = "".join(
            difflib.unified_diff(
                approved.splitlines(keepends=True),
                text.splitlines(keepends=True),
                fromfile=f"approved/{name}",
                tofile=f"generated/{name}",
                n=2,
            )
        )
        raise AssertionError(f"{name} differs from its approved snapshot:\n{diff[:20_000]}")
