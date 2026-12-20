# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability policy activation metadata
"""Select a reversible current-rights rollout without rewriting acquired rights."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from fluctara.platform.capability_policy import POLICY_VERSION

BASELINE_VERSION: Literal["legacy-rights.v1"] = "legacy-rights.v1"


@dataclass(frozen=True)
class CapabilityRollout:
    """Selected policy and unchanged rights baseline for this migration.

    Attributes
    ----------
    policy_version : str
        Active decision version, selected by server settings and effective time.
    rights_version : Literal['legacy-rights.v1']
        Grandfathered economic baseline; unchanged for all existing users.
    mode : Literal['baseline', 'current']
        Explicit baseline rollback or current-policy activation setting.
    effective_at : str | None
        Aware UTC activation boundary; absent for an unscheduled baseline.
    """

    policy_version: str
    rights_version: Literal["legacy-rights.v1"]
    mode: Literal["baseline", "current"]
    effective_at: str | None


def resolve_rollout(settings: Mapping[str, str], now: datetime) -> CapabilityRollout:
    """Validate explicit server activation and reversible baseline selection.

    Parameters
    ----------
    settings : Mapping[str, str]
        Server environment. Current mode requires an aware ISO effective time.
    now : datetime
        Aware server clock; never a caller-supplied query value.

    Returns
    -------
    CapabilityRollout
        Baseline until activation, or after rollback. Both versions preserve
        existing economic rights; this metadata grants no new purchase access.

    Raises
    ------
    ValueError
        Unknown mode, invalid or missing activation time, or naive server clock.
    """
    if now.utcoffset() is None:
        raise ValueError("Capability policy requires an aware server clock")
    mode = settings.get("FLUCTARA_CAPABILITY_POLICY_MODE", "baseline")
    if mode not in ("baseline", "current"):
        raise ValueError("Unknown capability policy mode")
    raw = settings.get("FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT")
    if raw is None:
        if mode == "current":
            raise ValueError("Current capability policy requires an effective time")
        return CapabilityRollout(BASELINE_VERSION, BASELINE_VERSION, "baseline", None)
    effective = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if effective.utcoffset() is None:
        raise ValueError("Capability effective time must include a UTC offset")
    version = POLICY_VERSION if mode == "current" and now >= effective else BASELINE_VERSION
    return CapabilityRollout(
        version,
        BASELINE_VERSION,
        "current" if mode == "current" else "baseline",
        effective.astimezone(UTC).isoformat(),
    )
