# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile Io Store
"""The caller's stored portable profile: the document profile imports merge into.

:class:`PortableProfileStore` keeps one ``profile`` entity per account in the ``profile_io``
engine of the GenericStore. The account id is both the entity id and the owner column, so
reads go through the owner-scoped lookup, and the privacy rights adapter, which exports and
erases every GenericStore row of a subject, covers it with no hook of its own. An import
merges under the per-key lock, so two concurrent imports both survive.

:func:`import_document` is the import both profile routers share; :func:`forget_biometric_baseline`
is the ``PUR-BIOMETRIC`` withdrawal hook listed in
:data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.platform.profile_io import (
    ExportFormat,
    ImportMode,
    merge_profile,
    parse_profile_document,
)

BIOMETRIC_SECTION = "biometric_baseline"
"""The section that holds body readings, so storing it needs ``PUR-BIOMETRIC``."""


class PortableProfileStore(PersistentEngineMixin):
    """Owner-scoped storage of each account's portable profile document."""

    _engine_name = "profile_io"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Select the session used to store portable profile documents."""
        self._init_persistent(db)

    def load(self, user_id: str) -> dict[str, Any]:
        """Return the account's stored profile, ``{}`` before its first import."""
        return self._load_owned("profile", user_id, user_id) or {}

    def apply_import(
        self, user_id: str, sections: Mapping[str, Any], mode: ImportMode
    ) -> dict[str, Any]:
        """Atomically store the merge of ``sections`` into the profile and return it."""
        stored = self._mutate(
            "profile",
            user_id,
            lambda current: merge_profile(current, sections, mode),
            user_id=user_id,
            create_default=dict,
        )
        return stored or {}

    def clear(self, user_id: str) -> bool:
        """Delete the account's stored profile; ``False`` when there was none."""
        return self._delete_owned("profile", user_id, user_id)

    def forget_section(self, user_id: str, section: str) -> int:
        """Drop one section of the stored profile; 1 when it was there, else 0."""

        def _drop(current: dict[str, Any]) -> dict[str, Any] | None:
            if section not in current:
                return None
            del current[section]
            return current

        return int(self._mutate("profile", user_id, _drop, user_id=user_id) is not None)


def import_document(
    store: PortableProfileStore,
    user_id: str,
    data: str,
    fmt: str,
    mode: str,
    require_biometric_choice: Callable[[str], None],
) -> dict[str, Any]:
    """Merge a profile document into the caller's stored profile and answer with both.

    The caller checks ``PUR-PERSONALISE`` first. A document that cannot be read stores
    nothing and answers ``success: false`` with the reason and the unchanged profile. A
    document holding :data:`BIOMETRIC_SECTION` calls ``require_biometric_choice`` before
    anything is stored, so a refusal stores nothing either. A merge of a document with no
    known section changes nothing and writes nothing.
    """
    import_mode = ImportMode(mode)
    parsed = parse_profile_document(data, ExportFormat(fmt))
    if isinstance(parsed, str):
        return {
            "success": False,
            "mode": import_mode.value,
            "sections_imported": [],
            "warnings": [parsed],
            "profile": store.load(user_id),
        }
    if BIOMETRIC_SECTION in parsed.sections:
        require_biometric_choice(user_id)
    if import_mode == ImportMode.MERGE and not parsed.sections:
        profile = store.load(user_id)
    else:
        profile = store.apply_import(user_id, parsed.sections, import_mode)
    return {
        "success": True,
        "mode": import_mode.value,
        "sections_imported": list(parsed.sections),
        "warnings": parsed.warnings,
        "profile": profile,
    }


def forget_biometric_baseline(user_id: str, db: Session) -> int:
    """Drop the stored portable profile's ``biometric_baseline``; 1 when one was removed."""
    return PortableProfileStore(db).forget_section(user_id, BIOMETRIC_SECTION)


__all__ = [
    "BIOMETRIC_SECTION",
    "PortableProfileStore",
    "forget_biometric_baseline",
    "import_document",
]
