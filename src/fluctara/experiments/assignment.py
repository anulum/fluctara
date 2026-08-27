# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic balanced assignment for self-tracking studies
"""Create reproducible paired A/B schedules from a frozen request."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from fluctara.contracts.self_tracking_study import (
    ConditionCode,
    FrozenOutcomeRegistry,
    FrozenProgramme,
    PeriodPhase,
    PeriodPlan,
    StudyCreate,
    StudyProtocol,
    study_protocol_digest,
)


def _assignment_seed(study_id: str, request: StudyCreate) -> str:
    payload = {
        "study_id": study_id,
        "request": request.model_dump(mode="json"),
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


def build_protocol(
    *,
    study_id: str,
    request: StudyCreate,
    programme_a: FrozenProgramme,
    programme_b: FrozenProgramme,
    outcome_registry: FrozenOutcomeRegistry,
    created_at: datetime,
) -> StudyProtocol:
    """Resolve a validated request into one immutable authenticated protocol."""

    seed = _assignment_seed(study_id, request)
    unchecked = StudyProtocol.model_construct(
        study_id=study_id,
        title=request.title,
        authority=request.authority,
        programme_a=programme_a,
        programme_b=programme_b,
        outcome_registry=outcome_registry,
        baseline_days=request.baseline_days,
        period_days=request.period_days,
        washout_days=request.washout_days,
        early_measurement_exclusion_days=request.early_measurement_exclusion_days,
        cycles=request.cycles,
        minimum_adherence=request.minimum_adherence,
        stop_rules=request.stop_rules,
        masking="open_label_self_administered",
        assignment_seed_sha256=seed,
        schedule=_schedule(request, seed),
        created_at=created_at,
        protocol_sha256="0" * 64,
    )
    return StudyProtocol.model_validate(
        {
            **unchecked.model_dump(mode="python"),
            "protocol_sha256": study_protocol_digest(unchecked),
        }
    )
