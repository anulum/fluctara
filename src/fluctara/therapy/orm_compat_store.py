# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Therapy Compat Store
"""Persistent, sealed store for the ``/api/v3/therapy`` compat surface.

The AI-therapy compat routes previously kept every therapy session and
user profile in two process-local dictionaries, so a restart wiped the
conversations, crisis levels, mood logs and assessment scores — and those
mental-health records lived in plaintext in memory. This store moves that state
into the shared :class:`~fluctara.db.models.GenericStore` table and seals the
payload at rest (see :mod:`fluctara.db.field_seal`), so the protected health
information survives a restart and is encrypted on disk when a PHI key is
configured.

Two logical entity types are persisted:

``session``
    One row per therapy session, keyed by the session id and *owned* by the
    account that started it (the ``GenericStore.user_id`` column). A non-owner
    read folds to the same ``None`` a missing id returns, so a session id cannot
    be probed and the conversation stays confidential to its owner.

``profile``
    One row per user, keyed by *and* owned by that user id. A profile is private
    to its user; because the id and the owner are the same token subject, a
    caller only ever reaches their own profile.

PHI mutations also append an :class:`~fluctara.db.models.AuditEntry` recording
*that* the write happened — never the content — so the audit trail carries no
plaintext PHI. When no database session is bound (the ``db=None`` fallback used
by tests and CLI) the mixin keeps plain dicts and the audit write is skipped.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry
from fluctara.db.persistent import PersistentEngineMixin

# A generous ceiling for the global status aggregate. ``get_therapy_status``
# reports the process-wide active-session count; because a sealed row cannot be
# filtered in SQL on its JSON payload, the count is computed by unsealing and
# scanning the session rows. This bound keeps that scan finite; a compat stub is
# never expected to hold anywhere near this many live sessions.
_STATUS_SCAN_LIMIT = 100_000


class ORMTherapyCompatStore(PersistentEngineMixin):
    """Sealed, owner-scoped persistence for therapy sessions and profiles.

    Distinct ``_engine_name`` from the native :class:`ORMTherapySessionStore`
    (``"therapy"``) so the two stores never collide on the shared table, and
    ``_seal_at_rest`` is enabled because both entity types carry PHI.
    """

    _engine_name = "therapy_compat"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Select the database session for therapy records."""
        self._init_persistent(db)

    # -- sessions -------------------------------------------------------------

    def get_owned_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        """Return the caller's own session, or ``None`` (foreign == missing)."""
        return self._load_owned("session", session_id, user_id)

    def save_session(self, session: dict[str, Any]) -> None:
        """Persist ``session`` under its own id, owned by its ``user_id``."""
        self._store("session", session["id"], session, user_id=session["user_id"])

    def count_active_sessions(self) -> int:
        """Count sessions still open (``ended_at`` is ``None``) across all users.

        Mirrors the original global ``active_sessions`` gauge. Sealed rows cannot
        be filtered in SQL on the JSON payload, so this unseals and scans up to
        :data:`_STATUS_SCAN_LIMIT` session rows — acceptable for a status
        aggregate on a compat stub.
        """
        sessions = self._list_entities("session", limit=_STATUS_SCAN_LIMIT)
        return sum(1 for s in sessions if s["ended_at"] is None)

    # -- profiles -------------------------------------------------------------

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        """Return the user's own profile, or ``None`` if none exists yet.

        The profile is keyed by ``user_id``, so loading by the token subject is
        inherently owner-scoped — a caller can only ever reach their own row.
        """
        return self._load("profile", user_id)

    def save_profile(self, profile: dict[str, Any]) -> None:
        """Persist ``profile`` under its ``user_id``, owned by that same id."""
        self._store("profile", profile["user_id"], profile, user_id=profile["user_id"])

    def count_profiles(self) -> int:
        """Count stored profiles across all users (global status gauge)."""
        return self._count_entities("profile")

    # -- audit ----------------------------------------------------------------

    def record_audit(
        self,
        action: str,
        user_id: str,
        resource_type: str,
        resource_id: str,
    ) -> None:
        """Append a PHI-write audit entry (metadata only, never content).

        No-op on the ``db=None`` in-memory fallback. The entry records the action
        and the resource identifiers so an access review can reconstruct *who
        touched what and when* without the audit log ever holding plaintext PHI.
        For therapy sessions the resource type supplies the namespace. Keep
        all twelve random digits without the fixed ``sess_`` prefix so the
        identifier fits the sixteen-character audit column on PostgreSQL.
        """
        if self._db is None:
            return
        if resource_type == "therapy_session":
            resource_id = resource_id.removeprefix("sess_")
        entry = AuditEntry(
            action=action,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
        self._db.add(entry)
        self._commit()
