# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Unsubscribe Links
"""Public optional-mail unsubscribe link orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from fluctara.mail.preferences import MailPreferenceService, OptionalMailPurpose
from fluctara.mail.sqlite_store import (
    DEFAULT_MAIL_UNSUBSCRIBE_TOKEN_TTL_SECONDS,
    IssuedMailUnsubscribeToken,
    SQLiteMailStore,
)


@dataclass(frozen=True)
class PublicMailUnsubscribeResult:
    """Result of consuming a public optional-mail unsubscribe token."""

    purpose: OptionalMailPurpose
    preferences: dict[str, Any]


class MailUnsubscribeLinkService:
    """Issue and consume public unsubscribe links using hash-only mail tokens."""

    def __init__(self, store: SQLiteMailStore) -> None:
        """Use the mail store to issue and redeem unsubscribe tokens."""
        self._store = store

    def issue_token(
        self,
        *,
        user_id: str,
        email: str,
        purpose: OptionalMailPurpose,
        ttl_seconds: int | None = None,
        expires_at: datetime | None = None,
        source_outbox_id: str | None = None,
    ) -> IssuedMailUnsubscribeToken:
        """Issue a raw unsubscribe token for one optional mail footer."""
        return self._store.issue_unsubscribe_token(
            user_id=user_id,
            email=email,
            purpose=purpose,
            ttl_seconds=ttl_seconds or DEFAULT_MAIL_UNSUBSCRIBE_TOKEN_TTL_SECONDS,
            expires_at=expires_at,
            source_outbox_id=source_outbox_id,
        )

    def consume_token(self, raw_token: str) -> PublicMailUnsubscribeResult | None:
        """Consume a public token and persist the optional-mail withdrawal."""
        consumed = self._store.consume_unsubscribe_token(raw_token)
        if consumed is None:
            return None
        purpose = cast(OptionalMailPurpose, consumed.purpose)
        preferences = MailPreferenceService(self._store).unsubscribe(
            user_id=consumed.user_id,
            email=consumed.email,
            purpose=purpose,
            source="public_unsubscribe_link",
        )
        return PublicMailUnsubscribeResult(purpose=purpose, preferences=preferences)


__all__ = ["MailUnsubscribeLinkService", "PublicMailUnsubscribeResult"]
