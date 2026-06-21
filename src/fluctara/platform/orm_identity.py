# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM identity bridge
"""Anchor auth-store users in the ORM database.

Credentials live in a separate store (``auth.db``); the ORM database keeps a
matching ``users`` row so per-user resources (presets, sessions, profiles) can
satisfy their foreign keys. The shadow row carries the user's id, email and
display name copied from the auth store but **no password hash** — the auth
store stays the sole credential authority. The row is created on demand the
first time an authenticated user touches an ORM-backed resource.
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.db.models import User as ORMUser
from fluctara.platform.user_store_provider import get_user_store


def ensure_orm_user(db: Session, user_id: str) -> None:
    """Insert a shadow ORM ``users`` row for ``user_id`` if none exists.

    Idempotent: returns immediately when the row is already present, and
    tolerates a concurrent insert by rolling back the duplicate.
    """
    if db.get(ORMUser, user_id) is not None:
        return

    auth_user = get_user_store().get_user(user_id)
    email = auth_user.email if auth_user else f"{user_id}@users.fluctara.local"
    display_name = auth_user.display_name if auth_user else user_id

    db.add(ORMUser(id=user_id, email=email, display_name=display_name, password_hash=""))
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request already created the row — adopt it.
        db.rollback()
