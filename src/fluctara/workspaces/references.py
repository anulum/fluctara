# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Workspace reference resolution
"""Resolve original domain-owned identities without copying private content."""

import hashlib
import json
from typing import Literal

from sqlalchemy.orm import Session

from fluctara.contracts.workspace_reference import (
    WorkspaceIdentity,
    WorkspaceInspection,
    WorkspaceReference,
)

Authority = Literal["soundscape", "cosmic-lab", "session-history"]


class ReferenceNotFoundError(LookupError):
    """The exact reference is missing, deleted or belongs to another owner."""


class ReferenceConflictError(ValueError):
    """Pinned content differs from the authority's retained original digest."""


class ReferenceWithdrawnError(ValueError):
    """The source authority no longer admits this exact version."""


def discover_reference(
    authority: Authority,
    identity: str,
    version: str,
    owner_id: str,
    db: Session,
) -> WorkspaceInspection:
    """Read exact reference metadata through the existing authority owner.

    Parameters
    ----------
    authority : Authority
        Supported source, project or original-render custody namespace.
    identity : str
        Stable domain record identifier.
    version : str
        Exact version; never interpreted as a latest-version alias.
    owner_id : str
        Authenticated caller used by every private domain lookup.
    db : Session
        Existing application transaction context, with no new persistence.

    Returns
    -------
    WorkspaceInspection
        Metadata only; no private snapshot or authority to execute.

    Raises
    ------
    ReferenceNotFoundError
        Exact record cannot be disclosed to this caller.

    Notes
    -----
    ``ValueError`` — Identity or version is invalid under the reference contract.
    """
    kinds: dict[Authority, Literal["source", "project", "render"]] = {
        "soundscape": "source",
        "cosmic-lab": "project",
        "session-history": "render",
    }
    kind = kinds[authority]
    reference = WorkspaceIdentity(
        schema_version="fluctara.workspace-reference.v1",
        kind=kind,
        authority=authority,
        id=identity,
        version=version,
    )
    if authority == "soundscape":
        from fluctara.audio.soundscape_library import get_soundscape_source

        try:
            source = get_soundscape_source(identity, version)
        except (KeyError, ValueError) as exc:
            raise ReferenceNotFoundError("workspace reference not found") from exc
        immutable = {
            key: str(source[key])
            for key in (
                "source_id",
                "version",
                "kind",
                "source_class",
                "generator_algorithm",
                "seed",
                "approved_use_window_seconds",
                "loop_strategy",
            )
        }
        encoded = json.dumps(
            immutable, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode()
        digest = hashlib.sha256(encoded).hexdigest()
        return WorkspaceInspection(
            reference=WorkspaceReference(**reference.model_dump(), sha256=digest),
            lifecycle=source["lifecycle"],
            artifact="procedural_source",
            duration_ns=str(source["approved_use_window_seconds"] * 1_000_000_000),
        )
    if authority == "cosmic-lab":
        from fluctara.cosmic.lab_store import CosmicLabStore, LabNotFoundError

        try:
            project = CosmicLabStore(db).revision(owner_id, identity, int(version))
        except LabNotFoundError as exc:
            raise ReferenceNotFoundError("workspace reference not found") from exc
        return WorkspaceInspection(
            reference=WorkspaceReference(**reference.model_dump(), sha256=project.content_sha256),
            lifecycle="active",
            artifact="exploration_revision",
        )
    from fluctara.history.store import HistoryNotFoundError, SessionHistoryStore

    history = SessionHistoryStore(db)
    try:
        snapshot = history.snapshot(history.get(owner_id, identity))
    except HistoryNotFoundError as exc:
        raise ReferenceNotFoundError("workspace reference not found") from exc
    return WorkspaceInspection(
        reference=WorkspaceReference(
            **reference.model_dump(), sha256=snapshot.result.compilation.ir_sha256
        ),
        lifecycle="active",
        artifact="compiled_ir",
        duration_ns=str(snapshot.result.duration_ns),
    )


def resolve_reference(
    reference: WorkspaceReference, owner_id: str, db: Session
) -> WorkspaceInspection:
    """Verify a pinned reference against current ownership and source lifecycle.

    Parameters
    ----------
    reference : WorkspaceReference
        Validated exact pointer with the expected original content digest.
    owner_id : str
        Authenticated caller, never supplied by the reference payload.
    db : Session
        Existing domain database session.

    Returns
    -------
    WorkspaceInspection
        Matching original reference metadata without execution authorisation.

    Raises
    ------
    ReferenceConflictError
        The expected digest does not match retained original content.
    ReferenceWithdrawnError
        The exact source is withdrawn or superseded.

    Notes
    -----
    ``ReferenceNotFoundError`` — The exact owned record is missing or deleted.
    """
    result = discover_reference(reference.authority, reference.id, reference.version, owner_id, db)
    if result.reference.sha256 != reference.sha256:
        raise ReferenceConflictError("workspace reference content does not match")
    if result.lifecycle != "active":
        raise ReferenceWithdrawnError("workspace source version is no longer active")
    return result
