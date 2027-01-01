..
   SPDX-License-Identifier: AGPL-3.0-or-later
   Commercial license available
   © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
   © Code 2020–2027 Miroslav Šotek. All rights reserved.
   ORCID: 0009-0009-3560-0851
   Contact: www.anulum.li | protoscience@anulum.li
   Fluctara — Intelligence API

Intelligence, Advanced AI, Personalisation & Predictive Health
===============================================================

Four API groups covering protocol intelligence, AI-driven coaching,
user personalisation, and predictive health analytics, plus the adaptive
protocol compatibility routes.

``/api/v1/intelligence`` — Protocol Intelligence
---------------------------------------------------

**Module:** ``src/fluctara/api/v1/intelligence.py``
**Prefix:** ``/api/v1/intelligence``

Protocol recommendations, session insights, Bayesian optimisation,
effectiveness scoring, and continuous biometric monitoring. Combines
the ``ProtocolRecommender``, ``ProtocolOptimizer``, effectiveness
scorer, and ``ContinuousMonitor``.

REST Endpoints
^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 10 35 20 35

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/recommend``
     - ``limit``, ``projection_minutes``
     - Rank protocols by recent outcomes. ``limit`` accepts 1–200 and
       defaults to 5. Set ``projection_minutes`` to request an EVS estimate
       alongside each result.
   * - GET
     - ``/insights/{session_id}``
     - ---
     - Retrieve AI-generated insights for a specific session. Analyses
       the session outcome and returns observations, strengths, and
       improvement suggestions. 404 if the session is not found.
   * - POST
     - ``/optimize``
     - ``OptimizeRequest``
     - UCB1 bandit over 100 arms spread through the whole 8-parameter
       box, hydrated from the caller's stored outcomes. ``goal`` is one of
       ``maximize_entrainment``, ``maximize_coherence``, ``minimize_time``,
       ``deep_state``, ``quick_recovery``. Returns ``params``, a
       ``rationale`` that says whether it is still exploring,
       ``observed_sessions``, and ``confidence: null`` (nothing is
       calibrated).
   * - POST
     - ``/optimize/adapt``
     - ``AdaptRequest``
     - Real-time adaptation from the caller's own Q-table. Send a
       ``biometric_state`` vector (values in [0, 1]; the first eight are
       used). Returns ``action`` and ``basis``: ``learned`` (the caller's
       best reported parameters for this state), ``exploration`` (a random
       proposal, about one answer in five once the state is learned) or
       ``no_learned_policy`` with ``action: null``. Other accounts'
       outcomes never reach it.
   * - POST
     - ``/optimize/outcome``
     - ``OutcomeRequest``
     - Record an outcome: the ``params`` used, the ``reward`` (>= 0), and
       optionally ``biometric_state`` with ``next_biometric_state``; the
       pair trains the caller's Q-table, the reward updates the caller's
       bandit and is stored per account.
   * - POST
     - ``/effectiveness``
     - ``EffectivenessRequest``
     - Score a session's effectiveness by comparing ``baseline``
       biometrics to ``measurements`` taken during/after the session.
       Optionally specify a ``goal`` (default ``"relaxation"``). Returns
       composite score, sub-scores, and grade.
   * - POST
     - ``/monitor/start``
     - ---
     - Start a continuous monitoring session for the authenticated caller
       (requires ``PUR-BIOMETRIC``). Returns ``status: "started"`` and the
       monitoring ``session_id``.
   * - POST
     - ``/monitor/sample``
     - ``MonitorSampleRequest``
     - Submit a sample with ``session_id``, ``heart_rate``, ``hrv_sdnn``,
       ``hrv_rmssd``, ``stress_level``, ``coherence`` and ``source``.
       Returns threshold ``alerts`` for that sample.
   * - GET
     - ``/monitor/trends/{session_id}``
     - ---
     - Compare the first and last three positive readings for each metric
       with at least six. Returns the direction, percentage change and
       both averages.
   * - GET
     - ``/monitor/state/{session_id}``
     - ---
     - Get the latest values, sample count, trend summaries, elapsed
       seconds and number of unacknowledged alerts.
   * - POST
     - ``/monitor/stop/{session_id}``
     - ---
     - End the session and return its duration, total samples, total
       alerts and trend summaries.

**Biometric choice.** ``/optimize/adapt``, ``/optimize/outcome`` with a
``biometric_state`` or ``next_biometric_state``, ``/monitor/start``,
``/monitor/sample`` and ``/effectiveness`` process reported biometric states (heart rate,
heart-rate variability, stress, coherence), so they need the explicit
``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``
(reason ``missing_grant``); an outcome with only a reward needs no choice.
Withdrawing ``PUR-BIOMETRIC`` drops the Q-table learned from the caller's states
and the caller's monitoring sessions with their samples; bandits learned from
rewards stay. Until 2026-11-19 these routes processed the states without
checking the choice.

**Monitor readings.** Pausing biometric processing or letting the
grant expire blocks access to existing session state, trends and the
final summary. The monitor checks permission again before it returns
a result or saves a change. A refusal returns 403
``privacy_choice_required`` and leaves the pending change unapplied.
After lifting a pause or renewing an expired grant, you can resume
the same session. Withdrawal removes it. A later grant cannot restore
old readings or approve a request that started before withdrawal.
The server marks successful monitor replies ``private, no-store``.

**Request validation.** ``OptimizeRequest.goal`` and ``OutcomeRequest.goal``
accept the five ``OptimizationGoal`` literals (``maximize_entrainment``,
``maximize_coherence``, ``minimize_time``, ``deep_state``,
``quick_recovery``); ``OptimizeRequest`` ignores legacy extra keys such as
``user_id`` in favour of the authenticated bearer token. ``OutcomeRequest``,
``AdaptRequest``, and ``MonitorSampleRequest`` enforce strict finite JSON
numbers (``int`` or ``float``, rejecting booleans, strings, ``NaN``, and
``Infinity``) with HTTP 422. ``OutcomeRequest.params`` requires non-blank
parameter names with finite numeric values (``{}`` is allowed);
``biometric_state`` and ``next_biometric_state`` must be non-empty vectors
supplied together or omitted together. ``MonitorSampleRequest`` requires
non-blank ``session_id`` and ``source`` strings and non-negative finite metric
readings.

Optional session score estimate
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

To estimate the Entrainment Verification Score (EVS) for a planned 20-minute
session, request ``GET /api/v1/intelligence/recommend?projection_minutes=20``.
The duration can range from 5 to 60 minutes. The caller needs both
``PUR-BIOMETRIC`` and ``PUR-PERSONALISE``. A missing choice returns HTTP 403
with ``privacy_choice_required``. Omit the duration to keep the original
response without requesting an estimate.

Each ranked protocol gains an ``evs_projection`` field. Its ``kind`` is
``uncalibrated_session_evs``, ``duration_min`` is the requested duration,
``history_count`` counts the scores used and ``predicted_evs`` estimates a
supplied score on the 0–100 scale. With no eligible scores the field is
``null``. The estimate leaves the ranking and its existing ``confidence``
unchanged. It gives no probability of success or evidence of a health effect.

The rank uses recent outcomes. The estimate uses a separate window of up to
``limit`` recent scored sessions under the same account. Each needs a protocol,
a duration from 5 to 60 minutes and an average EVS supplied through
``PATCH /api/v1/sessions/{session_id}``. Zero counts. Missing or cleared scores
and clinical outcome defaults do not. The server compares session starts in UTC
before selecting the latest scores. It treats dates without an offset as UTC
and ignores unreadable dates and future sessions. The model learns in start
order, uses the account's current time zone and assumes no device bonus. It
keeps no weights between requests. Deleting a session removes it from the
next estimate.
Withdrawing either choice stops estimates. Withdrawing the biometric choice
also clears the stored session scores.

Request Models
^^^^^^^^^^^^^^

**OptimizeRequest:**

.. code-block:: json

   {
     "goal": "maximize_entrainment"
   }

**AdaptRequest:**

.. code-block:: json

   {
     "biometric_state": [68.0, 42.5, 0.35, 0.18]
   }

**OutcomeRequest (intelligence):**

.. code-block:: json

   {
     "goal": "maximize_entrainment",
     "params": {"carrier_hz": 400, "beat_hz": 10, "noise_amp": 0.15},
     "reward": 0.87,
     "biometric_state": [65.0, 48.2, 0.42, 0.22],
     "next_biometric_state": [64.0, 51.0, 0.36, 0.29]
   }

**EffectivenessRequest:**

.. code-block:: json

   {
     "baseline": {"hrv_rmssd": 32.0, "stress_index": 0.7, "alpha_power": 8.0},
     "measurements": {"hrv_rmssd_avg": 48.5, "stress_index_avg": 0.3, "coherence_ratio_avg": 0.6, "completion_pct": 1.0},
     "goal": "relaxation"
   }

Known keys are the fields of ``BiometricBaseline`` (``hrv_rmssd``, ``hrv_sdnn``, ``stress_index``, ``coherence_ratio``,
``alpha_power``, ``theta_power``, ``entrainment_ratio``) and of ``SessionMeasurements`` (``hrv_rmssd_avg``, ``hrv_sdnn_avg``,
``stress_index_avg``, ``coherence_ratio_avg``, ``coherence_peak``, ``alpha_power_avg``, ``theta_power_avg``,
``entrainment_ratio_avg``, ``entrained_pct``, ``completion_pct``, ``pause_count``, ``duration_s``, ``target_duration_s``); other
keys are ignored. A known key must be a finite number and ``pause_count`` a whole one, otherwise the answer is 400
``baseline['<key>'] must be a finite number`` (or ``measurements[...]``, or ``... must be a whole number``). Until
2026-11-21 a ``NaN`` value scored the session 100 and a text value answered 500.

**MonitorSampleRequest:**

.. code-block:: json

   {
     "session_id": "mon_abc123",
     "heart_rate": 68.0,
     "hrv_sdnn": 45.2,
     "hrv_rmssd": 42.5,
     "stress_level": 0.3,
     "coherence": 0.78,
     "source": "polar_h10"
   }

``/api/v1/advancedai`` — Advanced AI & Coaching
--------------------------------------------------

**Module:** ``src/fluctara/api/v1/advancedai.py``
**Prefix:** ``/api/v1/advancedai``

The in-memory ``AdvancedAISuite`` returns configured biorhythm cycle values,
rule-scored recommendations, protocol templates and coaching text. The separate
``ORMModelStore`` records session metadata. Recording an outcome does not train a
model. A recommendation ranks goals by a time-of-day and biorhythm rule
(``heuristic_score``, not an effect size); ``predicted_effectiveness`` is the mean
of the account's last five recorded ratings for the recommended goal
(``effectiveness_basis`` ``own_recorded_ratings``, with ``recorded_ratings``), or
``null`` without any, and ``confidence`` is always ``null`` because nothing is
calibrated. Coaching lines are supportive wording and state no outcome figures or
physiological mechanisms. The ``/api/v3/advanced-ai/recommend`` compatibility route
follows the same rule: the mean of the account's recorded outcomes, or ``null``.
Account-specific operations take identity from the authenticated token;
request bodies and paths do not select another account. The style list is public.

``GET /api/v3/advanced-ai/status`` requires sign-in and returns the service
features and configured provider. Both counts refer to the signed-in account.
``users_with_biorhythm`` is 1 when the account has a stored birth date.
``users_with_patterns`` is 1 when the account has learned patterns.
Each field is 0 when its record is absent. These counts reflect the birth date
and goal ratings, so they remain available during biometric erasure.
While erasure is pending, ``GET /api/v3/advanced-ai/learn/patterns/{user_id}``
returns HTTP 503 with ``consent_cleanup_pending``. Once erasure finishes,
ratings remain available. Renewing consent does not restore old readings.

Under ``/api/v3/advanced-ai``, the mean and the list of ratings for each
goal use the account's last 16 recorded outcomes across all goals. A
goal disappears from learned patterns when its last outcome expires.
An outcome over 64 KiB of UTF-8 JSON returns 422 and leaves the earlier
ratings intact.

**Coach status.** ``GET /api/v2/coach/status`` reports service capabilities
and two counts for the signed-in account. ``user_count`` is 1 if the account
has a coach profile and 0 otherwise. ``session_count`` includes the account's
retained v2 and v3 sessions, even if it has no profile. Reading status
does not create a profile.

**Biometric choice.** Both protocol generators require explicit ``PUR-BIOMETRIC``
consent for a supplied ``current_state`` object, including an empty object. Omit it
or send ``null`` for a template without state hints. A goal and experience level
alone need no biometric consent. In v1 the server checks the choice before
converting reported stress and fatigue. Generation does not save these values
or the resulting adjustments to learning history.

The choice also applies to v1 recommendations with ``biometrics`` and to v3
recommendations with ``current_biometrics``,
``POST /api/v3/advanced-ai/protocol/real-time-adjust`` and
outcomes recorded with ``biometrics``. Without a grant the server returns HTTP
403 with ``privacy_choice_required`` and reason ``missing_grant``. Withdrawing
consent removes the readings from the caller's recorded outcomes and keeps
the outcomes.

REST Endpoints
^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 10 40 50

   * - Method
     - Path
     - Result
   * - POST
     - ``/biorhythm/set-birthdate``
     - Store the caller's ``birth_date`` for cycle calculations.
   * - GET
     - ``/biorhythm``
     - Caller cycle values for optional ``target_date``, by default today; 404
       without a birth date. Today is the day in the account's time zone, or in
       UTC without one.
   * - GET
     - ``/biorhythm/forecast``
     - Caller forecast for ``days`` (default 7); 404 without a birth date.
   * - POST
     - ``/recommend``
     - Rule-ranked goal, protocol, score, factors and reasoning.
   * - POST
     - ``/protocol/generate``
     - Configured template adjusted by supplied hints.
   * - POST
     - ``/learn/session``
     - Record ``goal``, ``protocol``, ``effectiveness`` 0–1 and positive integer
       ``duration``.
   * - GET
     - ``/learn/patterns``
     - Caller history count and goal frequencies.
   * - POST
     - ``/coach/chat``
     - Configured text for the message and selected style.
   * - GET
     - ``/coach/styles``
     - ``encouraging``, ``analytical``, ``meditative``, ``scientific``, ``holistic``.

Numeric hints and refusals
^^^^^^^^^^^^^^^^^^^^^^^^^^

``biometrics.hrv`` in ``/recommend`` and ``current_state.stress_level`` /
``current_state.fatigue_level`` in ``/protocol/generate`` retain numeric-string
and boolean conversion compatibility. Hints must convert to finite floats; this
check does not add a clinical range or convert the caller's units.
A malformed hint returns 400 with ``'<field>' must be numeric``; an overflowing
or nonfinite hint returns 400 with ``'<field>' must be finite``. These are
messages authored for the three named fields; interpreter/parser details are not
returned. Other unexpected faults retain generic server errors. Outer
request-shape/date, style and learning-range validation retain framework 422
responses.

Rejected recommendation/generation requests do not append learning history.
After correcting a hint, retry the same operation. No migration or operator
configuration change is required. Reverting response validation retains existing
session metadata and account ownership.

Request examples
^^^^^^^^^^^^^^^^

.. code-block:: json

   {"birth_date": "1990-05-15"}

.. code-block:: json

   {
     "goal": "focus",
     "user_profile": {"experience_level": "intermediate"},
     "current_state": {"stress_level": "8", "fatigue_level": 5}
   }

.. code-block:: json

   {
     "message": "I would like a quiet reflection",
     "style": "meditative",
     "context": {"recent_sessions": 3}
   }

``/api/v1/personalization`` — Personalization & Questionnaires
----------------------------------------------------------------

**Module:** ``src/fluctara/api/v1/personalization.py``
**Prefix:** ``/api/v1/personalization``

Generate personalised protocol parameters based on user profiles,
validate audio parameters against safety constraints, check
contraindications, and manage research-backed questionnaires.

Use GET ``/contraindications`` to list the five public IDs. Send a JSON
object such as ``{"conditions": {"pacemaker": true}}`` to POST
``/contraindications``. Unknown IDs, extra top-level fields and non-boolean
flags return 422. The OpenAPI schema lists all accepted IDs, including
the research keys. A positive flag wins when both spellings are present.

The public IDs ``pacemaker`` and ``psychiatric`` map to ``cardiac_pacemaker``
and ``psychiatric_disorder``. The research screen returns the first absolute
warning with ``safe=false``. Relative flags such as ``pregnancy`` and
``psychiatric`` can return warnings with ``safe=true``. The public IDs
``epilepsy`` and ``heart_condition`` require review and set ``safe=false``.
Always display the warnings. The result is a software screening flag
and provides no medical clearance.

For PATCH ``/profile`` and POST ``/personalize``, use JSON booleans for
``has_epilepsy``, ``has_pacemaker``, ``has_heart_condition``, ``is_pregnant``
and ``has_psychiatric_condition``. The profile patch also accepts null
to clear a flag. GET ``/validate`` reports ``valid=false`` for any active
profile flag. GET ``/recommend`` includes the corresponding safety notes.

REST Endpoints
^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 10 40 22 28

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/personalize``
     - ``PersonalizeRequest``
     - Generate a personalised protocol profile. Factors include
       ``intent`` (e.g. ``"relaxation"``, ``"focus"``),
       ``duration_min`` (5--120), ``current_hour``, ``age``,
       ``iaf_hz`` (individual alpha frequency, 7--14 Hz),
       ``chronotype``, ``dosha``, ``experience_sessions``,
       ``sound_sensitivity`` (0--1), and medical flags
       (``has_epilepsy``, ``has_pacemaker``, etc.).
   * - GET
     - ``/research-presets``
     - ---
     - List all evidence-based parameter presets with citations and
       confidence levels.
   * - GET
     - ``/research-presets/{preset_id}``
     - ---
     - Retrieve a specific research preset by ID. 404 if not found.
   * - POST
     - ``/validate``
     - ``ValidateRequest``
     - Validate a ``carrier_hz`` and ``beat_hz`` combination against
       safety and efficacy bounds. Returns ``valid`` flag and any
       ``warnings``. Negative or non-finite frequencies are refused
       with 422; a beat below 0.1 Hz, the generators' minimum, is
       reported invalid.
   * - POST
     - ``/contraindications``
     - ``ContraindicationRequest``
     - Check a set of medical conditions for contraindications. Pass a
       dict of ``{condition: bool}`` flags. Returns ``safe`` flag and
       any ``warnings`` about parameter restrictions.
   * - GET
     - ``/questionnaires``
     - ---
     - List available questionnaire templates. Returns ID, name, timing
       (pre/post/both), and question count for each template.
   * - GET
     - ``/questionnaires/{template_id}``
     - ---
     - Retrieve a full questionnaire template including all questions
       with types, options, and validation rules. 404 if not found.
   * - POST
     - ``/questionnaires/submit``
     - ``SubmitQuestionnaireRequest``
     - Save answers with a template ID, responses and optional session ID and timing.
   * - POST
     - ``/questionnaires/responses``
     - ``SubmitQuestionnaireRequest``
     - Save answers under the same consent and ownership rules.
   * - GET
     - ``/questionnaires/responses``
     - ---
     - Read your answers. Filter by session ID or template ID and limit the result to 1–500 rows.
   * - GET
     - ``/questionnaires/responses/{session_id}``
     - ---
     - Read your answers for one session. A session with no answers of yours returns an empty list.
   * - GET
     - ``/questionnaires/recommended-battery``
     - ---
     - Recommend pre/post templates from up to 20 recent answers, optionally for one session.

**Questionnaire consent.** You can browse templates without granting biometric consent. Saving personal answers requires an explicit ``PUR-BIOMETRIC`` choice. Both submission paths use the signed-in account. A session ID links answers and may be shared across accounts. It never selects another person's records.

History and the recommended battery require permission to use stored answers. A missing or withdrawn choice returns HTTP 403. Withdrawing the choice removes the account's linked and unlinked answers. Granting it again starts with empty history and the default pre/post battery. This choice does not enrol anyone in a study.

Request Models
^^^^^^^^^^^^^^

**PersonalizeRequest:**

.. code-block:: json

   {
     "user_id": "user_42",
     "intent": "focus",
     "duration_min": 25.0,
     "current_hour": 14,
     "age": 35,
     "iaf_hz": 10.2,
     "chronotype": "morning",
     "experience_sessions": 50,
     "sound_sensitivity": 0.3,
     "has_epilepsy": false
   }

**ValidateRequest:**

.. code-block:: json

   {
     "carrier_hz": 400.0,
     "beat_hz": 10.0
   }

**SubmitQuestionnaireRequest:**

.. code-block:: json

   {
     "template_id": "pre_session_v1",
     "responses": {"mood_baseline": 7},
     "session_id": "sess_abc123"
   }

``/api/v1/predictive`` — Predictive Health
------------------------------------------

**Module:** ``src/fluctara/api/v1/predictive.py``
**Prefix:** ``/api/v1/predictive``

Readings of registered health metrics, their trends, a trend-based risk rule,
per-day forecasts, interventions and research cohorts, stored by
``ORMPredictiveHealthStore``. Every route acts on the signed-in account; the
``/{path_user_id}`` aliases ignore the path id. Cohort definitions and the
population summary cover many accounts and require the operator role
(``FLUCTARA_OPERATOR_USERS``); cohort membership is each account's own.

Metrics
^^^^^^^

The registry (``src/fluctara/predictive/metrics.py``) is the only vocabulary:
any other ``metric_type`` is refused with 422 when recording, reading, or asking
for a trend or forecast. Each metric's direction words its trends; it is not a
clinical judgement of a value. Directions and thresholds follow the continuous
monitor.

.. list-table::
   :header-rows: 1
   :widths: 30 20 30 20

   * - ``metric_type``
     - Unit
     - Direction
     - Significant change
   * - ``evs_score``
     - points
     - higher is better
     - 5 %
   * - ``hrv_rmssd``
     - ms
     - higher is better
     - 5 %
   * - ``hrv_coherence``
     - ratio
     - higher is better
     - 5 %
   * - ``heart_rate``
     - bpm
     - lower is better
     - 3 %
   * - ``sleep_score``
     - points
     - higher is better
     - 5 %
   * - ``stress_index``
     - points
     - lower is better
     - 5 %
   * - ``mood_score``
     - points
     - higher is better
     - 5 %
   * - ``focus_score``
     - points
     - higher is better
     - 5 %
   * - ``pain_level``
     - points
     - lower is better
     - 5 %
   * - ``session_duration``
     - seconds
     - neutral
     - 5 %
   * - ``adaptation_count``
     - count
     - neutral
     - 5 %

**Trend** (``src/fluctara/predictive/trends.py``): a least-squares line through
the last ``window`` readings in recorded order; ``change_pct`` is the fitted
change across them as a percentage of their mean. At least the significant
change is ``improving`` or ``declining`` (by direction) or
``rising``/``falling`` (neutral); otherwise ``stable``. Fewer than two readings
are ``stable`` with ``change_pct: null``.

**Risk rule:** among metrics with a direction and at least two readings, the
share whose trend over the last 14 readings is ``declining`` sets
``overall_risk``: below 0.3 ``low``, from 0.3 ``moderate``, from 0.5 ``high``,
from 0.8 ``critical``. The answer carries ``factors`` (declining metrics),
``declining_share``, ``metrics_assessed`` and ``basis``, which states that this
is a rule over recorded trends, not a clinical risk assessment.

**Forecast:** a least-squares line through the last 30 readings against
recording time in days, extrapolated to each day after the last reading. It
needs 3 readings spanning at least one day, otherwise ``predicted_values`` is
empty. There is no interval and no bound on the values.

REST Endpoints
^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request
     - Description
   * - GET
     - ``/metrics``
     - ---
     - The registry: ``id``, ``name``, ``unit``, ``direction`` per metric.
   * - POST
     - ``/metrics``
     - ``MetricRequest``
     - Record a reading for the caller: ``metric_type`` (registered), finite
       ``value``, optional ``source`` (at most 64 characters). The answer
       carries the registered ``unit`` and ``recorded_at``.
   * - GET
     - ``/metrics/{path_user_id}``
     - ``metric_type``, ``limit`` (1–1000,
       default 100)
     - The caller's readings, newest first; the type filter applies before the
       limit.
   * - GET
     - ``/trends/{metric_type}`` and
       ``/trends/{path_user_id}/{metric_type}``
     - ``window`` (2–365, default 14)
     - ``metric_type``, ``direction``, ``trend``, ``slope`` (per reading),
       ``change_pct``, ``sample_size``.
   * - POST
     - ``/risk``
     - ---
     - Apply the risk rule to the caller and store the result with
       ``assessed_at``.
   * - GET
     - ``/risk`` and ``/risk/{path_user_id}``
     - ---
     - The caller's stored result, or ``null`` before an assessment.
   * - GET
     - ``/forecast/{metric_type}`` and
       ``/forecast/{path_user_id}/{metric_type}``
     - ``horizon_days`` (1–90, default 7)
     - ``predicted_values`` (one per day), ``trend``, ``slope_per_day``,
       ``samples_used``, ``span_days``, ``forecast_from`` (UTC instant of the
       last reading used, or ``null``), ``method``.
   * - POST
     - ``/cohorts``
     - ``CohortRequest``
     - Operator role. Define an empty cohort: ``name`` (1–128 characters),
       ``description`` (at most 2 000) and optional ``criteria`` (at most
       64 keys).
   * - GET
     - ``/cohorts``
     - ---
     - Operator role. List every cohort with its member ids.
   * - GET
     - ``/cohorts/{cohort_id}``
     - ---
     - Operator role. Retrieve a cohort with its member ids. 404 if not
       found.
   * - POST
     - ``/cohorts/{cohort_id}/members``
     - ``CohortMemberRequest`` (optional)
     - Enrol the caller. A ``user_id`` naming another account is refused
       with 403, for operators too. Answers ``cohort_id``, ``name``,
       ``description``, ``member_count`` and ``is_member``, never other
       members' ids. 404 if the cohort does not exist.
   * - DELETE
     - ``/cohorts/{cohort_id}/members``
     - ---
     - Withdraw the caller; answers like enrolment. 404 if the cohort does
       not exist.
   * - POST
     - ``/interventions``
     - ``InterventionRequest``
     - Propose an intervention owned by the caller (``name``, optional
       ``description``); status ``proposed``.
   * - GET
     - ``/interventions``
     - ``status``
     - The caller's interventions, optionally in one status (``proposed``,
       ``active``, ``completed``, ``cancelled``).
   * - GET
     - ``/interventions/{intervention_id}``
     - ---
     - One of the caller's interventions; a foreign or unknown id is 404.
   * - POST
     - ``/interventions/{intervention_id}/start``
     - ---
     - Mark it ``active``; foreign or unknown id 404.
   * - POST
     - ``/interventions/{intervention_id}/complete``
     - ``EffectivenessRequest``
     - Mark it ``completed`` with ``effectiveness`` 0–1; foreign or unknown
       id 404.
   * - POST
     - ``/interventions/{intervention_id}/cancel``
     - ---
     - Mark it ``cancelled``; foreign or unknown id 404.
   * - GET
     - ``/population``
     - ---
     - Operator role. Account count, risk distribution, the mean of each
       registered metric and active interventions across every account.

Request Models
^^^^^^^^^^^^^^

**MetricRequest:**

.. code-block:: json

   {
     "metric_type": "hrv_rmssd",
     "value": 48.5,
     "source": "chest strap"
   }

**CohortRequest:**

.. code-block:: json

   {
     "name": "High Stress Cohort",
     "description": "Accounts with stress index above 70 for 14 days",
     "criteria": {"stress_index_min": 70, "min_days": 14}
   }

**InterventionRequest:**

.. code-block:: json

   {
     "name": "Evening Relaxation Protocol",
     "description": "4-week programme with daily 20-min alpha sessions"
   }

**EffectivenessRequest:**

.. code-block:: json

   {
     "effectiveness": 0.82
   }

``/api/v2/phase14/adaptive`` — Adaptive Protocol Compatibility
--------------------------------------------------------------

**Module:** ``src/fluctara/api/v1/adaptiveprotocolcompat.py`` **Prefix:**
``/api/v2/phase14/adaptive``

The CCW Standalone adaptive protocol routes: ``GET /profile/{id}``, ``GET
/insights/{id}``, ``POST /optimize``, ``POST /generate``, ``GET
/recommend/{id}``, ``POST /record-session``, ``GET /export/{id}`` and ``POST
/import``. Identity always comes from the bearer token; path and body user ids
are ignored. Profiles, session history and optimiser observations are stored
and survive a restart. A session's parameters are settings and its modality
scores rate modalities: an extra parameter (at any depth) or a modality named
like a body reading is refused with 422 (since 2026-11-21).

Scores (entrainment, coherence, comfort, rating and modality scores) are sent
as ratios (0–1) or percentages (above 1, up to 100); 1.0 means 100 %. Insights
report percentages whatever unit the sessions used. Optimiser scores clamp each
percentage to 0–100 on both backends, as the compiled engine does. Morning,
afternoon and evening are UTC hours (05–12, 12–18, otherwise).

Validation (422 before the service): ``goal`` is one of
``maximize_entrainment``, ``minimize_time``, ``maximize_coherence``,
``balance_comfort``, ``deep_state``, ``quick_recovery``; ``duration_minutes``
is above 0 and at most 1440; session scores are 0–100; the known ``parameters``
stay within the optimiser's bounds (``intensity`` 0.1–1, ``ramp_duration``
10–120 s, ``frequency_offset`` ±2 Hz, ``adaptation_rate`` 0.01–0.5,
``phase_duration_multiplier`` 0.5–2) and ``alpha_peak`` within 5–15 Hz, while
unknown parameter keys are kept as sent; ``max_modalities`` is 1–11; an
imported profile keeps the exported types and ranges (effectiveness values 0–1,
alpha frequency 5–15 Hz, a known response pattern, an ISO timestamp). An import
without profile fields returns ``success: false``.

Modality recommendations add each modality's effectiveness, a target-state
bonus and synergy with the three best modalities scored before it, in catalogue
order, as the original did; the order therefore affects which synergies count.

``/api/v2/monitor`` — Continuous Monitor Compatibility
------------------------------------------------------

**Module:** ``src/fluctara/api/v1/monitorcompat.py`` **Prefix:**
``/api/v2/monitor``

The CCW Standalone continuous monitor routes: ``GET /status``, ``POST
/session/start``, ``POST /session/{id}/sample``, ``GET /session/{id}/state``,
``POST /session/{id}/stop``, ``POST
/session/{id}/alert/{alert_id}/acknowledge``, ``POST /baseline``, ``GET
/baseline/{id}`` and ``POST /baseline/calculate``. Identity comes from the
bearer token; a session of another user answers 404 like a missing one, and
the path user of ``GET /baseline/{id}`` is ignored. Sessions and baselines
live in the serving process and do not survive a restart.

``GET /status`` counts only the signed-in account's data. ``active_sessions``
counts sessions still running. ``total_sessions`` also includes completed
sessions until they are removed. ``baselines_stored`` is 1 if the account has
a baseline and 0 otherwise. Withdrawing biometric consent clears all three
counts for that account.

The same biometric choice covers retained session details, baselines,
alert acknowledgements and the final summary. A pause or expired grant
blocks access while keeping the session. Restore permission to continue.
If a request loses permission while it runs, the monitor returns 403
``privacy_choice_required`` and discards its pending change. After
withdrawal, start a new session with a new grant. The ordinary counts
and empty lookups remain available. Successful monitor responses carry
``Cache-Control: private, no-store``.

Opening Bio Monitor fetches the active session count. An available service
can report zero. The panel clears the previous count while loading, on
leaving the panel and when another tab changes the sign-in token.
If the request fails, the panel shows Unavailable and leaves the count
unknown. Reopen Bio Monitor to retry.

Choose Start to open a manual session for the signed-in account. Each
submission needs a heart rate in bpm and heart rate variability as SDNN
in milliseconds. The panel reads the server's current averages and recent
alerts every two seconds. Coherence can be an estimate.

Save baseline replaces the account baseline using the most recent 10,000
accepted readings at most from this visit. The server uses defaults for
fields the form does not collect. Leaving the panel clears its readings
and baseline history from the page. Returning to the panel in the same
tab resumes the session view. Stop ends the session. If the connection
fails before confirmation, retry Stop. Repeating it returns the same
completed session.

Validation (422 before the service): ``sources`` lists one to five of
``apple_watch``, ``garmin``, ``whoop``, ``eeg`` and ``manual``; values are
finite, with heart rate 20–300 bpm, SDNN, RMSSD and their baseline deviations
0–1000 ms, heart-rate deviation 0–300 bpm, stress and coherence 0–100 and
breathing 0–80 per minute. A baseline calculation reads at most 10 000
historical samples and ignores fields other than ``hrv_sdnn``, ``heart_rate``
and ``stress_level``. A text value such as ``"nan"`` in the history used to
produce a NaN baseline, which returned invalid JSON and derived a stress of
100 for every later sample.

Limits (409): a user runs at most three active sessions and keeps at most 20
sessions, the oldest completed ones being forgotten first; a session holds at
most 21 600 samples (six hours at one a second); a completed session accepts
no further samples, which previously stored the sample and then failed with
500. Stopping a completed session returns it unchanged, and an alert can still
be acknowledged after its session is completed.

Means and standard deviations use the compiled engine when it is installed and
exact Python forms of its arithmetic otherwise, so thresholds and trends are
identical on both backends.

**Biometric choice.** Heart rate, heart-rate variability, stress, coherence
and breathing readings are biometric, so ``POST /session/start``, ``POST
/session/{id}/sample``, ``POST /baseline`` and ``POST /baseline/calculate``
need the explicit ``PUR-BIOMETRIC`` choice and otherwise answer 403
``privacy_choice_required`` (reason ``missing_grant``) without storing
anything. Withdrawing ``PUR-BIOMETRIC`` drops the caller's sessions with their
samples and alerts, and the caller's baseline; other accounts keep theirs.
Until 2026-11-19 these routes stored the readings without checking the choice
and kept them after a withdrawal.

``/api/v2/effectiveness`` — Objective effectiveness compatibility
-----------------------------------------------------------------

**Modules:** ``src/fluctara/api/v1/effectiveness.py``,
``src/fluctara/api/v1/effectiveness_compat.py``

``GET /metrics``, ``/levels`` and ``/goals`` describe the scoring.
``POST /baseline`` stores the caller's resting heart rate, HRV, stress,
coherence and EEG band values; ``GET /baseline/{id}`` and
``GET /statistics/{id}`` serve the caller's own (the path user is ignored).
``POST /calculate`` scores a session from its measurements against that
baseline and ``GET /session/{id}`` reads a score; a score is kept under the
caller and the session id, so another account's session id answers 404 like a
missing one. Baselines and scores live in the serving process.

Each account retains one baseline and up to 16 session scores.
Calculating a score again replaces it and moves that ID to the newest
place. A seventeenth distinct session retires the oldest score.
Statistics use the retained scores. A baseline or score over 64 KiB
of UTF-8 JSON returns 422 before replacement.

**Biometric choice.** Saving a baseline and calculating a score require
the account's ``PUR-BIOMETRIC`` permission. Reading saved values and statistics
requires permission to use them. Without a grant, the two writes return
403 ``privacy_choice_required`` with reason ``missing_grant``. A pause
(``restricted``) or an expired grant (``expired``) also returns 403 for
requests that use retained measurements. Resuming or renewing permission
makes them available again.

A request that loses permission before it completes cannot replace a
baseline, change the order of scores or retire an older result. If you
withdraw consent and grant it again during the request, the server may
return 403 with reason ``choice_changed``. Withdrawal removes the account's
baseline and scores. A new grant starts with an empty history.

With no retained data you can still check that the baseline is absent
(``has_baseline`` is false), that a session score is missing (404) and that
the statistics have a ``session_count`` of zero. Metric, level and goal
definitions remain available. Responses containing measurements carry
``Cache-Control: private, no-store``.

Before 19 November 2026, both write operations accepted measurements
without checking the biometric choice.

``/api/v2/adaptive`` — Adaptive session compatibility
-----------------------------------------------------

Sessions belong to the signed-in account and live in the serving process.
``GET /status`` reports only the signed-in account's unfinished sessions
in ``active_sessions``. A session counts from creation until it is stopped
or removed. Replacing a session with the same identifier still counts once.
``GET /frequency-bands`` lists the available bands and targets.

``POST /session/create`` starts a new record for the caller or replaces
their record with the same ``session_id``. Use a positive ``target_frequency``
and a supported ``target_band``. The identifier must fit in one URL path
segment. Empty strings, ``.``, ``..``, slashes and ASCII control characters
return 422 before any session is created. Encode the identifier when
building the URL. For example, use ``alfa%20%C4%8D.%201`` for ``alfa č. 1``.
The path selects the session even when a request body includes an id.

- ``POST /session/{session_id}/start`` begins ramping up.
- ``POST /session/{session_id}/baseline`` accepts EEG snapshots or simulates
  four readings per second for 1 to 300 seconds (default 30).
- ``POST /session/{session_id}/sample`` analyses a reading or simulates one.
- ``GET /session/{session_id}/state`` returns progress without raw EEG history.
- ``PUT /session/{session_id}/responsiveness`` sets the simulator level from
  zero to one.
- ``POST /session/{session_id}/stop`` marks the session complete and returns
  a summary with up to ten recent adaptation decisions.

The first stop fixes the duration in both the summary and the session state.
Repeating ``/stop`` returns the same summary. A reading already being recorded
finishes before the stop. Later requests to start, set responsiveness, record
a baseline or submit a sample return HTTP 409 after the usual consent and
ownership checks. To start again, use ``POST /session/create``. Reusing the
identifier replaces the stopped session with a fresh one.

The default source is deterministic simulated EEG. External samples do
not establish clinical efficacy or authorise a physical output.

Malformed interpreted band powers, dominant frequency or signal quality return
400 with exactly ``EEG sample values must be finite numbers.`` Numeric strings
remain accepted when finite. Nonfinite values and overflowing positive
band-power totals are refused before state changes. A baseline batch is
validated in full before replacing the old baseline. Empty samples keep the
existing simulator behaviour; all-zero powers keep the equal-power fallback.
Unsupported bands retain the authored 400 message
``Unsupported target band: <band>``. Missing and foreign sessions both return
404 with ``Adaptive session not found.`` Outer request-shape, range and
adaptation-mode validation deliberately retain framework 422 responses.
Unexpected internal faults remain generic server errors. No hardware or
production authorisation is added by accepting a sample.

**Biometric choice.** ``POST /session/{session_id}/baseline``
with ``eeg_samples`` and ``POST /session/{session_id}/sample``
with ``eeg_data`` process EEG supplied by the client. Both require explicit
``PUR-BIOMETRIC`` consent. Without it the server returns HTTP 403
``privacy_choice_required`` (reason ``missing_grant``); the simulated path
needs no choice. Withdrawing ``PUR-BIOMETRIC`` drops the caller's adaptive
sessions: a session can mix simulated and supplied snapshots, so the whole
session goes. Until 2026-11-19 supplied EEG was taken without checking the
choice.

Source Files
------------

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - Intelligence routes
     - ``src/fluctara/api/v1/intelligence.py``
   * - Protocol recommender
     - ``src/fluctara/intelligence/recommender.py``
   * - Session score projection
     - ``src/fluctara/intelligence/session_projection.py``
   * - Protocol optimiser
     - ``src/fluctara/intelligence/optimizer.py``
   * - Effectiveness scorer
     - ``src/fluctara/intelligence/effectiveness.py``
   * - Continuous monitor
     - ``src/fluctara/intelligence/monitor.py``
   * - Monitor compatibility
     - ``src/fluctara/intelligence/continuous_monitor_compat.py``
   * - Advanced AI routes
     - ``src/fluctara/api/v1/advancedai.py``
   * - Advanced AI suite
     - ``src/fluctara/advancedai/suite.py``
   * - Advanced AI ORM model store
     - ``src/fluctara/advancedai/orm_models.py``
   * - Personalisation routes
     - ``src/fluctara/api/v1/personalization.py``
   * - Resonance profile builder
     - ``src/fluctara/personalization/profile_builder.py``
   * - Questionnaire manager
     - ``src/fluctara/personalization/orm_questionnaire.py``
   * - Research parameters
     - ``src/fluctara/personalization/research_params.py``
   * - Predictive routes
     - ``src/fluctara/api/v1/predictive.py``
   * - Predictive ORM store
     - ``src/fluctara/predictive/orm_store.py``
   * - Predictive metric registry
     - ``src/fluctara/predictive/metrics.py``
   * - Predictive trend rules
     - ``src/fluctara/predictive/trends.py``
   * - Adaptive compatibility routes
     - ``src/fluctara/api/v1/adaptiveprotocolcompat.py``
   * - Adaptive compatibility service
     - ``src/fluctara/intelligence/adaptive_compat.py``
   * - Adaptive persistence
     - ``src/fluctara/intelligence/adaptive_persistence.py``

ARSIS observation provenance
----------------------------

On both ARSIS versions and the Predictor alias, ``GET /status`` reports
``users`` as 1 if the signed-in account has a profile loaded in this
process and 0 otherwise. ``tracked_sessions`` counts sessions for that
profile alone. A cold profile gives zero for both counts and HTTP 200,
even if saved history exists. Reading status neither loads nor creates
a profile. Readiness and catalogue sizes remain service-wide.

The ``/api/v1/arsis`` and ``/api/v2/arsis`` operations and
``/api/v2/predictor`` compatibility aliases share one metadata/observation
service. ``session/record`` persists reported controls and completion with
``observation_source=session_metadata``; it creates no clinical EVS or HRV.
Rating routes always record ``user_rating``. The completed-session feed records
``session_evs`` with its original session reference and server recording time.
EVS is supplied session data, not independently validated device measurement or
causal benefit. These sources and legacy unknown scores remain separate.

**Local time (since 2026-11-26).** Time-of-day choices (the time bucket and the
default goal) use the account's local hour in its IANA time zone.

- The zone is the ``time_zone`` account preference
  (``PATCH /api/v1/auth/preferences``). The app sets it to the browser's zone
  at first use and offers a control to change it.
- Without one the hour is UTC.
- Responses name the ``time_zone`` and the ``local_time`` used, so a
  daylight-saving change is resolved by the instant.
- Earlier versions always used the UTC hour.

Recommendations have ``confidence_kind=editorial_rank`` and equal
``rank_score``/compatibility ``confidence``. ``expected_effectiveness`` and
``readiness_score`` are null; there is no qualified predictor. Missing context
remains absent and supplied zeros survive. Context labels, scheduling tags,
traditional labels and declared frequencies establish no diagnosis, efficacy or
actual stimulation delivery. On the predictor alias, a recommendation with
``biometrics`` needs the explicit ``PUR-BIOMETRIC`` choice (403
``privacy_choice_required`` without it, since 2026-11-19); on the
``/api/v1/arsis`` and ``/api/v2/arsis`` recommendation paths, a context that
supplies any value (HRV, heart rate, stress, recovery, sleep or body battery)
needs it too, and an empty context needs none (since 2026-11-22).

Statistics return ``score_summaries`` with source-specific ``samples`` and
``mean`` (null for empty sources). ``average_effectiveness`` is solely the
sourced user-rating mean, labelled ``average_effectiveness_source=user_rating``;
without such ratings it is null. Old ``effectiveness_scores`` and outcome
snapshots remain unchanged and unverified, excluded from ARSIS ranks.
Loaded snapshots preserve their original JSON, including unknown and omitted
owner fields. Typed ``ARSISUserProfile.outcomes`` objects are compatibility
views; editing those views does not edit legacy snapshots. New sourced
observations use the recording methods.

The same-owner ``/api/v2/arsis-closedloop`` bridge uses available loop components
and labels derived stress/recovery context ``closedloop_derived``. Missing
components are not replaced by nominal HRV/heart-rate constants. Manual
application without observations uses a nonphysiological ``manual_apply``
event. Its ratings are subjective and its automation thresholds are editorial.
Unassociated bridge ratings remain in process memory; ``persisted_to_arsis``
declares whether an associated rating reached the durable ARSIS profile.
An associated profile write failure advances neither the durable rating series
nor the bridge's reported in-memory rating mean.

**Biometric choice for the loop.** The loop under ``/api/v2/closedloop``
(``POST /start``, ``POST /stop``, ``POST /ingest``, ``GET /status``,
``GET /parameters``, ``POST /aggressiveness/{value}``, the adaptation and
signature histories and ``GET /rules``) calibrates on and adapts to the
caller's heart-rate, heart-rate-variability, coherence, breathing, EEG band,
skin, temperature and glucose readings. ``POST /start`` and ``POST /ingest``
therefore need the explicit ``PUR-BIOMETRIC`` choice and otherwise answer 403
``privacy_choice_required`` (reason ``missing_grant``). Withdrawing
``PUR-BIOMETRIC`` drops the caller's loop with its baseline and signature
history, and stops and drops the caller's ``/api/v2/arsis-closedloop`` bridge
with the adaptation results it recorded, which carry the triggering values.
Until 2026-11-19 the loop took readings without checking the choice and kept
them after a withdrawal.

**Calibration inputs.** A valid ``POST /start`` replaces the current loop.
Use 0.1–100 Hz for ``initial_frequency`` and 0.1–1 for both ``initial_amplitude``
and ``aggressiveness``. Send JSON numbers and a boolean for ``verification_enabled``.
Both request bodies reject unknown keys and numeric strings.

Each ``POST /ingest`` needs at least one non-null reading. A zero counts.
Device and quality alone do not advance calibration. Use a nonblank
``source_device`` and keep ``quality_score`` and ``coherence`` in [0, 1].
Temperature may be signed. Other readings must be nonnegative.
All numbers must be finite. The schema caps unscaled nonnegative readings
to prevent overflow when summing the 300-sample buffer.

Invalid bodies return 422 without replacing the loop or adding a sample.
Calibration ends after 30 accepted samples. The tuning route
``POST /aggressiveness/{value}`` returns 400 outside 0.1–1, including NaN.

File-backed outcome trackers add separate ``arsis_synthetic_outcomes``
annotations for exact ID/owner/protocol/duration links in the existing sibling
ARSIS profile database. Known fabricated rows are excluded from clinical
retrieval/list/compliance and intelligence reads; original rows are retained.
Restart trackers after restoring historical databases. Missing profile links
remain unknown; unannotated outcomes are not thereby validated measurements.

Public Python imports from ``fluctara.intelligence.arsis`` remain available.
Obsolete clinical tracker/recommender injection is retired. Python and the
existing Rust/PyO3 mean kernel preserve equal-weight arithmetic semantics.

.. automodule:: fluctara.intelligence.arsis
   :members: ARSISService, get_arsis_service

.. automodule:: fluctara.intelligence.arsis_observations
   :members: ScoreSource, ScoreObservation, mean_score

.. automodule:: fluctara.intelligence.arsis_context
   :members: normalise_goal, time_bucket, infer_state, select_goal, biometric_goal_bonus

Restorable editorial preferences
--------------------------------

``GET /api/v1/arsis/preferences`` returns ``status: ok``, authenticated
``user_id`` and ordered ``preferred_goals``, ``circadian_preferences`` and
``sensitivity_profile``. A first read saves no profile row. The response is an
independent deep snapshot. The hidden v2 GET alias shares this contract. POST
updates preserve existing map merging and goal normalisation; scalar values
must be finite and unknown scheduling JSON remains opaque.

See :ref:`arsis-editorial-listening` for explicit listening admission, raw tone
interpretation, submitted metadata, subjective ratings and source-labelled history.


Session EVS provenance, sensitivity profiles and read-only status
-----------------------------------------------------------------

``ARSISService.get_recommendations`` blends ``ScoreSource.SESSION_EVS`` (weight ``0.7``)
with ``ScoreSource.USER_RATING`` (weight ``1.0``) while keeping ``score_summaries``
source-separated and excluding legacy unverified rows. Each recommendation emits
``parameters.history_provenance`` and explicit source-attributed reasoning. Stored
``sensitivity_profile`` preferences (``max_frequency_hz``, ``high_frequency_sensitivity``,
``gamma_sensitivity``) reduce editorial rank for protocols above preferred frequency bounds.
Read-only ``GET /api/v2/arsis-closedloop/status`` queries inspect state via
``get_arsis_closedloop_status`` without allocating cached per-owner bridges on read.
