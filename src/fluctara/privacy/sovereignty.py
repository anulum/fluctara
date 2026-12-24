# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — User sovereignty projection
"""Owner-visible profile, context, lineage, and deletion-boundary projections."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from fluctara.context.policy import context_policy
from fluctara.context.store import ContextNotFoundError, ContextProfileStore
from fluctara.db.models import PersonalDataFieldTombstoneRecord
from fluctara.profiles.policy import field_policies
from fluctara.profiles.store import BodyProfileStore, ProfileNotFoundError

SOVEREIGNTY_SCHEMA_VERSION = "fluctara.user-sovereignty.v1"


def _profile_field(field: Any) -> dict[str, Any]:
    """Include the profile field’s permitted values, category and freshness limit in hours."""
    policy = field_policies()[str(field.field_id)]
    return {
        **field.model_dump(mode="json"),
        "category": policy.category,
        "explanation": policy.explanation,
        "minimisation": policy.minimisation,
        "allowed_values": list(policy.allowed_values),
        "max_freshness_hours": policy.max_freshness_hours,
    }


def _context_field(field: Any) -> dict[str, Any]:
    """Explain how long a context value stays usable and whether readiness requires it."""
    policy = context_policy(str(field.field_id))
    return {
        **field.model_dump(mode="json"),
        "explanation": (
            f"Short-lived {policy.path} input used only for {policy.purpose_id}; "
            f"maximum freshness is {policy.max_freshness_minutes} minutes."
        ),
        "required_for_readiness": policy.required_for_readiness,
    }


def personal_profile_export(db: Session, owner_id: str) -> dict[str, Any]:
    """Export decrypted owner profile/context values with field explanations."""
    profile: dict[str, Any] | None = None
    try:
        revisions = BodyProfileStore(db).revisions(owner_id)
        profile = {
            "profile_id": revisions[-1].profile_id,
            "current_revision": revisions[-1].revision,
            "revisions": [
                {
                    **revision.model_dump(mode="json", exclude={"fields"}),
                    "fields": [_profile_field(field) for field in revision.fields],
                }
                for revision in revisions
            ],
        }
    except ProfileNotFoundError:
        pass

    context: dict[str, Any] | None = None
    try:
        store = ContextProfileStore(db)
        events = store.events(owner_id)
        snapshot = store.snapshot(owner_id)
        context = {
            "context_id": snapshot.context_id,
            "current_revision": snapshot.revision,
            "events": [
                {
                    **event.model_dump(mode="json", exclude={"fields"}),
                    "fields": [_context_field(field) for field in event.fields],
                }
                for event in events
            ],
            "snapshot": {
                **snapshot.model_dump(mode="json", exclude={"fields"}),
                "fields": [_context_field(field) for field in snapshot.fields],
            },
        }
    except ContextNotFoundError:
        pass

    tombstones = (
        db.query(PersonalDataFieldTombstoneRecord)
        .filter(PersonalDataFieldTombstoneRecord.owner_id == owner_id)
        .order_by(PersonalDataFieldTombstoneRecord.created_at)
        .all()
    )
    return {
        "schema_version": SOVEREIGNTY_SCHEMA_VERSION,
        "body_and_sensory_profile": profile,
        "context_profile": context,
        "field_deletion_tombstones": [
            {
                "tombstone_id": row.tombstone_id,
                "domain": row.domain,
                "field_ids": json.loads(row.field_ids_json),
                "redacted_records": row.redacted_records,
                "previous_revision": row.previous_revision,
                "resulting_revision": row.resulting_revision,
                "prior_digest": row.prior_digest,
                "resulting_digest": row.resulting_digest,
                "created_at": row.created_at.isoformat(),
            }
            for row in tombstones
        ],
        "derived_data_lineage": derived_data_lineage(profile, context),
        "deletion_boundaries": deletion_boundaries(),
    }


def derived_data_lineage(
    profile: dict[str, Any] | None,
    context: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Describe known downstream effects without implying hidden persisted data."""
    return [
        {
            "consumer": "personal_constraint_compiler",
            "sources": [
                {
                    "domain": "body_and_sensory_profile",
                    "revision": profile["current_revision"] if profile else None,
                },
                {
                    "domain": "context_profile",
                    "revision": context["current_revision"] if context else None,
                },
            ],
            "persistence": "compiler_result_not_persisted_by_this_service",
            "reset_consequence": (
                "Any correction or selective deletion advances the owning revision. "
                "Requests carrying an earlier revision fail and must be compiled again."
            ),
            "external_copy_boundary": (
                "Previously downloaded or delivered packages are not remotely retracted."
            ),
        }
    ]


def deletion_boundaries() -> list[dict[str, str]]:
    """Return explicit active-store, retention, backup, and external-copy limits."""
    return [
        {
            "surface": "active_primary_stores",
            "effect": "Receipt components report completed, retained, delayed, or failed work.",
        },
        {
            "surface": "legally_or_operationally_required_records",
            "effect": (
                "Only a coded, reviewable hold may retain a component; its receipt names the "
                "reason code and next review without exposing the retained value."
            ),
        },
        {
            "surface": "backups",
            "effect": (
                "Backups are not rewritten in place. An erasure tombstone blocks restored data "
                "from silently returning and remains pending until authorised reconciliation or "
                "backup expiry."
            ),
        },
        {
            "surface": "downloaded_or_external_copies",
            "effect": (
                "A local receipt cannot erase copies already downloaded by the user or held by "
                "an external processor; those require their own deletion or expiry evidence."
            ),
        },
    ]


def render_human_export(payload: dict[str, Any], receipt: dict[str, Any]) -> str:
    """Render a stable plain-text export without weakening the JSON evidence."""
    lines = [
        "FLUCTARA PERSONAL DATA EXPORT",
        "",
        "This file is a human-readable rendering of the digest-bound machine export.",
        "The value-free rights receipt below remains authoritative.",
        "",
        "RIGHTS RECEIPT (VALUE-FREE)",
        "---------------------------",
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True),
        "",
        "EXPORTED COMPONENTS",
        "-------------------",
        "",
    ]
    for component_id in sorted(payload):
        lines.extend(
            [
                component_id,
                "-" * len(component_id),
                json.dumps(payload[component_id], ensure_ascii=False, indent=2, sort_keys=True),
                "",
            ]
        )
    return "\n".join(lines)


__all__ = [
    "SOVEREIGNTY_SCHEMA_VERSION",
    "deletion_boundaries",
    "derived_data_lineage",
    "personal_profile_export",
    "render_human_export",
]
