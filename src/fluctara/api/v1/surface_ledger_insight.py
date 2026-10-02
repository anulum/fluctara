# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Insight API registration records
"""Classified insight registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

INSIGHT_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.predictor",
        "router",
        _A.INSIGHT,
        _D.RETIRE,
        frozenset(),
        (
            "The /arsis app workspace consumes /api/v1/arsis, including the "
            "canonical editorial suggestions and reported history delegated to "
            "by this alias. Keep the alias until replacement publication and "
            "external-client retirement evidence permit removal."
        ),
    ),
    _R(
        "fluctara.api.v1.aivoicecompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Port the accounted soundscape renderer into audio and separate "
            "its controls from voice-analysis and twin records. Biomarker and "
            "clinical interpretations require a declared method and "
            "qualification, never inferred from a rendered soundscape."
        ),
    ),
    _R(
        "fluctara.api.v1.voicecompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge the persisted regex command parser with /api/v1/voice and "
            "an explicit command-review interface. A parsed intent is not an "
            "executed session or device action; retain the alias while "
            "external clients depend on it."
        ),
    ),
    _R(
        "fluctara.api.v1.aicontentcompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring labelled script templates, session records and declared "
            "tone choices into a script-library workflow. Template selection "
            "and parameter rules do not establish learned personalisation, "
            "biometric state detection or automatic adaptation."
        ),
    ),
    _R(
        "fluctara.api.v1.aicompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge caller tuning sessions, goal defaults and declared "
            "parameter rules with the canonical session workflow. Distinguish "
            "reported observations from model predictions and finish durable "
            "bounded controls/history before app exposure."
        ),
    ),
    _R(
        "fluctara.api.v1.advancedaicompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Reconcile recorded user patterns, biorhythm references, coaching "
            "and protocol suggestions with the corresponding canonical "
            "contracts. Explain editorial/traditional rules separately from "
            "learned models and personal measurements."
        ),
    ),
    _R(
        "fluctara.api.v1.aigencompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring owned session blueprints, templates and reported outcome "
            "summaries into saved plans. Complete actual activation/replay and "
            "bounded history; mean self-ratings do not establish efficacy or a "
            "confidence estimate."
        ),
    ),
    _R(
        "fluctara.api.v1.analyticscompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge the compatibility analytics/profile/export operations "
            "with the canonical analytics and Insight views. Retain "
            "observation source, account scope, time windows and unknown "
            "values; app use of another analytics route does not cover these "
            "operations."
        ),
    ),
    _R(
        "fluctara.api.v1.analyticscharts",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.healthanalyticscompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge recorded metrics, per-day direction-aware trends and "
            "labelled rule scores with /api/v1/predictive. "
            "Cohort/intervention/population operations require their existing "
            "roles and consent boundaries; statistics are not clinical "
            "predictions."
        ),
    ),
    _R(
        "fluctara.api.v1.naturallanguagecompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge typed-intent matching and caller conversation history with "
            "the canonical command parser. Show the proposed client action for "
            "review; a matched request does not execute playback, adaptation "
            "or device control."
        ),
    ),
    _R(
        "fluctara.api.v1.reportingcompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge owned report/schedule/submission records with "
            "/api/v1/reporting. Finish actual generation, scheduler and "
            "destination lifecycle for the selected report types; recorded "
            "paperwork is not regulatory compliance or submission evidence."
        ),
    ),
    _R(
        "fluctara.api.v1.cgpenhancedcompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge transit/aspect/retrograde readings with the canonical "
            "COSMOS ephemeris and reading interface. Keep caller-supplied "
            "transits distinct from verified positions and traditional "
            "interpretation distinct from astronomy and measured effects."
        ),
    ),
    _R(
        "fluctara.api.v1.cosmiccompat",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge both catalogue/position alias shapes with the COSMOS app "
            "and /api/v1/cosmic contracts. Preserve coordinate epoch, "
            "frequency sources and traditional interpretation; reference "
            "catalogues do not replace ephemeris-of-date qualification."
        ),
    ),
    _R(
        "fluctara.api.v1.cosmiccompat",
        "router_v1",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge both catalogue/position alias shapes with the COSMOS app "
            "and /api/v1/cosmic contracts. Preserve coordinate epoch, "
            "frequency sources and traditional interpretation; reference "
            "catalogues do not replace ephemeris-of-date qualification."
        ),
    ),
    _R(
        "fluctara.api.v1.biometrics",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.evs",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.intelligence",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge goal recommendations, recorded outcomes and monitor "
            "controls with canonical plans/observations. Finish "
            "source-labelled bounded persistence and actual closed-loop "
            "wiring; editorial parameter choices do not establish optimisation "
            "or effect."
        ),
    ),
    _R(
        "fluctara.api.v1.effectiveness",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring caller baselines and documented session-scoring rules into "
            "Insight/observations. Show supplied metric sources, rule weights "
            "and absent values; a weighted session score is not established "
            "treatment effectiveness."
        ),
    ),
    _R(
        "fluctara.api.v1.qualification",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.measure_qualification",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring authenticated measure-qualification reads into the evidence "
            "inspector with existing operator-only evidence/revision/stage "
            "mutations. Preserve history, source integrity and qualification "
            "stage; a record alone does not qualify a physical measure."
        ),
    ),
    _R(
        "fluctara.api.v1.analytics",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.voiceai",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Separate accounted soundscapes from voice feature/twin records in "
            "the audio and Insight workflows. Declare analysis inputs/methods "
            "and retain clinical/model qualification; a stored feature or "
            "generated tone is not a mental-health biomarker."
        ),
    ),
    _R(
        "fluctara.api.v1.reporting",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persistent report/schedule/submission/dashboard records "
            "into an auditable reporting workflow. Complete actual generated "
            "content, scheduled execution and external submission "
            "acknowledgement; a stored submission is not compliance or "
            "delivery."
        ),
    ),
    _R(
        "fluctara.api.v1.predictive",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted metric series, declared per-day trends/forecasts "
            "and labelled rule scores into Check-in/Insight. Preserve actual "
            "times, sufficient-history refusals and operator/consent scope; "
            "forecasts are not validated personal risk or efficacy."
        ),
    ),
    _R(
        "fluctara.api.v1.evidence_graph",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.evidence_findings",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
        frozenset(),
        (
            "The authenticated /evidence/findings app workspace consumes all "
            "eleven owner-scoped finding operations with exact owned source "
            "selection, CAS corrections, explicit terminal revisions, complete "
            "history/integrity/export and suppression-preserving reports. "
            "Findings and versioned links remain descriptive declarations; "
            "review proposals have no mutation authority, server receipts are "
            "not browser signature verification, and current-subject rights "
            "pseudonymisation does not erase earlier history."
        ),
    ),
    _R(
        "fluctara.api.v1.outcome_registry",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.experiment_studio",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.claims",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.cgp",
        "cgp_router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge cosmic scoring/temporal charts/transits/modulation with "
            "the canonical COSMOS views. Retain verified ephemeris versus "
            "supplied data, astronomical versus traditional basis and the "
            "absence of an established physiological mapping."
        ),
    ),
    _R(
        "fluctara.api.v1.spaceweatheralerts",
        "sw_alerts_router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Expose threshold checks for supplied space-weather values and "
            "paired Kp/RMSSD correlation beside the existing feed view. Keep "
            "measured feed, supplied values and editorial conditions distinct; "
            "no physiological effect is inferred."
        ),
    ),
    _R(
        "fluctara.api.v1.educational",
        "edu_router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring lesson catalogue/detail/completion/progress/next operations "
            "into the existing Learn workflow. Complete bounded caller "
            "progress and provenance of educational claims; current article "
            "reach does not cover this lesson lifecycle."
        ),
    ),
    _R(
        "fluctara.api.v1.knowledgebase",
        "kb_router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring offline keyword/category/entry search into Learn with clear "
            "source/version metadata. Complete current curated content and "
            "full search/detail UI; a static knowledge entry is not clinical "
            "or scientific validation."
        ),
    ),
    _R(
        "fluctara.api.v1.voice",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Expose the persisted caller regex command "
            "catalogue/history/suggestions through a deliberate command-review "
            "workflow. Wire only explicitly supported client actions and "
            "preserve no-output refusals; parsing text does not execute a "
            "session."
        ),
    ),
    _R(
        "fluctara.api.v1.advancedai",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring recorded patterns, reference biorhythm rules and template "
            "coaching/protocol suggestions into the relevant Wellness/Insight "
            "workflows. Separate tradition/editorial rules from observations "
            "and learned models; no effect follows from a birthdate."
        ),
    ),
    _R(
        "fluctara.api.v1.temporal",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring recorded-channel cycle/trend/correlation and caller "
            "pattern/forecast views into Insight. Preserve shared-channel "
            "versus caller namespaces, write-behind loss and source/time "
            "metadata; a global signal channel is not a private personal "
            "observation."
        ),
    ),
    _R(
        "fluctara.api.v1.cosmic",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.cosmic_lab",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.cosmic_sky",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.learn",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.spaceweather",
        "router",
        _A.INSIGHT,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.spaceweather",
        "compat_router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge the unconsumed space-weather alias with the app's "
            "canonical /api/v1/spaceweather view. Preserve NOAA measurement "
            "freshness, unavailable unmeasured quantities and existing "
            "explicit correlation/recommendation refusals."
        ),
    ),
    _R(
        "fluctara.api.v1.discovery",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring owned dose/washout observations and declared "
            "reproducibility/readiness rules into source-labelled Insight. "
            "Preserve uncalibrated priors and absent physical measurements; "
            "model timing advice is not fitted personal response or efficacy."
        ),
    ),
    _R(
        "fluctara.ws.evs",
        "router",
        _A.INSIGHT,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the actual authenticated EVS stream into the observation "
            "workspace with source/quality/absence labels and bounded "
            "lifecycle. Streamed scorer values require qualified input data; a "
            "connection alone is not verified entrainment."
        ),
    ),
)
"""Complete insight registration classification."""
