# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Pre/post session questionnaire system for outcome tracking."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class QuestionType(StrEnum):
    SCALE = "scale"
    BOOLEAN = "boolean"
    MULTIPLE_CHOICE = "multiple_choice"
    TEXT = "text"


class Timing(StrEnum):
    PRE = "pre"
    POST = "post"


@dataclass
class Question:
    id: str
    text: str
    question_type: QuestionType
    required: bool = True
    scale_min: int = 1
    scale_max: int = 10
    options: list[str] | None = None
    scale_labels: dict[str, str] | None = None


@dataclass
class QuestionnaireTemplate:
    id: str
    name: str
    timing: Timing
    questions: list[Question]
    version: str = "1.0"


@dataclass
class QuestionnaireResponse:
    id: str
    template_id: str
    session_id: str | None
    timing: Timing
    responses: dict[str, object]
    submitted_at: str
    user_id: str | None = None


# Standard pre-session questions
PRE_SESSION_QUESTIONS = [
    Question(
        "mood_baseline",
        "Current mood",
        QuestionType.SCALE,
        scale_labels={"1": "Very negative", "10": "Very positive"},
    ),
    Question(
        "stress_baseline",
        "Current stress level",
        QuestionType.SCALE,
        scale_labels={"1": "No stress", "10": "Extreme"},
    ),
    Question(
        "alertness_baseline",
        "Current alertness",
        QuestionType.SCALE,
        scale_labels={"1": "Very drowsy", "10": "Highly alert"},
    ),
    Question(
        "focus_baseline",
        "Current focus",
        QuestionType.SCALE,
        scale_labels={"1": "Very scattered", "10": "Laser focused"},
    ),
    Question("physical_comfort", "Physical comfort", QuestionType.SCALE),
    Question(
        "recent_caffeine", "Had caffeine in last 2 hours?", QuestionType.BOOLEAN, required=False
    ),
    Question("recent_meditation", "Meditated today?", QuestionType.BOOLEAN, required=False),
    Question("expectations", "Session expectations", QuestionType.TEXT, required=False),
]

# Standard post-session questions
POST_SESSION_QUESTIONS = [
    Question(
        "mood_post",
        "Current mood",
        QuestionType.SCALE,
        scale_labels={"1": "Very negative", "10": "Very positive"},
    ),
    Question(
        "stress_post",
        "Current stress level",
        QuestionType.SCALE,
        scale_labels={"1": "No stress", "10": "Extreme"},
    ),
    Question(
        "alertness_post",
        "Current alertness",
        QuestionType.SCALE,
        scale_labels={"1": "Very drowsy", "10": "Highly alert"},
    ),
    Question(
        "focus_post",
        "Current focus",
        QuestionType.SCALE,
        scale_labels={"1": "Very scattered", "10": "Laser focused"},
    ),
    Question(
        "relaxation_achieved",
        "Relaxation achieved",
        QuestionType.SCALE,
        scale_labels={"1": "Not at all", "10": "Deeply relaxed"},
    ),
    Question(
        "session_quality",
        "Session quality",
        QuestionType.SCALE,
        scale_labels={"1": "Poor", "10": "Excellent"},
    ),
    Question(
        "audio_comfort",
        "Audio comfort",
        QuestionType.SCALE,
        scale_labels={"1": "Uncomfortable", "10": "Very pleasant"},
    ),
    Question(
        "would_repeat",
        "Would you repeat this session?",
        QuestionType.MULTIPLE_CHOICE,
        options=["Definitely yes", "Probably yes", "Not sure", "Probably not", "Definitely not"],
    ),
    Question("notable_effects", "Notable effects", QuestionType.TEXT, required=False),
    Question("suggestions", "Suggestions", QuestionType.TEXT, required=False),
]

PRE_SESSION_TEMPLATE = QuestionnaireTemplate(
    id="pre_session_v1",
    name="Pre-Session Assessment",
    timing=Timing.PRE,
    questions=PRE_SESSION_QUESTIONS,
)

POST_SESSION_TEMPLATE = QuestionnaireTemplate(
    id="post_session_v1",
    name="Post-Session Assessment",
    timing=Timing.POST,
    questions=POST_SESSION_QUESTIONS,
)

TEMPLATES: dict[str, QuestionnaireTemplate] = {
    PRE_SESSION_TEMPLATE.id: PRE_SESSION_TEMPLATE,
    POST_SESSION_TEMPLATE.id: POST_SESSION_TEMPLATE,
}


class QuestionnaireManager:
    """In-memory questionnaire response storage."""

    def __init__(self) -> None:
        self._responses: dict[str, QuestionnaireResponse] = {}

    def get_template(self, template_id: str) -> QuestionnaireTemplate | None:
        return TEMPLATES.get(template_id)

    def list_templates(self) -> list[QuestionnaireTemplate]:
        return list(TEMPLATES.values())

    def submit(
        self,
        template_id: str,
        responses: dict[str, object],
        session_id: str | None = None,
        user_id: str | None = None,
        timing: Timing | None = None,
    ) -> QuestionnaireResponse:
        template = TEMPLATES.get(template_id)
        if timing is None:
            timing = template.timing if template else Timing.PRE
        qr = QuestionnaireResponse(
            id=uuid.uuid4().hex[:16],
            template_id=template_id,
            session_id=session_id,
            timing=timing,
            responses=responses,
            submitted_at=datetime.now(UTC).isoformat(),
            user_id=user_id,
        )
        self._responses[qr.id] = qr
        return qr

    def get_response(self, response_id: str) -> QuestionnaireResponse | None:
        return self._responses.get(response_id)

    def get_for_session(self, session_id: str) -> list[QuestionnaireResponse]:
        return [r for r in self._responses.values() if r.session_id == session_id]

    def compute_statistics(self, session_ids: list[str]) -> dict[str, Any]:
        pre_responses = [
            r
            for r in self._responses.values()
            if r.session_id in session_ids and r.timing == Timing.PRE
        ]
        post_responses = [
            r
            for r in self._responses.values()
            if r.session_id in session_ids and r.timing == Timing.POST
        ]

        def _avg(responses: list[QuestionnaireResponse], key: str) -> float | None:
            vals = [r.responses.get(key) for r in responses if key in r.responses]
            nums = [v for v in vals if isinstance(v, (int, float))]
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
