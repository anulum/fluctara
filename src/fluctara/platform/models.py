# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Models
"""User and session data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class User:
    """Application account identity stored in the auth database."""

    id: str
    email: str
    display_name: str
    created_at: str
    email_verified_at: str | None = None
    preferences: dict[str, Any] = field(default_factory=dict)
    has_password: bool = True
    tenant_profile: str | None = None


@dataclass(frozen=True)
class UserSession:
    """Issued access-token session for an authenticated user."""

    token: str
    user_id: str
    created_at: str
    expires_at: str
