# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Existing authority checks for portable metadata companions
"""Revalidate source and purchase references without copying paid bytes or secrets."""

import hashlib
import hmac
import json
from datetime import datetime

from pydantic import TypeAdapter
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from fluctara.commerce.purchase_policy import purchase_access_ends
from fluctara.contracts.commerce import Entitlement, EntitlementState
from fluctara.contracts.experience_bundle import (
    ExperiencePurchaseReference,
    ExperiencePurchaseSelection,
    ExperienceReference,
    ExperienceReferenceSelection,
    ExperienceRights,
    ExperienceWorkspaceReference,
)
from fluctara.contracts.programme_catalogue import ProgrammeAsset
from fluctara.contracts.purchase_access import ContractVersion, PurchaseAccessState, PurchaseAsset
from fluctara.db.orm.commerce import (
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    CommercePurchaseAssetRecord,
)
from fluctara.db.orm.programmes import ProgrammeAssetRecord
from fluctara.workspaces.references import (
    ReferenceConflictError,
    ReferenceNotFoundError,
    ReferenceWithdrawnError,
    discover_reference,
    resolve_reference,
)


class ExperienceRightsUnavailable(RuntimeError):
    """Original reference custody or merchant configuration cannot be verified."""


def _purchase_reference(
    selection: ExperiencePurchaseSelection,
    owner_id: str,
    db: Session,
    merchant_id: str,
    now: datetime,
) -> ExperiencePurchaseReference:
    """Project only an account-claimed original purchase's safe retained metadata."""
    if not merchant_id:
        raise ExperienceRightsUnavailable("Purchase reference verification is unavailable")
    purchase = db.execute(
        select(
            CommercePurchaseAccessRecord.order_id,
            CommercePurchaseAccessRecord.state,
            CommercePurchaseAccessRecord.activated_at,
            CommercePurchaseAccessRecord.consent_json,
            CommercePurchaseAccessRecord.consent_sha256,
            CommerceEntitlementRecord.snapshot_json,
        )
        .join(
            CommerceEntitlementRecord,
            (CommerceEntitlementRecord.merchant_id == CommercePurchaseAccessRecord.merchant_id)
            & (CommerceEntitlementRecord.order_id == CommercePurchaseAccessRecord.order_id),
        )
        .where(
            CommercePurchaseAccessRecord.merchant_id == merchant_id,
            CommercePurchaseAccessRecord.purchase_id == selection.purchase_id,
            CommerceEntitlementRecord.subject_user_id == owner_id,
        )
    ).one_or_none()
    if purchase is None:
        raise ReferenceNotFoundError("Experience purchase reference not found")
    member = db.execute(
        select(CommercePurchaseAssetRecord.asset_sha256, ProgrammeAssetRecord.asset_json)
        .outerjoin(
            ProgrammeAssetRecord,
            (ProgrammeAssetRecord.owner_id == CommercePurchaseAssetRecord.merchant_id)
            & (ProgrammeAssetRecord.asset_id == CommercePurchaseAssetRecord.asset_id),
        )
        .where(
            CommercePurchaseAssetRecord.merchant_id == merchant_id,
            CommercePurchaseAssetRecord.purchase_id == selection.purchase_id,
            CommercePurchaseAssetRecord.asset_id == selection.asset_id,
        )
    ).one_or_none()
    if member is None:
        raise ReferenceNotFoundError("Experience purchase asset reference not found")
    if purchase.state != PurchaseAccessState.ACTIVE:
        raise ReferenceWithdrawnError("Experience purchase access is no longer active")
    try:
        entitlement = Entitlement.model_validate_json(purchase.snapshot_json)
        if entitlement.subject_user_id != owner_id or entitlement.order_id != purchase.order_id:
            raise ValueError("Purchase entitlement identity differs")
        if entitlement.state != EntitlementState.ACTIVE:
            raise ReferenceWithdrawnError("Experience purchase entitlement is no longer active")
        if purchase.activated_at is None:
            raise ValueError("Purchase activation is unavailable")
        expires_at = purchase_access_ends(purchase.activated_at)
        if expires_at <= now:
            raise ReferenceWithdrawnError("Experience purchase reference access has expired")
        if not hmac.compare_digest(
            hashlib.sha256(purchase.consent_json.encode()).hexdigest(), purchase.consent_sha256
        ):
            raise ValueError("Purchase consent digest differs")
        consent = json.loads(purchase.consent_json)
        if not isinstance(consent, dict):
            raise ValueError("Purchase consent is not a record")
        licence = TypeAdapter(ContractVersion).validate_python(
            consent.get("media_licence_version"), strict=True
        )
        asset = ProgrammeAsset.model_validate_json(member.asset_json)
        if (
            asset.asset_id != selection.asset_id
            or asset.artifact_sha256 != member.asset_sha256
            or asset.programme_id != entitlement.programme_id
            or asset.version != entitlement.programme_version
        ):
            raise ValueError("Purchased asset identity differs")
        return ExperiencePurchaseReference(
            purchase_id=selection.purchase_id,
            asset=PurchaseAsset(
                asset_id=asset.asset_id,
                artifact_sha256=asset.artifact_sha256,
                byte_length=asset.byte_length,
                media_type=asset.media_type,
            ),
            media_licence_version=licence,
            expires_at=expires_at,
        )
    except ReferenceWithdrawnError:
        raise
    except (ValueError, TypeError) as exc:
        raise ExperienceRightsUnavailable("Purchase reference metadata cannot be verified") from exc


def resolve_experience_references(
    selections: tuple[ExperienceReferenceSelection, ...],
    owner_id: str,
    db: Session,
    *,
    merchant_id: str,
    now: datetime,
) -> tuple[ExperienceReference, ...]:
    """Resolve selected metadata companions through current original authorities.

    Caller supplies authenticated owner, server-selected merchant and an absolute
    current time. No paid bytes, bearer values, email or execution grant is read.
    Missing/foreign, changed and withdrawn references retain the original domain
    refusals; corrupt purchase metadata raises ExperienceRightsUnavailable.
    """
    resolved: list[ExperienceReference] = []
    for item in selections:
        if isinstance(item, ExperienceWorkspaceReference):
            resolve_reference(item.reference, owner_id, db)
            resolved.append(item)
        else:
            resolved.append(_purchase_reference(item, owner_id, db, merchant_id, now))
    return tuple(resolved)


def verify_experience_rights(
    rights: ExperienceRights,
    owner_id: str,
    db: Session,
    *,
    merchant_id: str,
    now: datetime,
) -> None:
    """Refuse stale or changed signed snapshots before any new project is saved.

    Independent original bundles have no attached authority to revalidate. A
    dependent offline snapshot never substitutes for current permission here.
    Existing downloaded purchased files are not deleted or conditioned on a
    subscription by this readonly check.
    """
    for item in rights.references:
        if isinstance(item, ExperienceWorkspaceReference):
            resolve_reference(item.reference, owner_id, db)
        else:
            if item.expires_at <= now:
                raise ReferenceWithdrawnError("Experience purchase reference access has expired")
            actual = _purchase_reference(
                ExperiencePurchaseSelection(
                    purchase_id=item.purchase_id, asset_id=item.asset.asset_id
                ),
                owner_id,
                db,
                merchant_id,
                now,
            )
            if actual != item:
                raise ReferenceConflictError("Experience purchase reference metadata changed")


def experience_reference_options(
    owner_id: str,
    db: Session,
    *,
    merchant_id: str,
    now: datetime,
    cursor: tuple[str, str] | None = None,
) -> tuple[tuple[ExperienceReference, ...], tuple[str, str] | None]:
    """List active source companions and one bounded page of account-claimed purchases.

    The first page includes the seven current original procedural source versions.
    Each purchase snapshot is freshly resolved by its original authority; expired
    or revoked members are not offered. Pagination advances over retained purchase
    identities, never account email, access tokens, paid bytes or a second store.
    """
    from fluctara.audio.soundscape_library import list_soundscape_sources
    from fluctara.contracts.workspace_reference import Identifier

    choices: list[ExperienceReference] = []
    if cursor is None:
        for source in list_soundscape_sources():
            source_id = TypeAdapter(Identifier).validate_python(source["source_id"], strict=True)
            version = TypeAdapter(Identifier).validate_python(source["version"], strict=True)
            inspection = discover_reference("soundscape", source_id, version, owner_id, db)
            choices.append(ExperienceWorkspaceReference(reference=inspection.reference))
    if not merchant_id:
        return tuple(choices), None
    query = (
        select(CommercePurchaseAccessRecord.purchase_id, CommercePurchaseAssetRecord.asset_id)
        .join(
            CommerceEntitlementRecord,
            (CommerceEntitlementRecord.merchant_id == CommercePurchaseAccessRecord.merchant_id)
            & (CommerceEntitlementRecord.order_id == CommercePurchaseAccessRecord.order_id),
        )
        .join(
            CommercePurchaseAssetRecord,
            (CommercePurchaseAssetRecord.merchant_id == CommercePurchaseAccessRecord.merchant_id)
            & (CommercePurchaseAssetRecord.purchase_id == CommercePurchaseAccessRecord.purchase_id),
        )
        .where(
            CommercePurchaseAccessRecord.merchant_id == merchant_id,
            CommerceEntitlementRecord.subject_user_id == owner_id,
        )
    )
    if cursor is not None:
        query = query.where(
            or_(
                CommercePurchaseAccessRecord.purchase_id > cursor[0],
                and_(
                    CommercePurchaseAccessRecord.purchase_id == cursor[0],
                    CommercePurchaseAssetRecord.asset_id > cursor[1],
                ),
            )
        )
    rows = db.execute(
        query.order_by(
            CommercePurchaseAccessRecord.purchase_id, CommercePurchaseAssetRecord.asset_id
        ).limit(33)
    ).all()
    for row in rows[:32]:
        try:
            choices.append(
                _purchase_reference(
                    ExperiencePurchaseSelection(purchase_id=row.purchase_id, asset_id=row.asset_id),
                    owner_id,
                    db,
                    merchant_id,
                    now,
                )
            )
        except ReferenceWithdrawnError:
            continue
    next_cursor = (rows[31].purchase_id, rows[31].asset_id) if len(rows) > 32 else None
    return tuple(choices), next_cursor
