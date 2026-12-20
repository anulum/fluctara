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

from pydantic import BaseModel, Field, field_validator


class SessionState(StrEnum):
    """Phase of an orchestrated session, from idle through cooldown to complete."""

    IDLE = "idle"
    BASELINE = "baseline"
    ADAPTING = "adapting"
    ENTRAINING = "entraining"
    COOLDOWN = "cooldown"
    COMPLETE = "complete"


class SessionGoal(StrEnum):
    """What a session aims for; it selects the protocol when none is given."""

    FOCUS = "focus"
    RELAX = "relax"
    SLEEP = "sleep"
    MEDITATE = "meditate"
    CUSTOM = "custom"


def known_device_type(value: str) -> str:
    """Return ``value`` when it names a catalogue device type.

    Parameters
    ----------
    value : str
        Input value to validate or record.

    Returns
    -------
    str
        Recognised device type.

    Raises
    ------
    ValueError
        If the catalogue lists no device type with this identifier.
    """
    from fluctara.devices.catalog import DeviceType

    try:
        DeviceType(value)
    except ValueError:
        raise ValueError(f"Unknown device type: {value}") from None
    return value


class StartSessionRequest(BaseModel):
    """Goal or protocol, catalogue device type and phase durations of one orchestrated session."""

    goal: SessionGoal = SessionGoal.RELAX
    protocol_id: str | None = None
    device_type: str = "synthetic_eeg"
    baseline_duration_s: float = Field(default=30.0, gt=0)
    target_duration_s: float = Field(default=600.0, gt=0)
    cooldown_s: float = Field(default=30.0, gt=0)

    @field_validator("device_type")
    @classmethod
    def _device_type_in_catalogue(cls, value: str) -> str:
        return known_device_type(value)
