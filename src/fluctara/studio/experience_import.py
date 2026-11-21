# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Verified whole-file import to independent project custody
"""Revalidate signed bytes and original authority before saving a separate project."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import BinaryIO

from sqlalchemy.orm import Session

from fluctara.contracts.experience_bundle import CreateExperienceProject
from fluctara.studio.experience_archive import read_experience_archive
from fluctara.studio.experience_identity import ExperienceIdentity
from fluctara.studio.experience_pcm_digest import verify_archive_pcm_sha256
from fluctara.studio.experience_rights import verify_experience_rights
from fluctara.studio.experience_safety_veto import evaluate_imported_experience_safety
from fluctara.studio.export_lifecycle import StudioExportStores
from fluctara.studio.store import StudioRevision, StudioStore


def import_experience_project(
    source: BinaryIO,
    digest: str,
    key: str,
    owner: str,
    db: Session,
    stores: StudioExportStores,
    identity: ExperienceIdentity,
    checkpoint: Callable[[], None],
    *,
    merchant_id: str,
    writes_enabled: bool,
) -> StudioRevision:
    """Verify a complete uploaded file and current authority before an owner-scoped save.

    Parameters
    ----------
    source : BinaryIO
        Complete seekable private upload owned by the caller for this operation.
    digest : str
        SHA-256 measured by the caller over every original uploaded byte.
    key : str
        Stable authenticated-account request identity, retained on uncertain retries.
    owner : str
        Current authenticated account, never a claim taken from the archive.
    db : Session
        Dedicated original project and reference-authority transaction session.
    stores : StudioExportStores
        Existing account-retirement fence and retained billing authority.
    identity : ExperienceIdentity
        Independently configured retained public issuer pins; no signer is required.
    checkpoint : Callable[[], None]
        Caller deadline/cancellation fence, invoked during reading and before saving.
    merchant_id : str
        Configured original merchant, never uploaded owner or entitlement metadata.
    writes_enabled : bool
        Current explicit admission for new independent Studio project writes.

    Returns
    -------
    StudioRevision
        Independent project revision or exact original same-file/key replay.

    Raises
    ------
    ValueError
        Complete bytes, issuer, project, metadata or current reference access differ.
    Exception
        Original account fence, private custody, authority, deadline or write owner refuses.
        No project is saved before file, rights and caller-lifetime verification.
    """
    archive = read_experience_archive(source, identity, checkpoint=checkpoint)
    evaluate_imported_experience_safety(archive.portable, archive.receipt, archive.rights)
    verify_archive_pcm_sha256(source, archive, checkpoint=checkpoint)
    verify_experience_rights(
        archive.rights, owner, db, merchant_id=merchant_id, now=datetime.now(UTC)
    )
    stores.jobs.assert_account_open(owner)
    checkpoint()
    create = CreateExperienceProject(
        idempotency_key=key, content=archive.portable.content(), bundle_sha256=digest
    )
    return StudioStore(db, writes_enabled=writes_enabled).create(owner, create)
