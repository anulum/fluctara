# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test mail unsubscribe
"""Tests for authenticated optional-mail unsubscribe decisions."""

from __future__ import annotations

from pathlib import Path

from fluctara.mail.preferences import MailPreferenceService, MailPreferenceUpdate
from fluctara.mail.sqlite_store import SQLiteMailStore


def test_authenticated_unsubscribe_withdraws_consent_and_adds_suppression(
    tmp_path: Path,
) -> None:
    """Optional-mail unsubscribe updates real preferences, consent, and suppression state."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailPreferenceService(store)
    service.update_preferences(
        user_id="user-1",
        email="User@Example.Test",
        update=MailPreferenceUpdate(marketing_enabled=True),
    )

    result = service.unsubscribe(
        user_id="user-1",
        email="User@Example.Test",
        purpose="marketing",
        source="authenticated_unsubscribe",
    )

    assert result["marketing_enabled"] is False
    assert result["digest_enabled"] is False
    assert result["research_enabled"] is False
    assert result["consents"] == {
        "digest": False,
        "research": False,
        "marketing": False,
    }
    assert not store.has_consent(
        user_id="user-1",
        email="user@example.test",
        purpose="marketing",
    )
    assert store.is_suppressed(email="user@example.test", scope="marketing")
    store.close()


def test_authenticated_unsubscribe_is_idempotent_for_already_disabled_purpose(
    tmp_path: Path,
) -> None:
    """Repeated optional-mail unsubscribe keeps the preference disabled and suppressed."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailPreferenceService(store)

    first = service.unsubscribe(
        user_id="user-1",
        email="User@Example.Test",
        purpose="digest",
        source="authenticated_unsubscribe",
    )
    second = service.unsubscribe(
        user_id="user-1",
        email="User@Example.Test",
        purpose="digest",
        source="authenticated_unsubscribe",
    )

    assert first["digest_enabled"] is False
    assert second["digest_enabled"] is False
    assert second["consents"]["digest"] is False
    assert store.is_suppressed(email="user@example.test", scope="digest")
    store.close()
