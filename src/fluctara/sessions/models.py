# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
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
    baseline_duration_s: float = Field(30.0, gt=0)
    target_duration_s: float = Field(600.0, gt=0)
    cooldown_s: float = Field(30.0, gt=0)
