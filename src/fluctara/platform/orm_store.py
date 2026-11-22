# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orm Store
"""ORM-backed user store — replaces raw SQLite with SQLAlchemy User model."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import Profile as ProfileORM
from fluctara.db.models import User as UserORM
from fluctara.platform.email_identity import normalise_email
from fluctara.platform.models import User
from fluctara.platform.store import _verify_hash, hash_password


def _orm_to_user(row: UserORM) -> User:
    return User(
        id=row.id,
        email=row.email,
        display_name=row.display_name,
        created_at=row.created_at.isoformat() if row.created_at else "",
        preferences=dict(row.profile.preferences or {}) if row.profile else {},
    )


class ORMUserStore:
    """Drop-in replacement for UserStore backed by SQLAlchemy."""

    def __init__(self, db: Session):
        """Use the request's ``db`` session."""
        self._db = db

    def create_user(self, email: str, display_name: str, password: str) -> User:
        """Create a user with a PBKDF2 password hash under the normalised email.

        Any failed commit is rolled back and raised as ``ValueError`` naming the email as taken.
        """
        email = normalise_email(email)
        pw_hash = hash_password(password)
        user = UserORM(email=email, display_name=display_name, password_hash=pw_hash)
        self._db.add(user)
        try:
            self._db.commit()
        except Exception as exc:
            self._db.rollback()
            raise ValueError(f"Email already exists: {email}") from exc
        self._db.refresh(user)
        return _orm_to_user(user)

    def get_user(self, user_id: str) -> User | None:
        """Return the user with ``user_id``, or ``None``."""
        row = self._db.get(UserORM, user_id)
        return _orm_to_user(row) if row else None

    def get_by_email(self, email: str) -> User | None:
        """Return the user with the normalised ``email``, or ``None``."""
        row = self._db.query(UserORM).filter(UserORM.email == normalise_email(email)).first()
        return _orm_to_user(row) if row else None

    def verify_password(self, email: str, password: str) -> User | None:
        """Return the user when ``password`` matches.

        ``None`` for an unknown email or a wrong password; an unknown email returns without hashing.
        """
        row = self._db.query(UserORM).filter(UserORM.email == normalise_email(email)).first()
        if row is None:
            return None
        if not _verify_hash(password, row.password_hash):
            return None
        return _orm_to_user(row)

    def update_preferences(self, user_id: str, prefs: dict[str, Any]) -> User | None:
        """Merge ``prefs`` into the user's preferences; ``None`` for an unknown user."""
        row = self._db.get(UserORM, user_id)
        if row is None:
            return None
        profile = row.profile
        if profile is None:
            profile = ProfileORM(user_id=row.id)
            self._db.add(profile)
        # Merge into existing prefs; reassign a new dict so SQLAlchemy marks the
        # JSON column dirty (in-place mutation is not tracked).
        merged = dict(profile.preferences or {})
        merged.update(prefs)
        profile.preferences = merged
        self._db.commit()
        self._db.refresh(row)
        return _orm_to_user(row)

    def delete_user(self, user_id: str) -> bool:
        """Delete the user row; ``False`` when there is none."""
        row = self._db.get(UserORM, user_id)
        if row is None:
            return False
        self._db.delete(row)
        self._db.commit()
        return True

    def list_users(self, limit: int = 50) -> list[User]:
        """Return up to ``limit`` users, newest first."""
        rows = self._db.query(UserORM).order_by(UserORM.created_at.desc()).limit(limit).all()
        return [_orm_to_user(r) for r in rows]
