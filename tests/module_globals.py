# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Changes to application module globals
"""Compare existing Fluctara namespaces without keeping their objects alive."""

from __future__ import annotations

import sys
from itertools import chain
from types import ModuleType

type _Members = dict[int, tuple[int, ...] | frozenset[int]]
type _Binding = tuple[int, _Members]
type Snapshot = dict[str, dict[str, _Binding]]


def _members(root: object) -> _Members:
    """Record edges between exact built-ins, once per container even in a cycle."""
    edges: _Members = {}
    pending = [root]
    while pending:
        value = pending.pop()
        address = id(value)
        if address in edges:
            continue
        # Never invoke an application's iterator, equality, hash or representation.
        children: tuple[object, ...]
        unordered = False
        if type(value) is dict:
            children = tuple(chain.from_iterable(value.copy().items()))
        elif type(value) is list or type(value) is tuple:
            children = tuple(value)
        elif type(value) is set or type(value) is frozenset:
            children = tuple(value)
            unordered = True
        else:
            continue
        identities = map(id, children)
        edges[address] = frozenset(identities) if unordered else tuple(identities)
        pending.extend(children)
    return edges


def snapshot() -> Snapshot:
    """Read loaded application globals, ignoring import metadata and package links."""
    modules = sys.modules.copy()
    result: Snapshot = {}
    for name, module in modules.items():
        if type(module) is not ModuleType or not (
            name == "fluctara" or name.startswith("fluctara.")
        ):
            continue
        namespace: dict[str, _Binding] = {}
        result[name] = namespace
        for key, value in vars(module).copy().items():
            if type(key) is not str or not key.isidentifier() or key.startswith("__"):
                continue
            if type(value) is ModuleType and modules.get(f"{name}.{key}") is value:
                continue
            namespace[key] = (id(value), _members(value))
    return result


def changes(before: Snapshot, after: Snapshot) -> list[str]:
    """Name changed bindings and containers in deterministic module and variable order."""
    found = []
    for name in sorted(before):
        if name not in after:
            found.append(f"unloaded {name}")
            continue
        old, new = before[name], after[name]
        for key in sorted(old.keys() | new.keys()):
            if key not in old:
                kind = "added"
            elif key not in new:
                kind = "removed"
            elif old[key][0] != new[key][0]:
                kind = "rebound"
            elif old[key][1] != new[key][1]:
                kind = "mutated"
            else:
                continue
            found.append(f"{kind} {name}.{key}")
    return found
