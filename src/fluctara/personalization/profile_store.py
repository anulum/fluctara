# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile Store
"""Per-user personalisation profile and preference persistence.

:class:`UserPersonalizationStore` keeps two entity types in the
``"personalization"`` engine of the GenericStore: ``profile`` — the user's
saved personalisation fields (intent, IAF, chronotype, contraindication
flags, …) — and ``preferences``, a free-form sound/session preference mapping.
Both are keyed by the user id, which is also mirrored on the owner column, so
every read goes through the owner-scoped lookup and one account can never see
another's rows. Partial updates merge through the atomic ``_mutate`` under the
per-key lock, so two concurrent PATCHes both survive. Callers receive value
snapshots reconstructed from the store — mutate, then re-read.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


def default_profile(user_id: str) -> dict[str, Any]:
    """Return the documented wire default served before a user saves any profile."""
    return {
        "user_id": user_id,
        "intent": "relaxation",
        "experience_sessions": 0,
        "sound_sensitivity": 0.0,
    }


class UserPersonalizationStore(PersistentEngineMixin):
    """Owner-scoped profile and preference storage for authenticated users.

    The user id is both the entity id and the owner column, so a foreign row
    folds into the same absent shape a missing one produces (no existence
    oracle over other accounts). ``preferences`` is a separate entity from
    ``profile``: the profile's wire shape composes it on read, and a
    ``preferences`` mapping inside a profile update routes into the preference
    entity, keeping one source of truth for the mapping.
    """

    _engine_name = "personalization"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Persist through ``db``; without one, keep profiles in memory."""
        self._init_persistent(db)

    def load_profile(self, user_id: str) -> dict[str, Any] | None:
        """Return the stored profile fields, or ``None`` when none were ever saved."""
        stored = self._load_owned("profile", user_id, user_id)
        return dict(stored) if stored is not None else None

    def get_profile(self, user_id: str) -> dict[str, Any]:
        """Stored-or-default profile with the live preferences composed in."""
        profile = self.load_profile(user_id)
        if profile is None:
            profile = default_profile(user_id)
        profile["user_id"] = user_id
        profile["preferences"] = self.get_preferences(user_id)
        return profile

    def update_profile(self, user_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Merge ``changes`` into the stored profile; return the post-state.

        The identity binding cannot be re-pointed: a ``user_id`` key inside the
        payload is dropped — the token subject owns the row. A ``preferences``
        mapping routes into the preference entity rather than being duplicated
        on the profile.
        """
        fields = dict(changes)
        fields.pop("user_id", None)
        preferences = fields.pop("preferences", None)
        if preferences:
            self.set_preferences(user_id, preferences)

        def _merge(current: dict[str, Any]) -> dict[str, Any]:
            current.update(fields)
            return current

        self._mutate(
            "profile",
            user_id,
            _merge,
            user_id=user_id,
            create_default=lambda: default_profile(user_id),
        )
        return self.get_profile(user_id)

    def get_preferences(self, user_id: str) -> dict[str, Any]:
        """Return the stored preference mapping, or an empty one."""
        stored = self._load_owned("preferences", user_id, user_id)
        return dict(stored) if stored is not None else {}

    def set_preferences(self, user_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Merge ``changes`` into the stored preferences; return the post-state."""
        fields = dict(changes)

        def _merge(current: dict[str, Any]) -> dict[str, Any]:
            current.update(fields)
            return current

        self._mutate("preferences", user_id, _merge, user_id=user_id, create_default=dict)
        return self.get_preferences(user_id)
