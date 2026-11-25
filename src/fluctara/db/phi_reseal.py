# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sealing of stored plaintext rows of stores that seal at rest
"""Seal the plaintext rows of every ``generic_store`` engine that seals at rest.

A class opts into AES-GCM sealing with ``_seal_at_rest = True``
(:class:`fluctara.db.persistent.PersistentEngineMixin`). Rows written before the
flag was set, or while no PHI key was configured, stay plaintext until they are
rewritten, because :func:`fluctara.db.field_seal.unseal` reads both forms. This
module finds those rows and seals them in place, so a store's policy holds for
every stored row and not only for new writes.

The policy is declared per class but the rows are keyed by engine name, and an
unsealed class cannot read a sealed row. Every class that shares an engine name
must therefore declare the same policy: :func:`engine_seal_policies` reports the
declarations and :func:`sealed_engine_names` refuses an engine whose classes
disagree.
"""

from __future__ import annotations

import functools
import importlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

import fluctara
from fluctara.db import field_seal
from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin

#: Rows read and sealed per transaction unless the caller chooses otherwise.
DEFAULT_BATCH_SIZE = 500


class ResealRefused(RuntimeError):
    """The pass was asked for something that would leave a store unreadable or unsealed."""


@dataclass(frozen=True)
class ResealReport:
    """The outcome of one pass over the sealing engines.

    Attributes
    ----------
    engines:
        The engines the pass covered, sorted, each named once.
    plaintext_rows:
        Rows found without the sealed-payload prefix.
    sealed_rows:
        Rows this pass sealed. Lower than ``plaintext_rows`` on a dry run, and when
        the application rewrote a row between the read and the update (it is then
        already sealed by its own class).
    applied:
        Whether rows were sealed (``False`` for the default dry run).
    """

    engines: tuple[str, ...]
    plaintext_rows: int
    sealed_rows: int
    applied: bool

    def to_json(self) -> dict[str, object]:
        """The report as a value-free JSON object (counts and engine names only)."""
        return {
            "schema": "fluctara.phi-reseal-report.v1",
            "engines": list(self.engines),
            "plaintext_rows": self.plaintext_rows,
            "sealed_rows": self.sealed_rows,
            "applied": self.applied,
        }


@functools.cache
def _engine_modules() -> tuple[str, ...]:
    """Dotted names of the package modules whose source mentions the storage mixin."""
    root = Path(fluctara.__file__).parent
    names: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if PersistentEngineMixin.__name__ not in path.read_text(encoding="utf-8"):
            continue
        parts = path.relative_to(root.parent).with_suffix("").parts
        names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return tuple(names)


def engine_seal_policies() -> dict[str, frozenset[bool]]:
    """Map every package engine name to the seal policies its classes declare.

    Every package module that mentions the mixin is imported first, so the map
    covers every class that can write the table, inherited flags included.

    Returns
    -------
    dict[str, frozenset[bool]]
        Engine name to the set of ``_seal_at_rest`` values of its classes; a set
        with both values is a mixed engine.
    """
    for name in _engine_modules():
        importlib.import_module(name)
    policies: dict[str, set[bool]] = {}
    pending = list(PersistentEngineMixin.__subclasses__())
    while pending:
        cls = pending.pop()
        pending.extend(cls.__subclasses__())
        if cls.__module__.startswith("fluctara.") and cls._engine_name != "unknown":
            policies.setdefault(cls._engine_name, set()).add(bool(cls._seal_at_rest))
    return {name: frozenset(values) for name, values in policies.items()}


def sealed_engines_from(policies: Mapping[str, frozenset[bool]]) -> tuple[str, ...]:
    """The engine names in ``policies`` whose every class seals at rest, sorted.

    Parameters
    ----------
    policies:
        Engine name to declared policies, as :func:`engine_seal_policies` returns.

    Raises
    ------
    ResealRefused
        When an engine's classes declare different policies; sealing its rows
        could make the plaintext class's rows unreadable.
    """
    mixed = sorted(name for name, values in policies.items() if len(values) > 1)
    if mixed:
        raise ResealRefused(f"engines with mixed seal-at-rest policies: {', '.join(mixed)}")
    return tuple(sorted(name for name, values in policies.items() if values == {True}))


def sealed_engine_names() -> tuple[str, ...]:
    """The package's engine names whose every class seals at rest, sorted.

    Raises
    ------
    ResealRefused
        When an engine's classes declare different policies (see
        :func:`sealed_engines_from`).
    """
    return sealed_engines_from(engine_seal_policies())


def reseal_plaintext_rows(
    db: Session,
    engines: Sequence[str],
    *,
    apply: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> ResealReport:
    """Count the plaintext rows of ``engines`` and, with ``apply``, seal them.

    Rows are visited in id order, ``batch_size`` per transaction. Each is sealed by
    a compare-and-set update on the payload just read, so a row the application
    rewrites meanwhile is left as written, and ``updated_at`` keeps its value, since
    the content does not change. Rows stay readable throughout, because
    the mixin reads sealed and plaintext rows alike. The default is a dry run that
    only counts. A payload that is not JSON stops the pass before anything in its
    batch is committed.

    Parameters
    ----------
    db:
        A session on the application database.
    engines:
        Engine names to cover; each must be one of :func:`sealed_engine_names`.
    apply:
        Seal the rows. Without it the database is not changed.
    batch_size:
        Rows read and sealed per transaction, at least 1.

    Returns
    -------
    ResealReport
        Value-free counts.

    Raises
    ------
    ResealRefused
        When ``batch_size`` is below 1, an engine does not seal at rest, or
        ``apply`` is set without a configured PHI key.
    json.JSONDecodeError
        When a plaintext payload is not JSON (a corrupt row is never sealed).
    """
    if batch_size < 1:
        raise ResealRefused("batch_size must be at least 1")
    not_sealing = sorted(set(engines) - set(sealed_engine_names()))
    if not_sealing:
        raise ResealRefused(f"engines that do not seal at rest: {', '.join(not_sealing)}")
    if apply and not field_seal.phi_seal_enabled():
        raise ResealRefused("FLUCTARA_PHI_ENCRYPTION_KEY must be set to seal stored rows")
    plaintext_rows = sealed_rows = 0
    last_id = 0
    while True:
        rows = db.execute(
            select(GenericStore.id, GenericStore.data_json)
            .where(
                GenericStore.engine.in_(list(engines)),
                GenericStore.id > last_id,
                ~GenericStore.data_json.startswith(field_seal.SEALED_PAYLOAD_PREFIX),
            )
            .order_by(GenericStore.id)
            .limit(batch_size)
        ).all()
        if not rows:
            break
        plaintext_rows += len(rows)
        if apply:
            for row_id, payload in rows:
                json.loads(payload)
                result = cast(
                    CursorResult[Any],
                    db.execute(
                        update(GenericStore)
                        .where(GenericStore.id == row_id, GenericStore.data_json == payload)
                        .values(
                            data_json=field_seal.seal(payload),
                            updated_at=GenericStore.updated_at,
                        )
                    ),
                )
                sealed_rows += result.rowcount
            db.commit()
        last_id = rows[-1][0]
    return ResealReport(tuple(sorted(set(engines))), plaintext_rows, sealed_rows, apply)


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "ResealRefused",
    "ResealReport",
    "engine_seal_policies",
    "reseal_plaintext_rows",
    "sealed_engine_names",
    "sealed_engines_from",
]
