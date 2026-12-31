# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Per-request projections of supplied session scores
"""Replay an account's session EVS without retaining a model or changing protocol ranks."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from fluctara.intelligence.optimizer import PARAM_RANGES
from fluctara.intelligence.session_features import SessionHistory
from fluctara.intelligence.session_predictor import SessionPredictor
from fluctara.platform.account_time import account_time_zone
from fluctara.session_time import as_utc

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

    from fluctara.db.sessions import SessionStore


class ScoreProjection(TypedDict):
    """An uncalibrated score estimate and the amount of history behind it."""

    kind: str
    duration_min: float
    history_count: int
    predicted_evs: float


def project_session_evs(
    store: SessionStore,
    user_id: str,
    protocols: Iterable[str],
    *,
    duration_min: float,
    limit: int,
    instant: datetime,
) -> dict[str, ScoreProjection | None]:
    """Estimate supplied EVS at the requested duration for the ranked protocols.

    Fit once for this request using only earlier observations at each step.
    Use the account clock throughout. A supplied score cannot establish the
    presence of a device, so no device bonus is applied. Without history each
    protocol gets an unknown projection instead of the intercept.
    """
    now = as_utc(instant)
    shortest, longest = PARAM_RANGES["session_duration_min"]
    scores = store.recent_scores_for_user(
        user_id, limit, (shortest * 60, longest * 60), through=now
    )
    if not scores:
        return dict.fromkeys(protocols)

    history = SessionHistory(account_time_zone(user_id))
    model = SessionPredictor()
    for row in scores:
        features = history.features(row.protocol_id, row.instant, row.duration_s / 60)
        model.update(features, row.evs_avg)
        history.observe(row.protocol_id, row.evs_avg, row.instant)

    return {
        protocol: ScoreProjection(
            kind="uncalibrated_session_evs",
            duration_min=duration_min,
            history_count=len(scores),
            predicted_evs=model.predict(
                history.features(protocol, now, duration_min)
            ).predicted_evs,
        )
        for protocol in protocols
    }
