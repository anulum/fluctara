# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Units of the numeric HTTP API fields
"""State the unit of every numeric field and parameter in the OpenAPI document.

A caller cannot tell from ``duration`` whether to send seconds or minutes. The reviewed
registry in ``field_units.json`` answers that for each numeric request field, response field
and query parameter, and :func:`annotate_units` writes the answer into the OpenAPI document:

* ``x-unit`` holds the UCUM unit, ``1`` for a dimensionless number;
* ``x-unit-status: contextual`` marks a value whose unit its own record carries, such as the
  ``value`` beside a ``unit`` or ``metric``;
* ``x-unit-status: relative`` marks a value on a linear scale of the caller's choice, the
  same for every field so marked in one request. The results do not depend on that scale;
  a result that returns the signal itself is on the caller's scale too;
* ``x-unit-status: uninterpreted`` marks a value the service accepts, and may store or return
  unchanged, but never calculates with;
* ``x-unit-status: undeclared`` marks a value whose unit nobody has looked up. No field is
  so marked, and a test keeps it that way.

A field is looked up by its owner and name, then by its name, then by a unit suffix such as
``_hz``. A numeric field that none of these settle is refused, so a new field cannot enter
the API without a unit.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

REGISTRY_PATH = Path(__file__).with_name("field_units.json")
CONTEXTUAL = "contextual"
UNDECLARED = "undeclared"
RELATIVE = "relative"
UNINTERPRETED = "uninterpreted"


class UnknownUnitError(LookupError):
    """A numeric API field has no entry in the unit registry."""


@dataclass(frozen=True)
class FieldUnits:
    """The reviewed unit assignments, indexed for lookup."""

    qualified: Mapping[str, str]
    named: Mapping[str, str]
    suffixes: tuple[tuple[str, str], ...]
    contextual: frozenset[str]
    undeclared: frozenset[str]
    relative: frozenset[str] = frozenset()
    uninterpreted: frozenset[str] = frozenset()

    def annotation(self, owner: str, name: str) -> dict[str, str]:
        """Return the OpenAPI extension that states one field's unit.

        Parameters
        ----------
        owner : str
            Schema name, or method and path of the operation for a query parameter.
        name : str
            Field or parameter name.

        Returns
        -------
        dict[str, str]
            ``x-unit`` with a UCUM unit, or ``x-unit-status`` when there is none to state.

        Raises
        ------
        UnknownUnitError
            If the registry does not cover the field.
        """
        key = f"{owner}.{name}"
        if key in self.undeclared:
            return {"x-unit-status": UNDECLARED}
        if key in self.relative:
            return {"x-unit-status": RELATIVE}
        if key in self.uninterpreted:
            return {"x-unit-status": UNINTERPRETED}
        unit = self.qualified.get(key) or self.named.get(name)
        if unit is not None:
            return {"x-unit": unit}
        if name in self.contextual:
            return {"x-unit-status": CONTEXTUAL}
        for suffix, suffix_unit in self.suffixes:
            if name.endswith(suffix):
                return {"x-unit": suffix_unit}
        raise UnknownUnitError(f"{key} has no unit; add it to {REGISTRY_PATH.name}")


@cache
def field_units() -> FieldUnits:
    """Read the registry once per process."""
    raw = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    named = {name: unit for unit, names in raw["fields"].items() for name in names}
    named.update(dict.fromkeys(raw["dimensionless"], "1"))
    return FieldUnits(
        qualified=raw["qualified"],
        named=named,
        suffixes=tuple(sorted(raw["suffixes"].items(), key=lambda item: -len(item[0]))),
        contextual=frozenset(raw["contextual"]),
        undeclared=frozenset(raw["undeclared"]),
        relative=frozenset(raw["relative"]),
        uninterpreted=frozenset(raw["uninterpreted"]),
    )


def _is_numeric(schema: Mapping[str, Any]) -> bool:
    """Report whether a schema is a number, a list of numbers, or a union holding either."""
    if schema.get("type") in ("number", "integer"):
        return True
    if schema.get("type") == "array":
        return _is_numeric(schema.get("items", {}))
    return any(_is_numeric(option) for key in ("anyOf", "oneOf") for option in schema.get(key, ()))


def numeric_fields(document: Mapping[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Yield the owner, name and mutable schema of every numeric field and parameter."""
    for owner, schema in document.get("components", {}).get("schemas", {}).items():
        for name, field in schema.get("properties", {}).items():
            if _is_numeric(field):
                yield owner, name, field
    for path, item in document["paths"].items():
        for method, operation in item.items():
            for parameter in operation.get("parameters", ()):
                if _is_numeric(parameter["schema"]):
                    yield f"{method.upper()} {path}", parameter["name"], parameter["schema"]


def annotate_units(document: dict[str, Any]) -> dict[str, Any]:
    """Write each numeric field's unit into an OpenAPI document and return the document."""
    units = field_units()
    for owner, name, field in numeric_fields(document):
        field.update(units.annotation(owner, name))
    return document
