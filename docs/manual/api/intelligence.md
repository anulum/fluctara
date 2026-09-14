# Intelligence, Advanced AI, Personalisation & Predictive Health

Four API groups covering protocol intelligence, AI-driven coaching, user personalisation, and predictive health analytics, plus the adaptive protocol compatibility routes.

## `/api/v1/intelligence` — Protocol Intelligence

**Module:** `src/fluctara/api/v1/intelligence.py` **Prefix:** `/api/v1/intelligence`

Protocol recommendations, session insights, Bayesian optimisation, effectiveness scoring, and continuous biometric monitoring. Combines the `ProtocolRecommender`, `ProtocolOptimizer`, effectiveness scorer, and `ContinuousMonitor`.

### REST Endpoints

| Method | Path                           | Request Model          | Description                                                                                                                                                                                                                            |
|--------|--------------------------------|------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/recommend`                   | Query params           | Get protocol recommendations based on recent session outcomes. `limit` controls how many past outcomes to consider (default 5). Returns a ranked list of recommended protocols with confidence scores.                                 |
| GET    | `/insights/{session_id}`       | ---                    | Retrieve AI-generated insights for a specific session. Analyses the session outcome and returns observations, strengths, and improvement suggestions. 404 if the session is not found.                                                 |
| POST   | `/optimize`                    | `OptimizeRequest`      | Run Bayesian optimisation to find optimal protocol parameters for a user and goal. `goal` values include `"maximize_entrainment"`, `"minimize_stress"`, `"optimize_sleep"`. Returns optimized parameter set with expected improvement. |
| POST   | `/optimize/adapt`              | `AdaptRequest`         | Real-time parameter adaptation based on current biometric state. Send a `biometric_state` vector (e.g. `[hr, hrv, alpha_power, theta_power]`); receive an `action` dict with parameter adjustments.                                    |
| POST   | `/optimize/outcome`            | `OutcomeRequest`       | Record an optimisation outcome for reinforcement learning. Provide the `params` used, the `reward` achieved (\>= 0), and optional `biometric_state`. Trains the optimizer's surrogate model.                                           |
| POST   | `/effectiveness`               | `EffectivenessRequest` | Score a session's effectiveness by comparing `baseline` biometrics to `measurements` taken during/after the session. Optionally specify a `goal` (default `"relaxation"`). Returns composite score, sub-scores, and grade.             |
| POST   | `/monitor/start`               | Query params           | Start a continuous monitoring session for `user_id` (default `"default"`). Returns the monitoring `session_id`.                                                                                                                        |
| POST   | `/monitor/sample`              | `MonitorSampleRequest` | Submit a biometric sample to the monitor. Fields: `session_id`, `heart_rate`, `hrv_sdnn`, `hrv_rmssd`, `stress_level`, `coherence`, `source`. Returns any triggered `alerts` (threshold breaches, trend warnings).                     |
| GET    | `/monitor/trends/{session_id}` | ---                    | Retrieve computed trends for a monitoring session. Returns time-series trend objects for each tracked metric.                                                                                                                          |
| GET    | `/monitor/state/{session_id}`  | ---                    | Get the current aggregated state of a monitoring session: running averages, alert status, sample count.                                                                                                                                |
| POST   | `/monitor/stop/{session_id}`   | ---                    | Stop a monitoring session and return the final summary with aggregate statistics.                                                                                                                                                      |

### Request Models

**OptimizeRequest:**

``` json
{
  "user_id": "user_42",
  "goal": "maximize_entrainment"
}
```

**AdaptRequest:**

``` json
{
  "biometric_state": [68.0, 42.5, 0.35, 0.18]
}
```

**OutcomeRequest (intelligence):**

``` json
{
  "user_id": "user_42",
  "goal": "maximize_entrainment",
  "params": {"carrier_hz": 400, "beat_hz": 10, "noise_amp": 0.15},
  "reward": 0.87,
  "biometric_state": [65.0, 48.2, 0.42, 0.22]
}
```

**EffectivenessRequest:**

``` json
{
  "baseline": {"heart_rate": 78, "hrv_rmssd": 32.0, "stress_level": 0.7},
  "measurements": {"heart_rate": 65, "hrv_rmssd": 48.5, "stress_level": 0.3},
  "goal": "relaxation"
}
```

**MonitorSampleRequest:**

``` json
{
  "session_id": "mon_abc123",
  "heart_rate": 68.0,
  "hrv_sdnn": 45.2,
  "hrv_rmssd": 42.5,
  "stress_level": 0.3,
  "coherence": 0.78,
  "source": "polar_h10"
}
```

## `/api/v1/advancedai` — Advanced AI & Coaching

**Module:** `src/fluctara/api/v1/advancedai.py` **Prefix:** `/api/v1/advancedai`

Biorhythm analysis, AI-driven protocol generation, session learning, and conversational coaching. Combines the in-memory `AdvancedAISuite` with the ORM-backed `ORMModelStore` for persistence.

### REST Endpoints

| Method | Path                            | Request Model             | Description                                                                                                                                                                                              |
|--------|---------------------------------|---------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/biorhythm/set-birthdate`      | `BirthDateRequest`        | Set a user's birth date for biorhythm calculations. Required before any biorhythm queries.                                                                                                               |
| GET    | `/biorhythm/{user_id}`          | Query params              | Get biorhythm values (physical, emotional, intellectual cycles) for a target date (default: today). 404 if birth date not set.                                                                           |
| GET    | `/biorhythm/{user_id}/forecast` | Query params              | Get a multi-day biorhythm forecast. `days` controls the horizon (default 7).                                                                                                                             |
| POST   | `/recommend`                    | `RecommendRequest`        | Get an AI recommendation based on user biometrics and goals. Returns recommended protocol, confidence, and reasoning.                                                                                    |
| POST   | `/protocol/generate`            | `ProtocolGenerateRequest` | Generate a custom protocol for a given `goal`, optionally factoring in `user_profile` and `current_state`.                                                                                               |
| POST   | `/learn/session`                | `SessionLearnRequest`     | Record a session outcome for the learning system. Provide `goal`, `protocol`, `effectiveness` (0.0--1.0), and `duration`. Trains both the in-memory model and the ORM persistence layer.                 |
| GET    | `/learn/patterns/{user_id}`     | ---                       | Retrieve learned patterns for a user: preferred protocols, optimal times, effectiveness trends.                                                                                                          |
| POST   | `/coach/chat`                   | `ChatRequest`             | Send a message to the AI coaching assistant. Specify `style` (encouraging, analytical, motivational, mindful, scientific) and optional `context`. Returns the coach response with any suggested actions. |
| GET    | `/coach/styles`                 | ---                       | List available coaching styles.                                                                                                                                                                          |

### Request Models

**BirthDateRequest:**

``` json
{
  "user_id": "user_42",
  "birth_date": "1990-05-15"
}
```

**ProtocolGenerateRequest:**

``` json
{
  "goal": "deep_relaxation",
  "user_id": "user_42",
  "user_profile": {"experience_level": "intermediate"},
  "current_state": {"stress": 0.7, "energy": 0.4}
}
```

**ChatRequest:**

``` json
{
  "user_id": "user_42",
  "message": "I've been having trouble sleeping lately",
  "style": "mindful",
  "context": {"recent_sessions": 3, "avg_sleep_score": 62}
}
```

## `/api/v1/personalization` — Personalization & Questionnaires

**Module:** `src/fluctara/api/v1/personalization.py` **Prefix:** `/api/v1/personalization`

Generate personalised protocol parameters based on user profiles, validate audio parameters against safety constraints, check contraindications, and manage research-backed questionnaires.

### REST Endpoints

| Method | Path                                     | Request Model                | Description                                                                                                                                                                                                                                                                                                                                |
|--------|------------------------------------------|------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/personalize`                           | `PersonalizeRequest`         | Generate a personalised protocol profile. Factors include `intent` (e.g. `"relaxation"`, `"focus"`), `duration_min` (5--120), `current_hour`, `age`, `iaf_hz` (individual alpha frequency, 7--14 Hz), `chronotype`, `dosha`, `experience_sessions`, `sound_sensitivity` (0--1), and medical flags (`has_epilepsy`, `has_pacemaker`, etc.). |
| GET    | `/research-presets`                      | ---                          | List all evidence-based parameter presets with citations and confidence levels.                                                                                                                                                                                                                                                            |
| GET    | `/research-presets/{preset_id}`          | ---                          | Retrieve a specific research preset by ID. 404 if not found.                                                                                                                                                                                                                                                                               |
| POST   | `/validate`                              | `ValidateRequest`            | Validate a `carrier_hz` and `beat_hz` combination against safety and efficacy bounds. Returns `valid` flag and any `warnings`.                                                                                                                                                                                                             |
| POST   | `/contraindications`                     | `ContraindicationRequest`    | Check a set of medical conditions for contraindications. Pass a dict of `{condition: bool}` flags. Returns `safe` flag and any `warnings` about parameter restrictions.                                                                                                                                                                    |
| GET    | `/questionnaires`                        | ---                          | List available questionnaire templates. Returns ID, name, timing (pre/post/both), and question count for each template.                                                                                                                                                                                                                    |
| GET    | `/questionnaires/{template_id}`          | ---                          | Retrieve a full questionnaire template including all questions with types, options, and validation rules. 404 if not found.                                                                                                                                                                                                                |
| POST   | `/questionnaires/submit`                 | `SubmitQuestionnaireRequest` | Submit questionnaire responses. Provide `template_id`, `responses` dict, and optional `session_id` and `user_id` to bind the submission.                                                                                                                                                                                                   |
| GET    | `/questionnaires/responses/{session_id}` | ---                          | Retrieve all questionnaire responses linked to a session.                                                                                                                                                                                                                                                                                  |

### Request Models

**PersonalizeRequest:**

``` json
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
```

**ValidateRequest:**

``` json
{
  "carrier_hz": 400.0,
  "beat_hz": 10.0
}
```

**SubmitQuestionnaireRequest:**

``` json
{
  "template_id": "pre_session_anxiety",
  "responses": {"q1": 4, "q2": 3, "q3": "moderate"},
  "session_id": "sess_abc123",
  "user_id": "user_42"
}
```

## `/api/v1/predictive` — Predictive Health

**Module:** `src/fluctara/api/v1/predictive.py` **Prefix:** `/api/v1/predictive`

Longitudinal health metric tracking, risk assessment, cohort management, intervention lifecycle, and time-series forecasting. All endpoints are backed by the `ORMPredictiveHealthStore`.

### REST Endpoints

| Method | Path                                        | Request Model          | Description                                                                                                                                                  |
|--------|---------------------------------------------|------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/metrics`                                  | `MetricRequest`        | Record a health metric data point. Specify `user_id`, `metric_type` (e.g. `"hrv_rmssd"`, `"sleep_score"`, `"stress_index"`), `value`, and optional `source`. |
| GET    | `/metrics/{user_id}`                        | Query params           | Retrieve recorded metrics for a user. Filter by `metric_type` and control pagination with `limit` (default 100).                                             |
| GET    | `/trends/{user_id}/{metric_type}`           | Query params           | Compute a trend analysis for a specific metric. `window` sets the lookback period in days (default 14). Returns slope, direction, and data points.           |
| POST   | `/risk/{user_id}`                           | ---                    | Run risk assessment for a user based on their metric history. Returns risk scores and flags for each tracked domain.                                         |
| GET    | `/risk/{user_id}`                           | ---                    | Retrieve the most recent risk profile for a user. 404 if no assessment has been run.                                                                         |
| POST   | `/cohorts`                                  | `CohortRequest`        | Create a cohort for group-level analysis. Specify `name`, `description`, and optional `criteria` dict.                                                       |
| GET    | `/cohorts`                                  | ---                    | List all cohorts.                                                                                                                                            |
| GET    | `/cohorts/{cohort_id}`                      | ---                    | Retrieve a cohort with its member list. 404 if not found.                                                                                                    |
| POST   | `/cohorts/{cohort_id}/members`              | `CohortMemberRequest`  | Add a user to a cohort. 404 if the cohort does not exist.                                                                                                    |
| DELETE | `/cohorts/{cohort_id}/members/{user_id}`    | ---                    | Remove a user from a cohort. 404 if not found.                                                                                                               |
| POST   | `/interventions`                            | `InterventionRequest`  | Create an intervention plan for a user. Specify `name` and optional `description`.                                                                           |
| GET    | `/interventions`                            | Query params           | List interventions, optionally filtered by `user_id` and/or `status` (`"planned"`, `"active"`, `"completed"`, `"cancelled"`).                                |
| GET    | `/interventions/{intervention_id}`          | ---                    | Retrieve an intervention by ID. 404 if not found.                                                                                                            |
| POST   | `/interventions/{intervention_id}/start`    | ---                    | Transition an intervention from planned to active. 404 if not found.                                                                                         |
| POST   | `/interventions/{intervention_id}/complete` | `EffectivenessRequest` | Mark an intervention as completed with an `effectiveness` score (0.0--1.0). 404 if not found.                                                                |
| POST   | `/interventions/{intervention_id}/cancel`   | ---                    | Cancel an active or planned intervention. 404 if not found.                                                                                                  |
| GET    | `/forecast/{user_id}/{metric_type}`         | Query params           | Generate a time-series forecast for a metric. `horizon_days` sets the prediction window (default 7). Returns predicted values with confidence intervals.     |
| GET    | `/population`                               | ---                    | Population-level summary statistics across all users: metric distributions, risk breakdowns, intervention outcomes.                                          |

### Request Models

**MetricRequest:**

``` json
{
  "user_id": "user_42",
  "metric_type": "hrv_rmssd",
  "value": 48.5,
  "source": "oura"
}
```

**CohortRequest:**

``` json
{
  "name": "High Stress Cohort",
  "description": "Users with stress index > 0.7 for 14+ days",
  "criteria": {"stress_index_min": 0.7, "min_days": 14}
}
```

**InterventionRequest:**

``` json
{
  "user_id": "user_42",
  "name": "Evening Relaxation Protocol",
  "description": "4-week programme with daily 20-min alpha sessions"
}
```

**EffectivenessRequest:**

``` json
{
  "effectiveness": 0.82
}
```

## `/api/v2/phase14/adaptive` — Adaptive Protocol Compatibility

**Module:** `src/fluctara/api/v1/adaptiveprotocolcompat.py` **Prefix:** `/api/v2/phase14/adaptive`

The CCW Standalone adaptive protocol routes: `GET /profile/{id}`, `GET /insights/{id}`, `POST /optimize`, `POST /generate`, `GET /recommend/{id}`, `POST /record-session`, `GET /export/{id}` and `POST /import`. Identity always comes from the bearer token; path and body user ids are ignored. Profiles, session history and optimiser observations are stored and survive a restart.

Scores (entrainment, coherence, comfort, rating and modality scores) are sent as ratios (0–1) or percentages (above 1, up to 100); 1.0 means 100 %. Insights report percentages whatever unit the sessions used. Optimiser scores clamp each percentage to 0–100 on both backends, as the compiled engine does. Morning, afternoon and evening are UTC hours (05–12, 12–18, otherwise).

Validation (422 before the service): `goal` is one of `maximize_entrainment`, `minimize_time`, `maximize_coherence`, `balance_comfort`, `deep_state`, `quick_recovery`; `duration_minutes` is above 0 and at most 1440; session scores are 0–100; the known `parameters` stay within the optimiser's bounds (`intensity` 0.1–1, `ramp_duration` 10–120 s, `frequency_offset` ±2 Hz, `adaptation_rate` 0.01–0.5, `phase_duration_multiplier` 0.5–2) and `alpha_peak` within 5–15 Hz, while unknown parameter keys are kept as sent; `max_modalities` is 1–11; an imported profile keeps the exported types and ranges (effectiveness values 0–1, alpha frequency 5–15 Hz, a known response pattern, an ISO timestamp). An import without profile fields returns `success: false`.

Modality recommendations add each modality's effectiveness, a target-state bonus and synergy with the three best modalities scored before it, in catalogue order, as the original did; the order therefore affects which synergies count.

## `/api/v2/monitor` — Continuous Monitor Compatibility

**Module:** `src/fluctara/api/v1/monitorcompat.py` **Prefix:** `/api/v2/monitor`

The CCW Standalone continuous monitor routes: `GET /status`, `POST /session/start`, `POST /session/{id}/sample`, `GET /session/{id}/state`, `POST /session/{id}/stop`, `POST /session/{id}/alert/{alert_id}/acknowledge`, `POST /baseline`, `GET /baseline/{id}` and `POST /baseline/calculate`. Identity comes from the bearer token; a session of another user answers 404 like a missing one, and the path user of `GET /baseline/{id}` is ignored. Sessions and baselines live in the serving process and do not survive a restart.

Validation (422 before the service): `sources` lists one to five of `apple_watch`, `garmin`, `whoop`, `eeg` and `manual`; values are finite, with heart rate 20–300 bpm, SDNN, RMSSD and their baseline deviations 0–1000 ms, heart-rate deviation 0–300 bpm, stress and coherence 0–100 and breathing 0–80 per minute. A baseline calculation reads at most 10 000 historical samples and ignores fields other than `hrv_sdnn`, `heart_rate` and `stress_level`. A text value such as `"nan"` in the history used to produce a NaN baseline, which returned invalid JSON and derived a stress of 100 for every later sample.

Limits (409): a user runs at most three active sessions and keeps at most 20 sessions, the oldest completed ones being forgotten first; a session holds at most 21 600 samples (six hours at one a second); a completed session accepts no further samples, which previously stored the sample and then failed with 500. Stopping a completed session returns it unchanged, and an alert can still be acknowledged after its session is completed.

Means and standard deviations use the compiled engine when it is installed and exact Python forms of its arithmetic otherwise, so thresholds and trends are identical on both backends.

## Source Files

| Component                   | Location                                          |
|-----------------------------|---------------------------------------------------|
| Intelligence routes         | `src/fluctara/api/v1/intelligence.py`             |
| Protocol recommender        | `src/fluctara/intelligence/recommender.py`        |
| Protocol optimiser          | `src/fluctara/intelligence/optimizer.py`          |
| Effectiveness scorer        | `src/fluctara/intelligence/effectiveness.py`      |
| Continuous monitor          | `src/fluctara/intelligence/monitor.py`            |
| Monitor compatibility       | `src/fluctara/intelligence/continuous_monitor_compat.py` |
| Advanced AI routes          | `src/fluctara/api/v1/advancedai.py`               |
| Advanced AI suite           | `src/fluctara/advancedai/suite.py`                |
| Advanced AI ORM model store | `src/fluctara/advancedai/orm_models.py`           |
| Personalisation routes      | `src/fluctara/api/v1/personalization.py`          |
| Resonance profile builder   | `src/fluctara/personalization/profile_builder.py` |
| Questionnaire manager       | `src/fluctara/personalization/questionnaire.py`   |
| Research parameters         | `src/fluctara/personalization/research_params.py` |
| Predictive routes           | `src/fluctara/api/v1/predictive.py`               |
| Predictive ORM store        | `src/fluctara/predictive/orm_store.py`            |
| Adaptive compatibility routes | `src/fluctara/api/v1/adaptiveprotocolcompat.py` |
| Adaptive compatibility service | `src/fluctara/intelligence/adaptive_compat.py` |
| Adaptive persistence        | `src/fluctara/intelligence/adaptive_persistence.py` |
