# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Models
"""Data models for the autonomous session orchestrator."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class SessionState(StrEnum):
    IDLE = "idle"
    BASELINE = "baseline"
    ADAPTING = "adapting"
    ENTRAINING = "entraining"
    COOLDOWN = "cooldown"
    COMPLETE = "complete"


class SessionGoal(StrEnum):
    FOCUS = "focus"
    RELAX = "relax"
    SLEEP = "sleep"
    MEDITATE = "meditate"
    CUSTOM = "custom"


class StartSessionRequest(BaseModel):
    goal: SessionGoal = SessionGoal.RELAX
    protocol_id: str | None = None
    device_type: str = "synthetic_eeg"
    baseline_duration_s: float = Field(default=30.0, gt=0)
    target_duration_s: float = Field(default=600.0, gt=0)
    cooldown_s: float = Field(default=30.0, gt=0)
