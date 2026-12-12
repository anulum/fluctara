# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Clinical Core Compat Store
"""Persistent, sealed store for the ``/api/v3/clinical-core`` compat surface.

The Phase 18–20 clinical-core compat routes kept research studies and their
consent records in two process-local dictionaries keyed by ``(creator, id)``, so
a restart wiped them and the consent records — participant identity, study
membership, signature metadata — lived in plaintext in memory. This store moves
that state into the shared :class:`~fluctara.db.models.GenericStore` and seals
the payload at rest (see :mod:`fluctara.db.field_seal`).

Two entity types are persisted, both owned by their creator (the
``GenericStore.user_id`` column):

``study``
    A research study registration.

``consent``
    A participant's consent record for one study, including the withdrawal flag.

Both preserve the original composite ``(user_id, study_id)`` key: because a
study id is caller-chosen, two investigators may each register their own
``STUDY001`` without colliding. The single-column ``entity_id`` therefore encodes
both parts as ``f"{user_id}:{study_id}"`` — injective because a bearer-token
subject never contains a colon, so the first colon always delimits the owner.
Ownership is additionally enforced on the ``user_id`` column, so a caller only
ever reaches rows they created.

Consent lifecycle writes (record, withdraw) append an
:class:`~fluctara.db.models.AuditEntry` — the *real* audit trail the original
module's docstring noted was missing — recording *that* the event happened,
never the consent text. The write is a no-op on the ``db=None`` in-memory
fallback used by tests and CLI.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry
from fluctara.db.persistent import PersistentEngineMixin


def _composite_id(user_id: str, study_id: str) -> str:
    """Encode the ``(user_id, study_id)`` key into one ``entity_id`` string.

    Injective because ``user_id`` (a bearer-token subject) never contains a
    colon, so the first ``:`` always delimits the owner from the study id.
    """
    return f"{user_id}:{study_id}"


class ORMClinicalCoreCompatStore(PersistentEngineMixin):
    """Sealed, owner-scoped persistence for clinical-core studies and consents.

    Unique ``_engine_name`` so it never collides with other stores on the shared
    table; ``_seal_at_rest`` is enabled because both entity types carry PHI.
    """

    _engine_name = "clinicalcore_compat"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Open a store for studies, consents and audit records.

        Parameters
        ----------
        db : Session or None, optional
            SQLAlchemy session for persistent records. Omitting it keeps
            records in memory for the lifetime of this store instance.
        """
        self._init_persistent(db)

    # -- studies --------------------------------------------------------------

    def get_study(self, user_id: str, study_id: str) -> dict[str, Any] | None:
        """Return the caller's own study, or ``None`` (foreign == missing)."""
        return self._load_owned("study", _composite_id(user_id, study_id), user_id)

    def save_study(self, user_id: str, study_id: str, data: dict[str, Any]) -> None:
        """Persist a study under its composite key, owned by ``user_id``."""
        self._store("study", _composite_id(user_id, study_id), data, user_id=user_id)

    # -- consents -------------------------------------------------------------

    def get_consent(self, user_id: str, study_id: str) -> dict[str, Any] | None:
        """Return the caller's own consent for a study, or ``None``."""
        return self._load_owned("consent", _composite_id(user_id, study_id), user_id)

    def save_consent(self, user_id: str, study_id: str, entry: dict[str, Any]) -> None:
        """Persist a consent record under its composite key, owned by ``user_id``."""
        self._store("consent", _composite_id(user_id, study_id), entry, user_id=user_id)

    # -- audit ----------------------------------------------------------------

    def record_audit(
        self,
        action: str,
        user_id: str,
        resource_type: str,
        resource_id: str,
    ) -> None:
        """Append a consent/study audit entry (metadata only, never text).

        No-op on the ``db=None`` in-memory fallback.
        """
        if self._db is None:
            return
        entry = AuditEntry(
            action=action,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
        self._db.add(entry)
        self._commit()
