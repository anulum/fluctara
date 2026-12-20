# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic balanced assignment for self-tracking studies
"""Create paired A/B schedules from a frozen request, open-label or double-blind.

An open-label schedule is reproducible from the request and names each period's programme.
A double-blind schedule conceals every intervention period: its arms are drawn with
:mod:`secrets` and only their commitment enters the protocol (owner decision 2026-12-16).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime
from typing import Any

from fluctara.contracts.blinded_study import AllocationReveal, allocation_commitment
from fluctara.contracts.self_tracking_study import (
    DOUBLE_BLIND_ACTIVE_SHAM,
    OPEN_LABEL,
    ConditionCode,
    FrozenAudioPreset,
    FrozenOutcomeRegistry,
    FrozenProgramme,
    PeriodPhase,
    PeriodPlan,
    StudyCreate,
    StudyProtocol,
    study_protocol_digest,
)


def _assignment_seed(study_id: str, request: StudyCreate) -> str:
    """Fix the schedule's shape; for an open-label study, also its conditions.

    An open-label request leaves out the fields added for double-blind studies, so a request
    yields the same seed and schedule as before they existed.
    """
    dumped = request.model_dump(mode="json")
    if request.masking == OPEN_LABEL:
        for name in ("masking", "audio"):
            dumped.pop(name, None)
    payload = {
        "study_id": study_id,
        "request": dumped,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(canonical).hexdigest()


def _conditions(seed: str, cycles: int) -> tuple[ConditionCode, ...]:
    assigned: list[ConditionCode] = []
    for cycle in range(cycles):
        bit = hashlib.sha256(f"{seed}:{cycle}".encode()).digest()[0] & 1
        assigned.extend(
            (ConditionCode.A, ConditionCode.B) if bit == 0 else (ConditionCode.B, ConditionCode.A)
        )
    return tuple(assigned)


def _schedule(request: StudyCreate, seed: str) -> tuple[PeriodPlan, ...]:
    rows = [
        PeriodPlan(
            period_index=0,
            phase=PeriodPhase.BASELINE,
            condition=ConditionCode.BASELINE,
            start_day=0,
            end_day=request.baseline_days,
        )
    ]
    day = request.baseline_days
    for ordinal, condition in enumerate(_conditions(seed, request.cycles)):
        if ordinal > 0 and request.washout_days > 0:
            rows.append(
                PeriodPlan(
                    period_index=len(rows),
                    phase=PeriodPhase.WASHOUT,
                    start_day=day,
                    end_day=day + request.washout_days,
                )
            )
            day += request.washout_days
        rows.append(
            PeriodPlan(
                period_index=len(rows),
                cycle_index=ordinal // 2,
                phase=PeriodPhase.INTERVENTION,
                condition=condition,
                start_day=day,
                end_day=day + request.period_days,
                analysis_starts_day=day + request.early_measurement_exclusion_days,
            )
        )
        day += request.period_days
    return tuple(rows)


def _authenticated(
    *,
    study_id: str,
    request: StudyCreate,
    outcome_registry: FrozenOutcomeRegistry,
    created_at: datetime,
    seed: str,
    schedule: tuple[PeriodPlan, ...],
    arms: dict[str, Any],
) -> StudyProtocol:
    """Build the protocol and authenticate it with its digest."""
    unchecked = StudyProtocol.model_construct(
        study_id=study_id,
        title=request.title,
        authority=request.authority,
        outcome_registry=outcome_registry,
        baseline_days=request.baseline_days,
        period_days=request.period_days,
        washout_days=request.washout_days,
        early_measurement_exclusion_days=request.early_measurement_exclusion_days,
        cycles=request.cycles,
        minimum_adherence=request.minimum_adherence,
        stop_rules=request.stop_rules,
        assignment_seed_sha256=seed,
        schedule=schedule,
        created_at=created_at,
        protocol_sha256="0" * 64,
        **arms,
    )
    return StudyProtocol.model_validate(
        {
            **unchecked.model_dump(mode="python"),
            "protocol_sha256": study_protocol_digest(unchecked),
        }
    )


def build_protocol(
    *,
    study_id: str,
    request: StudyCreate,
    programme_a: FrozenProgramme,
    programme_b: FrozenProgramme,
    outcome_registry: FrozenOutcomeRegistry,
    created_at: datetime,
) -> StudyProtocol:
    """Resolve a validated open-label request into one immutable authenticated protocol."""
    seed = _assignment_seed(study_id, request)
    return _authenticated(
        study_id=study_id,
        request=request,
        outcome_registry=outcome_registry,
        created_at=created_at,
        seed=seed,
        schedule=_schedule(request, seed),
        arms={"programme_a": programme_a, "programme_b": programme_b, "masking": OPEN_LABEL},
    )


def _secret_allocation(cycles: int) -> tuple[ConditionCode, ...]:
    """Draw each cycle's order of the active and sham arms from the system's CSPRNG."""
    allocation: list[ConditionCode] = []
    for _ in range(cycles):
        first_active = secrets.randbits(1) == 0
        allocation.extend(
            (ConditionCode.A, ConditionCode.B)
            if first_active
            else (ConditionCode.B, ConditionCode.A)
        )
    return tuple(allocation)


def build_blinded_protocol(
    *,
    study_id: str,
    request: StudyCreate,
    outcome_registry: FrozenOutcomeRegistry,
    created_at: datetime,
) -> tuple[StudyProtocol, AllocationReveal]:
    """Resolve a validated double-blind request into a protocol and its concealed allocation.

    Parameters
    ----------
    study_id : str
        The new study's identifier.
    request : StudyCreate
        A double-blind request; its audio preset is frozen into the protocol.
    outcome_registry : FrozenOutcomeRegistry
        The frozen outcome registry revision.
    created_at : datetime
        Creation time, the start of study day 0.

    Returns
    -------
    tuple[StudyProtocol, AllocationReveal]
        The protocol, which carries only the allocation's commitment, and the allocation with
        its nonce, which the caller stores sealed until the study ends.

    Raises
    ------
    ValueError
        The randomisation does not meet the blinding requirement.
    """
    if request.masking != DOUBLE_BLIND_ACTIVE_SHAM or request.audio is None:
        raise ValueError("a double-blind protocol needs a double-blind request with audio")
    seed = _assignment_seed(study_id, request)
    allocation = AllocationReveal(
        conditions=_secret_allocation(request.cycles), nonce=secrets.token_hex(32)
    )
    schedule = tuple(
        plan.model_copy(update={"condition": ConditionCode.CONCEALED})
        if plan.phase is PeriodPhase.INTERVENTION
        else plan
        for plan in _schedule(request, seed)
    )
    protocol = _authenticated(
        study_id=study_id,
        request=request,
        outcome_registry=outcome_registry,
        created_at=created_at,
        seed=seed,
        schedule=schedule,
        arms={
            "masking": DOUBLE_BLIND_ACTIVE_SHAM,
            "audio": FrozenAudioPreset(**request.audio.model_dump()),
            "allocation_commitment_sha256": allocation_commitment(
                allocation.conditions, allocation.nonce
            ),
        },
    )
    return protocol, allocation
