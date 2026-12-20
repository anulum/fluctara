# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Validation Suite
"""Clinical validation suite: instruments, randomization, analysis, regulatory tracking."""

from __future__ import annotations

import builtins
import math
import statistics
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from fluctara import stats
from fluctara.clinicalvalidation.instrument_scoring import (
    VALIDATION_CATALOGUE_IDS,
    score_catalogued,
)
from fluctara.clinicalvalidation.statistics_inputs import (
    NO_GROUP_SPREAD_D,
    NO_GROUP_SPREAD_T,
    StatisticsInputError,
    require_difference_spread,
    require_group_spread,
    require_pairs,
    require_positive_threshold,
    require_sample_size_inputs,
    require_two_groups,
)


class StudyPhase(StrEnum):
    """Stage of a study from design to completion."""

    DESIGN = "design"
    IRB_REVIEW = "irb_review"
    RECRUITMENT = "recruitment"
    ENROLLMENT = "enrollment"
    INTERVENTION = "intervention"
    FOLLOW_UP = "follow_up"
    DATA_LOCK = "data_lock"
    ANALYSIS = "analysis"
    PUBLICATION = "publication"
    COMPLETED = "completed"


class BlindingType(StrEnum):
    """Who is blinded to the allocation."""

    OPEN_LABEL = "open_label"
    SINGLE_BLIND = "single_blind"
    DOUBLE_BLIND = "double_blind"
    TRIPLE_BLIND = "triple_blind"


class RandomizationType(StrEnum):
    """How participants are allocated to arms; adaptive and minimisation are handled alike."""

    SIMPLE = "simple"
    BLOCK = "block"
    STRATIFIED = "stratified"
    ADAPTIVE = "adaptive"
    MINIMIZATION = "minimization"


class RegulatoryStatus(StrEnum):
    """State of one regulatory requirement of a study."""

    NOT_SUBMITTED = "not_submitted"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    CONDITIONALLY_APPROVED = "conditionally_approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


@dataclass
class ClinicalInstrument:
    """A questionnaire: domain, scoring, score range, cut-offs, MCID, references, item count."""

    instrument_id: str
    name: str
    abbreviation: str
    domain: str
    scoring_method: str
    score_range: tuple[int, int]
    clinical_cutoffs: list[int]
    mcid: int
    validation_references: list[str]
    items: int


@dataclass
class StudyArm:
    """A study arm: intervention, target and current size, allocation ratio."""

    arm_id: str
    name: str
    description: str
    intervention_type: str
    target_n: int
    current_n: int = 0
    allocation_ratio: float = 1.0


@dataclass
class Participant:
    """An enrolled participant: arm, demographics, assessments, visits, adverse events."""

    participant_id: str
    study_id: str
    arm_id: str
    enrolled_at: str
    demographics: dict[str, Any]
    baseline_assessments: dict[str, Any] = field(default_factory=dict)
    current_status: str = "active"
    visits_completed: int = 0
    adverse_events: list[str] = field(default_factory=list)
    withdrawn: bool = False


@dataclass
class AdverseEvent:
    """A reported adverse event: severity, seriousness, relatedness and outcome as given."""

    ae_id: str
    participant_id: str
    study_id: str
    reported_at: str
    description: str
    severity: str
    seriousness: str
    relatedness: str
    outcome: str = "ongoing"


_INSTRUMENTS: list[dict[str, Any]] = [
    {
        "instrument_id": "PHQ-9",
        "name": "Patient Health Questionnaire",
        "abbreviation": "PHQ-9",
        "domain": "depression",
        "scoring_method": "sum",
        "score_range": (0, 27),
        "clinical_cutoffs": [5, 10, 15, 20],
        "mcid": 5,
        "validation_references": ["Kroenke 2001", "Lowe 2004"],
        "items": 9,
    },
    {
        "instrument_id": "GAD-7",
        "name": "Generalized Anxiety Disorder",
        "abbreviation": "GAD-7",
        "domain": "anxiety",
        "scoring_method": "sum",
        "score_range": (0, 21),
        "clinical_cutoffs": [5, 10, 15],
        "mcid": 4,
        "validation_references": ["Spitzer 2006"],
        "items": 7,
    },
    {
        "instrument_id": "PSS-10",
        "name": "Perceived Stress Scale",
        "abbreviation": "PSS-10",
        "domain": "stress",
        "scoring_method": "sum",
        "score_range": (0, 40),
        "clinical_cutoffs": [14, 27],
        "mcid": 6,
        "validation_references": ["Cohen 1983"],
        "items": 10,
    },
    {
        "instrument_id": "ISI",
        "name": "Insomnia Severity Index",
        "abbreviation": "ISI",
        "domain": "insomnia",
        "scoring_method": "sum",
        "score_range": (0, 28),
        "clinical_cutoffs": [8, 15, 22],
        "mcid": 6,
        "validation_references": ["Morin 2011"],
        "items": 7,
    },
]


class InstrumentLibrary:
    """The built-in questionnaires, scored by the shared questionnaire catalogue."""

    def __init__(self) -> None:
        """Load the built-in instruments."""
        self._store: dict[str, ClinicalInstrument] = {
            d["instrument_id"]: ClinicalInstrument(**d) for d in _INSTRUMENTS
        }

    def get(self, instrument_id: str) -> ClinicalInstrument | None:
        """Return the instrument with ``instrument_id``, or ``None``."""
        return self._store.get(instrument_id)

    def list(self, domain: str | None = None) -> list[dict[str, Any]]:
        """Return every instrument, or those of ``domain``, as dictionaries."""
        items = list(self._store.values())
        if domain:
            items = [i for i in items if i.domain == domain]
        return [asdict(i) for i in items]

    def score(self, instrument_id: str, responses: builtins.list[int]) -> dict[str, Any]:
        """Score ``responses`` by the shared questionnaire catalogue's rules.

        ``interpretation`` is the catalogue's band identifier (``None`` where it publishes
        none); a flagged safety item carries ``crisis_support``.

        Parameters
        ----------
        instrument_id : str
            Identifier of the assessment instrument.
        responses : builtins.list[int]
            Answers to score with the selected assessment instrument.

        Returns
        -------
        dict[str, Any]
            Computed assessment scores.

        Raises
        ------
        KeyError
            If the library has no such instrument.

        Notes
        -----
        ``QuestionnaireUnavailableError`` — If Fluctara may not use it.

        ``ResponseError`` — If the responses do not fit it.
        """
        inst = self._store.get(instrument_id)
        if inst is None:
            raise KeyError(f"Unknown instrument: {instrument_id}")
        result = score_catalogued(VALIDATION_CATALOGUE_IDS[instrument_id], responses)
        return {
            "instrument_id": instrument_id,
            **result,
            "score_range": inst.score_range,
            "interpretation": result["band"],
            "mcid": inst.mcid,
        }


class Randomizer:
    """Simple/block/stratified/minimization arm randomization."""

    def __init__(self) -> None:
        """Start with no open blocks."""
        self._block_counters: dict[str, list[str]] = {}

    def randomize(
        self,
        method: str,
        arms: list[StudyArm],
        strata: dict[str, str] | None = None,
    ) -> str:
        """Return the arm id for the next participant by ``method``.

        Simple draws by allocation ratio; block and stratified deal from a shuffled block of
        ``round(2 × ratio)`` slots per arm (per stratum for stratified), keyed by the arm ids;
        adaptive and minimisation pick among the arms with the fewest enrolled. Draws use
        Python's ``random`` module. Raises ``ValueError`` for an unknown method.
        """
        import random

        if method == RandomizationType.SIMPLE:
            weights = [a.allocation_ratio for a in arms]
            return random.choices(arms, weights=weights, k=1)[0].arm_id

        if method == RandomizationType.BLOCK:
            key = "|".join(a.arm_id for a in arms)
            if key not in self._block_counters or not self._block_counters[key]:
                block: list[str] = []
                for arm in arms:
                    block.extend([arm.arm_id] * max(1, round(arm.allocation_ratio * 2)))
                random.shuffle(block)
                self._block_counters[key] = block
            return self._block_counters[key].pop(0)

        if method == RandomizationType.STRATIFIED:
            stratum_key = "|".join(f"{k}={v}" for k, v in sorted((strata or {}).items()))
            block_key = stratum_key + "::" + "|".join(a.arm_id for a in arms)
            if block_key not in self._block_counters or not self._block_counters[block_key]:
                block = []
                for arm in arms:
                    block.extend([arm.arm_id] * max(1, round(arm.allocation_ratio * 2)))
                random.shuffle(block)
                self._block_counters[block_key] = block
            return self._block_counters[block_key].pop(0)

        if method in (RandomizationType.ADAPTIVE, RandomizationType.MINIMIZATION):
            # Minimization: assign to arm with fewest enrolled, breaking ties randomly
            min_n = min(a.current_n for a in arms)
            candidates = [a for a in arms if a.current_n == min_n]
            return random.choice(candidates).arm_id

        raise ValueError(f"Unknown randomization method: {method}")


def _cohens_d(g1: list[float], g2: list[float]) -> dict[str, Any]:
    """Cohen's d with its 95 % interval, for groups of two or more values that vary."""
    m1, m2 = statistics.mean(g1), statistics.mean(g2)
    n1, n2 = len(g1), len(g2)
    s1, s2 = statistics.stdev(g1), statistics.stdev(g2)
    pooled = math.sqrt(((n1 - 1) * s1**2 + (n2 - 1) * s2**2) / (n1 + n2 - 2))
    d = (m1 - m2) / pooled
    se = math.sqrt((n1 + n2) / (n1 * n2) + d**2 / (2 * (n1 + n2)))
    return {"cohens_d": round(d, 4), "ci_95": [round(d - 1.96 * se, 4), round(d + 1.96 * se, 4)]}


class StatisticalAnalyzer:
    """Closed-form calculators that refuse input they cannot answer honestly.

    Each method raises :class:`StatisticsInputError` with a fixed sentence for a group
    of fewer than two values, values that do not vary, pairs that do not line up, a
    responder threshold at or below zero, or sample-size inputs outside their ranges.
    """

    def effect_size(self, group1: list[float], group2: list[float]) -> dict[str, Any]:
        """Return Cohen's d and its 95 % interval for two groups."""
        require_two_groups(group1, group2)
        require_group_spread(group1, group2, NO_GROUP_SPREAD_D)
        return _cohens_d(group1, group2)

    def independent_t_test(self, g1: list[float], g2: list[float]) -> dict[str, Any]:
        """Return the t statistic, with unpooled standard error, for two independent groups."""
        require_two_groups(g1, g2)
        require_group_spread(g1, g2, NO_GROUP_SPREAD_T)
        m1, m2 = statistics.mean(g1), statistics.mean(g2)
        n1, n2 = len(g1), len(g2)
        se = math.sqrt(statistics.variance(g1) / n1 + statistics.variance(g2) / n2)
        t = (m1 - m2) / se
        df = n1 + n2 - 2
        return {"t_statistic": round(t, 4), "df": df, "mean_diff": round(m1 - m2, 4)}

    def paired_t_test(self, pre: list[float], post: list[float]) -> dict[str, Any]:
        """Return the paired t statistic for aligned before and after scores."""
        require_pairs(pre, post, 2)
        require_difference_spread(pre, post)
        diffs = [a - b for a, b in zip(pre, post, strict=True)]
        mean_d = statistics.mean(diffs)
        t = mean_d / (statistics.stdev(diffs) / math.sqrt(len(diffs)))
        return {"t_statistic": round(t, 4), "mean_diff": round(mean_d, 4), "df": len(diffs) - 1}

    def responder_rate(
        self, pre_scores: list[float], post_scores: list[float], mcid: int
    ) -> dict[str, Any]:
        """Return the share of aligned pairs that improved by at least ``mcid``."""
        require_pairs(pre_scores, post_scores, 1)
        require_positive_threshold(mcid)
        pairs = list(zip(pre_scores, post_scores, strict=True))
        responders = sum(1 for pre, post in pairs if (pre - post) >= mcid)
        rate = responders / len(pairs)
        return {
            "responder_rate": round(rate, 4),
            "responders": responders,
            "total": len(pairs),
            "mcid": mcid,
        }

    def sample_size(
        self, effect_size: float, alpha: float = 0.05, power: float = 0.80
    ) -> dict[str, Any]:
        """Return the per-arm and total sample size for a two-group comparison."""
        # Normal approximation for two-group comparison. The critical values are
        # the exact inverse normal for the requested two-sided alpha and power;
        # the former {0.05→1.96, else→2.576} lookup picked the wrong branch for
        # any other alpha/power (e.g. alpha=0.10 got 2.576 rather than 1.645).
        # The effect size is used as given: the former floor at 0.01 answered
        # every smaller effect with the sample size of 0.01.
        require_sample_size_inputs(effect_size, alpha, power)
        z_alpha = stats.normal_ppf(1.0 - alpha / 2.0)
        z_beta = stats.normal_ppf(power)
        n = max(1, math.ceil(2 * ((z_alpha + z_beta) / effect_size) ** 2))
        return {
            "n_per_arm": n,
            "total_n": n * 2,
            "effect_size": effect_size,
            "alpha": alpha,
            "power": power,
        }


_REGIONAL_REQUIREMENTS: dict[str, list[str]] = {
    "US": [
        "IRB approval",
        "ClinicalTrials.gov registration",
        "FDA IND if applicable",
        "Informed consent (21 CFR 50)",
        "HIPAA compliance",
    ],
    "EU": [
        "Ethics committee approval",
        "EudraCT registration",
        "GDPR compliance",
        "EU Clinical Trials Regulation 536/2014",
    ],
    "UK": ["HRA approval", "ISRCTN registration", "MHRA approval if applicable", "UK GDPR"],
    "CA": ["REB approval", "Health Canada approval if applicable", "TCPS2 compliance"],
}


class RegulatoryTracker:
    """Regulatory requirements per study by region, their statuses and an audit trail."""

    def __init__(self) -> None:
        """Start with no registered study."""
        self._studies: dict[str, dict[str, Any]] = {}
        self._audit: dict[str, list[dict[str, Any]]] = {}

    def register_study(self, study_id: str, region: str) -> dict[str, Any]:
        """Register the study with its region's requirements, all not submitted."""
        reqs = _REGIONAL_REQUIREMENTS.get(region.upper(), ["Ethics approval", "Trial registration"])
        self._studies[study_id] = {
            "study_id": study_id,
            "region": region,
            "requirements": {r: RegulatoryStatus.NOT_SUBMITTED for r in reqs},
            "registered_at": datetime.now(UTC).isoformat(),
        }
        self._audit[study_id] = [
            {"action": "registered", "region": region, "at": datetime.now(UTC).isoformat()}
        ]
        return self._studies[study_id]

    def get_requirements(self, region: str) -> list[str]:
        """Return a region's requirements; others get ethics approval and trial registration."""
        return _REGIONAL_REQUIREMENTS.get(region.upper(), ["Ethics approval", "Trial registration"])

    def update_status(self, study_id: str, requirement: str, status: str) -> dict[str, Any]:
        """Set a requirement's status as given (an unlisted requirement is added) and audit it.

        ``KeyError`` for an unknown or unregistered study.
        """
        if study_id not in self._studies:
            raise KeyError(f"Study not registered: {study_id}")
        self._studies[study_id]["requirements"][requirement] = status
        self._audit[study_id].append(
            {
                "action": "status_update",
                "requirement": requirement,
                "status": status,
                "at": datetime.now(UTC).isoformat(),
            }
        )
        return self._studies[study_id]

    def get_compliance_report(self, study_id: str) -> dict[str, Any]:
        """Return requirements, approved count and percentage; ``KeyError`` if unregistered."""
        if study_id not in self._studies:
            raise KeyError(f"Study not registered: {study_id}")
        reqs = self._studies[study_id]["requirements"]
        approved = sum(1 for v in reqs.values() if v == RegulatoryStatus.APPROVED)
        return {
            **self._studies[study_id],
            "approved_count": approved,
            "total_requirements": len(reqs),
            "compliance_pct": round(approved / len(reqs) * 100, 1) if reqs else 0.0,
        }

    def audit_log(self, study_id: str) -> list[dict[str, Any]]:
        """Return the study's audit trail; empty for an unknown study."""
        return self._audit.get(study_id, [])


@dataclass
class _Study:
    study_id: str
    title: str
    arms: list[StudyArm]
    primary_endpoints: list[str]
    blinding: str
    randomization: str
    target_n: int
    created_at: str
    phase: str = StudyPhase.DESIGN
    participants: list[str] = field(default_factory=list)
    assessments: list[dict[str, Any]] = field(default_factory=list)
    adverse_events: list[str] = field(default_factory=list)


class ClinicalValidationSuite:
    """Facade composing instruments, randomizer, statistics, regulatory tracking and studies."""

    def __init__(self) -> None:
        """Compose the parts with no study, participant or adverse event yet."""
        self.instruments = InstrumentLibrary()
        self.randomizer = Randomizer()
        self.stats = StatisticalAnalyzer()
        self.regulatory = RegulatoryTracker()
        self._studies: dict[str, _Study] = {}
        self._participants: dict[str, Participant] = {}
        self._aes: dict[str, AdverseEvent] = {}

    def create_study(
        self,
        title: str,
        arms: list[dict[str, Any]],
        primary_endpoints: list[str],
        blinding: str,
        randomization: str,
        target_n: int,
    ) -> dict[str, Any]:
        """Create a study in the design phase; an arm without a target gets ``target_n`` / arms."""
        study_id = uuid.uuid4().hex[:12]
        study_arms = [
            StudyArm(
                arm_id=a.get("arm_id", uuid.uuid4().hex[:8]),
                name=a["name"],
                description=a.get("description", ""),
                intervention_type=a.get("intervention_type", "active"),
                target_n=a.get("target_n", target_n // max(len(arms), 1)),
                allocation_ratio=a.get("allocation_ratio", 1.0),
            )
            for a in arms
        ]
        study = _Study(
            study_id=study_id,
            title=title,
            arms=study_arms,
            primary_endpoints=primary_endpoints,
            blinding=blinding,
            randomization=randomization,
            target_n=target_n,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._studies[study_id] = study
        return asdict(study)

    def enroll_participant(
        self,
        study_id: str,
        demographics: dict[str, Any],
        consent_version: str,
        strata: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Randomise a participant into an arm and enrol them; ``KeyError`` for an unknown study.

        The consent version is kept with the demographics; it is not checked.
        """
        study = self._studies.get(study_id)
        if study is None:
            raise KeyError(f"Study not found: {study_id}")
        arm_id = self.randomizer.randomize(study.randomization, study.arms, strata)
        arm = next(a for a in study.arms if a.arm_id == arm_id)
        arm.current_n += 1
        pid = uuid.uuid4().hex[:12]
        p = Participant(
            participant_id=pid,
            study_id=study_id,
            arm_id=arm_id,
            enrolled_at=datetime.now(UTC).isoformat(),
            demographics={**demographics, "consent_version": consent_version},
        )
        self._participants[pid] = p
        study.participants.append(pid)
        return asdict(p)

    def record_assessment(
        self,
        participant_id: str,
        instrument_id: str,
        responses: list[int],
    ) -> dict[str, Any]:
        """Score an assessment and add it to the participant and study; each counts as a visit.

        Raises ``KeyError`` for an unknown participant, and what :meth:`InstrumentLibrary.score`
        raises.
        """
        p = self._participants.get(participant_id)
        if p is None:
            raise KeyError(f"Participant not found: {participant_id}")
        result = self.instruments.score(instrument_id, responses)
        entry = {
            "participant_id": participant_id,
            "instrument_id": instrument_id,
            "recorded_at": datetime.now(UTC).isoformat(),
            **result,
        }
        self._studies[p.study_id].assessments.append(entry)
        p.baseline_assessments.setdefault(instrument_id, []).append(result)
        p.visits_completed += 1
        return entry

    def report_ae(
        self,
        participant_id: str,
        description: str,
        severity: str,
        seriousness: str,
        relatedness: str,
    ) -> dict[str, Any]:
        """Record an adverse event for the participant; ``KeyError`` for an unknown one."""
        p = self._participants.get(participant_id)
        if p is None:
            raise KeyError(f"Participant not found: {participant_id}")
        ae = AdverseEvent(
            ae_id=uuid.uuid4().hex[:12],
            participant_id=participant_id,
            study_id=p.study_id,
            reported_at=datetime.now(UTC).isoformat(),
            description=description,
            severity=severity,
            seriousness=seriousness,
            relatedness=relatedness,
        )
        self._aes[ae.ae_id] = ae
        p.adverse_events.append(ae.ae_id)
        self._studies[p.study_id].adverse_events.append(ae.ae_id)
        return asdict(ae)

    def analyze_study(
        self,
        study_id: str,
        method: Literal["change_from_baseline", "latest"] = "change_from_baseline",
    ) -> dict[str, Any]:
        """Summarise and compare study arms per instrument with one score per participant.

        Each instrument is analysed on its own scale so disparate questionnaires (for example
        PHQ-9 and GAD-7) are never pooled, and each enrolled participant contributes at most one
        observation per instrument so repeated visits are never treated as independent samples
        (intention-to-treat by assigned arm).

        Parameters
        ----------
        study_id : str
            Identifier of the study to analyse.
        method : Literal['change_from_baseline', 'latest']
            Participant-level reduction applied to each participant's chronological assessments on
            an instrument. The default ``"change_from_baseline"`` computes
            ``last_score - first_score`` for participants with at least two recorded assessments
            on that instrument (single-visit participants are counted in ``n_assessments`` but
            omitted from arm statistics and comparisons). ``"latest"`` is available as an explicit
            opt-in and takes each participant's last recorded score.
            Defaults to ``"change_from_baseline"``.

        Returns
        -------
        dict[str, Any]
            ``study_id``, ``method``, ``enrolled``, ``ae_count``, and ``instruments`` (keyed
            alphabetically by ``instrument_id``), each holding ``arm_summaries`` (``arm_name``,
            ``n_participants``, ``n_assessments``, ``mean``, ``sd``) and ``comparisons`` (pairwise
            Cohen's d and independent t-test for arms with at least two independent participants,
            or ``undefined`` when scores do not vary).

        Raises
        ------
        KeyError
            If ``study_id`` is unknown.
        ValueError
            If ``method`` is not ``"change_from_baseline"`` or ``"latest"``.
        """
        if method not in ("change_from_baseline", "latest"):
            raise ValueError(
                f"Unknown analysis method: {method!r}; expected 'change_from_baseline' or 'latest'"
            )
        study = self._studies.get(study_id)
        if study is None:
            raise KeyError(f"Study not found: {study_id}")

        # instrument_id -> arm_id -> participant_id -> chronological scores
        by_instrument: dict[str, dict[str, dict[str, list[float]]]] = {}
        for assessment in study.assessments:
            pid = assessment["participant_id"]
            p = self._participants[pid]
            instrument_id = str(assessment["instrument_id"])
            arm_map = by_instrument.setdefault(
                instrument_id, {arm.arm_id: {} for arm in study.arms}
            )
            arm_map[p.arm_id].setdefault(pid, []).append(float(assessment["score"]))

        instruments_out: dict[str, dict[str, Any]] = {}
        for instrument_id in sorted(by_instrument):
            arm_map = by_instrument[instrument_id]
            arm_values: dict[str, list[float]] = {}
            arm_summaries: dict[str, dict[str, Any]] = {}
            for arm in study.arms:
                participant_scores = arm_map[arm.arm_id]
                n_assessments = sum(len(series) for series in participant_scores.values())
                if method == "latest":
                    values = [series[-1] for series in participant_scores.values()]
                else:
                    values = [
                        series[-1] - series[0]
                        for series in participant_scores.values()
                        if len(series) >= 2
                    ]
                arm_values[arm.arm_id] = values
                arm_summaries[arm.arm_id] = {
                    "arm_name": arm.name,
                    "n_participants": len(values),
                    "n_assessments": n_assessments,
                    "mean": round(statistics.mean(values), 3) if values else None,
                    "sd": round(statistics.stdev(values), 3) if len(values) > 1 else None,
                }

            comparisons: list[dict[str, Any]] = []
            arms_with_data = [arm for arm in study.arms if len(arm_values[arm.arm_id]) >= 2]
            for i in range(len(arms_with_data)):
                for j in range(i + 1, len(arms_with_data)):
                    a1, a2 = arms_with_data[i], arms_with_data[j]
                    g1, g2 = arm_values[a1.arm_id], arm_values[a2.arm_id]
                    comparison: dict[str, Any] = {"arm1": a1.name, "arm2": a2.name}
                    try:
                        comparison.update(self.stats.effect_size(g1, g2))
                        comparison.update(self.stats.independent_t_test(g1, g2))
                    except StatisticsInputError as refused:
                        # Arms whose participant scores do not vary have no effect size to report.
                        comparison["undefined"] = str(refused)
                    comparisons.append(comparison)

            instruments_out[instrument_id] = {
                "arm_summaries": arm_summaries,
                "comparisons": comparisons,
            }

        return {
            "study_id": study_id,
            "method": method,
            "enrolled": len(study.participants),
            "ae_count": len(study.adverse_events),
            "instruments": instruments_out,
        }

    def get_study(self, study_id: str) -> dict[str, Any]:
        """Return the study as a dictionary; ``KeyError`` for an unknown study."""
        study = self._studies.get(study_id)
        if study is None:
            raise KeyError(f"Study not found: {study_id}")
        return asdict(study)

    def list_studies(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return every study, or those whose phase equals ``status``."""
        studies = list(self._studies.values())
        if status:
            studies = [s for s in studies if s.phase == status]
        return [asdict(s) for s in studies]
