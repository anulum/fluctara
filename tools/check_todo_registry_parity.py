#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check the TODO lane's card table against the execution registry.
"""Check that the TODO lane still says what the execution registry says.

The registry is the state owner for the product-experience cards; the table in
`TODO.md` between the `EXECUTION-REGISTRY` markers is a projection of it, kept by
hand. Nothing checked the two agreed, and on 2026-09-06 they did not: the
registry held `OPS-01` at `BLOCKED_DECISION` while the table still advertised it
as `READY`, with `AMB-A3` and `GRANT-01` shown as `WAITING` when both were
blocked on owner decisions.

That is the expensive direction for this drift to run. A card the projection
calls `READY` is precisely what a fresh agent picks up first, so a stale row does
not produce a wrong report — it produces wasted work on something nobody can
finish, and a handover claiming a queue state that was never true.

The tool compares two local files and contacts nothing. Both are private and
gitignored, so a checkout without them is normal rather than broken: absence is
reported and exits 0, because a check that cannot see its subject must say so
instead of passing quietly.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REGISTRY_PATH = Path("docs/internal/backlogs/product-experience/execution-registry.json")
TODO_PATH = Path("docs/internal/TODO.md")
START_MARKER = "<!-- EXECUTION-REGISTRY:START -->"
END_MARKER = "<!-- EXECUTION-REGISTRY:END -->"
_ROW = re.compile(r"^\|\s*(?P<id>[A-Z]+(?:-[A-Z0-9]+)+)\s*\|[^|]*\|\s*(?P<state>[A-Z_]+)\s*\|")


def parse_registry(text: str) -> dict[str, str]:
    """Return each card id mapped to the state the registry holds for it.

    Parameters
    ----------
    text : str
        Contents of the execution registry JSON document.

    Returns
    -------
    dict[str, str]
        Card id to state, for every entry under ``tasks``.

    Raises
    ------
    ValueError
        If the document is not an object with a ``tasks`` list, or an entry
        lacks an ``id`` or a ``state``.
    """
    document = json.loads(text)
    if not isinstance(document, dict) or not isinstance(document.get("tasks"), list):
        raise ValueError("registry must be an object with a tasks list")
    states: dict[str, str] = {}
    for task in document["tasks"]:
        if not isinstance(task, dict) or not isinstance(task.get("id"), str):
            raise ValueError("every registry task needs a string id")
        if not isinstance(task.get("state"), str):
            raise ValueError(f"registry task {task['id']} needs a string state")
        states[task["id"]] = task["state"]
    return states


def parse_projection(text: str) -> dict[str, str]:
    """Return each card id mapped to the state the TODO table shows for it.

    Only rows between the registry markers are read, so prose elsewhere in the
    lane that happens to mention a card id cannot be mistaken for a status row.
    IDs have an uppercase alphabetic prefix followed by one or more nonempty,
    hyphen-separated uppercase alphanumeric segments. Complete IDs are kept
    verbatim; malformed segments are not normalised or read as a shorter ID.

    Parameters
    ----------
    text : str
        Contents of the TODO lane document.

    Returns
    -------
    dict[str, str]
        Card id to state, for every table row between the markers.

    Raises
    ------
    ValueError
        If the markers are missing or out of order.
    """
    start = text.find(START_MARKER)
    end = text.find(END_MARKER)
    if start < 0 or end < 0 or end < start:
        raise ValueError("TODO lane is missing an ordered pair of registry markers")
    states: dict[str, str] = {}
    for line in text[start + len(START_MARKER) : end].splitlines():
        match = _ROW.match(line)
        if match is not None:
            states[match.group("id")] = match.group("state")
    return states


def parity_violations(registry: dict[str, str], projection: dict[str, str]) -> list[str]:
    """Return every way the projection disagrees with the registry.

    Violations are returned rather than raised so that the positive check and the
    tests' negative controls exercise one function instead of two.

    Parameters
    ----------
    registry : dict[str, str]
        Card id to state, from the state owner.
    projection : dict[str, str]
        Card id to state, from the TODO table.

    Returns
    -------
    list[str]
        Human-readable violations, ordered by card id; empty when the two agree.
    """
    violations: list[str] = []
    for card in sorted(set(registry) | set(projection)):
        held = registry.get(card)
        shown = projection.get(card)
        if held is None:
            violations.append(f"{card}: shown as {shown} but the registry has no such card")
        elif shown is None:
            violations.append(f"{card}: registry holds {held} but the table has no row")
        elif held != shown:
            violations.append(f"{card}: table says {shown}, registry says {held}")
    return violations


def main() -> int:
    """Compare the two documents and report every disagreement.

    Returns
    -------
    int
        ``0`` when the documents agree or either is absent from this checkout,
        ``1`` when at least one card disagrees.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--todo", type=Path, default=TODO_PATH)
    args = parser.parse_args()
    missing = [str(path) for path in (args.registry, args.todo) if not path.is_file()]
    if missing:
        print(f"not checked: {', '.join(missing)} absent from this checkout")
        return 0
    violations = parity_violations(
        parse_registry(args.registry.read_text(encoding="utf-8")),
        parse_projection(args.todo.read_text(encoding="utf-8")),
    )
    for violation in violations:
        print(violation, file=sys.stderr)
    if violations:
        print(
            f"{len(violations)} card(s) disagree between the TODO lane and the registry",
            file=sys.stderr,
        )
        return 1
    print("TODO lane and execution registry agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
