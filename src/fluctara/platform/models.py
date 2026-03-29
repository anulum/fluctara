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
    id: str
    email: str
    display_name: str
    created_at: str
    preferences: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class UserSession:
    token: str
    user_id: str
    created_at: str
    expires_at: str
