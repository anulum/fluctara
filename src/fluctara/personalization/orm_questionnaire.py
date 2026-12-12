# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orm Questionnaire
"""ORM-backed questionnaire manager — persists responses to the database."""

from __future__ import annotations

import json
import math
from threading import Lock
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import QuestionnaireResponseRecord
from fluctara.personalization.questionnaire import (
    TEMPLATES,
    QuestionnaireResponse,
    QuestionnaireTemplate,
    Timing,
)

_RESPONSE_LOCKS = tuple(Lock() for _ in range(64))


def response_lock(user_id: str) -> Lock:
    """Serialize a caller's consent check and write with withdrawal in this process.

    The fixed set of locks bounds memory without retaining account identifiers.
    """
    return _RESPONSE_LOCKS[hash(user_id) % len(_RESPONSE_LOCKS)]


def forget_questionnaire_responses(user_id: str, db: Session) -> int:
    """Delete all of the caller's answers, including those without a session ID.

    A session ID is a client-supplied correlation key and may be shared by accounts.
    Filter only on ownership and wait for any already authorised submission to commit.
    """
    with response_lock(user_id):
        removed = db.query(QuestionnaireResponseRecord).filter_by(user_id=user_id).delete()
        db.commit()
        return removed


class ORMQuestionnaireManager:
    """Questionnaire manager that persists responses via SQLAlchemy."""

    def __init__(self, db: Session) -> None:
        """Initialise the manager with an active SQLAlchemy session."""
        self._db = db

    def get_template(self, template_id: str) -> QuestionnaireTemplate | None:
        """Return a questionnaire template by ID, or ``None`` if unknown."""
        return TEMPLATES.get(template_id)

    def list_templates(self) -> list[QuestionnaireTemplate]:
        """Return all built-in questionnaire templates."""
        return list(TEMPLATES.values())

    def submit(
        self,
        template_id: str,
        responses: dict[str, object],
        session_id: str | None = None,
        user_id: str | None = None,
        timing: Timing | None = None,
    ) -> QuestionnaireResponse:
        """Persist a questionnaire submission and return its domain record."""
        template = TEMPLATES.get(template_id)
        if timing is None:
            timing = template.timing if template else Timing.PRE

        row = QuestionnaireResponseRecord(
            template_id=template_id,
            session_id=session_id,
            user_id=user_id,
            timing=timing.value,
            responses_json=json.dumps(responses, default=str),
        )
        self._db.add(row)
        self._db.commit()
        self._db.refresh(row)
        return _row_to_response(row)

    def get_response(self, response_id: str) -> QuestionnaireResponse | None:
        """Return a single persisted questionnaire response by ID, or ``None``."""
        row = self._db.get(QuestionnaireResponseRecord, response_id)
        return _row_to_response(row) if row else None

    def get_for_session(self, session_id: str) -> list[QuestionnaireResponse]:
        """Return all questionnaire responses linked to ``session_id`` in submission order."""
        rows = (
            self._db.query(QuestionnaireResponseRecord)
            .filter(QuestionnaireResponseRecord.session_id == session_id)
            .order_by(QuestionnaireResponseRecord.submitted_at.asc())
            .all()
        )
        return [_row_to_response(r) for r in rows]

    def list_responses(
        self,
        session_id: str | None = None,
        user_id: str | None = None,
        template_id: str | None = None,
        limit: int = 100,
    ) -> list[QuestionnaireResponse]:
        """List persisted responses filtered by session, user, or template."""
        query = self._db.query(QuestionnaireResponseRecord)
        if session_id is not None:
            query = query.filter(QuestionnaireResponseRecord.session_id == session_id)
        if user_id is not None:
            query = query.filter(QuestionnaireResponseRecord.user_id == user_id)
        if template_id is not None:
            query = query.filter(QuestionnaireResponseRecord.template_id == template_id)
        rows = query.order_by(QuestionnaireResponseRecord.submitted_at.desc()).limit(limit).all()
        return [_row_to_response(r) for r in rows]

    def get_for_user(self, user_id: str, limit: int = 100) -> list[QuestionnaireResponse]:
        """Return up to ``limit`` newest questionnaire responses submitted by ``user_id``."""
        rows = (
            self._db.query(QuestionnaireResponseRecord)
            .filter(QuestionnaireResponseRecord.user_id == user_id)
            .order_by(QuestionnaireResponseRecord.submitted_at.desc())
            .limit(limit)
            .all()
        )
        return [_row_to_response(r) for r in rows]

    def compute_statistics(self, session_ids: list[str]) -> dict[str, Any]:
        """Compute pre/post scale deltas, quality average, and repeat rate for ``session_ids``.

        Excludes booleans and non-finite floats (``NaN``, ``±inf``) from numeric averages.
        """
        rows = (
            self._db.query(QuestionnaireResponseRecord)
            .filter(QuestionnaireResponseRecord.session_id.in_(session_ids))
            .all()
        )
        responses = [_row_to_response(r) for r in rows]

        pre_responses = [r for r in responses if r.timing == Timing.PRE]
        post_responses = [r for r in responses if r.timing == Timing.POST]

        def _avg(resps: list[QuestionnaireResponse], key: str) -> float | None:
            vals = [r.responses.get(key) for r in resps if key in r.responses]
            nums = [
                float(v)
                for v in vals
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            ]
            return sum(nums) / len(nums) if nums else None

        scale_keys = ["mood", "stress", "alertness", "focus"]
        changes = {}
        for key in scale_keys:
            pre_avg = _avg(pre_responses, f"{key}_baseline")
            post_avg = _avg(post_responses, f"{key}_post")
            if pre_avg is not None and post_avg is not None:
                changes[key] = round(post_avg - pre_avg, 2)

        quality = _avg(post_responses, "session_quality")
        repeat_vals = [
            r.responses.get("would_repeat") for r in post_responses if "would_repeat" in r.responses
        ]
        positive = sum(1 for v in repeat_vals if v in ("Definitely yes", "Probably yes"))
        repeat_pct = (positive / len(repeat_vals) * 100) if repeat_vals else None

        return {
            "total_sessions": len(session_ids),
            "pre_count": len(pre_responses),
            "post_count": len(post_responses),
            "changes": changes,
            "avg_session_quality": round(quality, 2) if quality is not None else None,
            "would_repeat_pct": round(repeat_pct, 1) if repeat_pct is not None else None,
        }

    def recommend_battery(
        self, user_id: str | None = None, session_id: str | None = None
    ) -> dict[str, Any]:
        """Recommend pre/post questionnaire templates based on recent submission history."""
        responses = self.list_responses(session_id=session_id, user_id=user_id, limit=20)
        template_ids = {response.template_id for response in responses}

        if not responses:
            recommended_ids = ["pre_session_v1", "post_session_v1"]
            reason = "default pre/post battery"
        elif template_ids == {"pre_session_v1"}:
            recommended_ids = ["post_session_v1"]
            reason = "post-session follow-up missing"
        elif template_ids == {"post_session_v1"}:
            recommended_ids = ["pre_session_v1"]
            reason = "pre-session baseline missing"
        else:
            recommended_ids = ["pre_session_v1", "post_session_v1"]
            reason = "standard pre/post battery"

        battery = []
        for template_id in recommended_ids:
            template = TEMPLATES.get(template_id)
            if template is None:
                continue
            battery.append(
                {
                    "id": template.id,
                    "name": template.name,
                    "timing": template.timing.value,
                    "question_count": len(template.questions),
                }
            )

        return {
            "user_id": user_id,
            "session_id": session_id,
            "response_count": len(responses),
            "battery": battery,
            "reason": reason,
        }


def _row_to_response(row: QuestionnaireResponseRecord) -> QuestionnaireResponse:
    try:
        responses = json.loads(row.responses_json or "{}")
    except (json.JSONDecodeError, TypeError):
        responses = {}

    return QuestionnaireResponse(
        id=row.id,
        template_id=row.template_id,
        session_id=row.session_id,
        timing=Timing(row.timing),
        responses=responses,
        submitted_at=row.submitted_at.isoformat() if row.submitted_at else "",
        user_id=row.user_id,
    )
