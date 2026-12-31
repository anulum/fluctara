<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Clinical API
-->

# Clinical Outcomes, Certification & Validation

This page documents three related API modules that cover clinical functionality: outcome tracking, regulatory certification, and study-level validation with statistical analysis.

## Clinical Outcomes

**Module:** `src/fluctara/api/v1/clinical.py` **Prefix:** `/api/v1/clinical`

Tracks session outcomes, protocol compliance, and FHIR-compatible observation export.

### Endpoints

| Method | Path                 | Request Model   | Description                                                                                                                                          |
|--------|----------------------|-----------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/record`            | `RecordRequest` | Record a clinical outcome for a completed session. Stores protocol ID, duration, EVS grade/averages, band powers, HRV metrics, and adaptation count. EVS values are computed from EEG, so a request that sends EVS, band powers or HRV metrics needs the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-19); withdrawing the choice resets those fields of the caller's outcomes to the no-data values (grade `F`, zeros, no bands, no HRV) and keeps the outcomes. |
| GET    | `/outcomes`          | —               | List recent outcomes. Accepts optional `limit` query parameter (1–200, default 20).                                                                         |
| GET    | `/compliance`        | —               | Return a compliance summary: session frequency, streak, and adherence percentage.                                                                    |
| GET    | `/fhir/{session_id}` | —               | Export a session outcome as a FHIR R4 `Observation` resource (JSON). Returns 404 if the session is not found.                                        |

### Request Models

**RecordRequest:**

``` json
{
  "protocol_id": "gamma_40hz",
  "duration_s": 600.0,
  "evs_grade": "B",
  "evs_avg": 0.72,
  "evs_peak": 0.91,
  "band_powers_avg": {"alpha": 12.3, "gamma": 8.1},
  "hrv_metrics": {"rmssd": 42.0, "sdnn": 55.0},
  "adaptation_count": 3
}
```

## Clinical Certification

**Module:** `src/fluctara/api/v1/clinicalcert.py` **Prefix:** `/api/v1/clinicalcert`

ORM-backed endpoints for regulatory submission records, clinical trial administration, and procedure-code lookup.

**Fluctara has made no regulatory submission, holds no FDA clearance and no CE marking, and is offered as a wellness product rather than a medical device**; whether any part of it is a medical device under Regulation (EU) 2017/745 depends on its intended purpose and has not been determined (MDCG 2019-11 decides it). Every regulatory answer carries that statement as `regulatory_status`. The reference content — the steps of a certification route, the contents of a 510(k) submission and the Regulation's requirements — lives in `src/fluctara/clinicalcert/reference.py` with the standard or article behind each item, and is shared with `/api/v3/clinical-cert`.

**No amount of money is stated.** The procedure codes are published without rates, and a reimbursement calculation answers 501: an amount depends on the payer's contracted rate, or Medicare's Physician Fee Schedule for the year and locality, and Fluctara holds neither. CPT descriptors are copyrighted by the American Medical Association; the wording here is a short paraphrase and reproducing the official descriptors needs a licence.

**No registry identifier is invented.** These routes put no ClinicalTrials.gov number on a trial. The in-process `fluctara.clinicalcert.ClinicalTrialManager` stores one only when the caller gives it in the registry's published format (`NCT` and eight digits), marks it unverified (`nct_number_verified: false`, since nothing checks it against the registry) and refuses a malformed one. Until 2026-11-25 it wrote `NCT` and eight random digits into every trial, and its code table carried invented rates, payer coverage fractions, the deleted code 96152 and a nutrition code described as neurofeedback; it now serves the reference codes above. The 90875 descriptor reads 30 minutes, as the current code does.

The in-process `ClinicalTrialManager` keeps trial records in memory.
Enrolment increments a counter without saving participant details.
For `report_adverse_event`, supply a severity and optionally a boolean
`serious` flag. An omitted flag contributes zero to the serious event count.
A string such as `"false"` raises `ValueError` before recording the event.
The manager assigns `ae_id` and `reported_at`. Editing the input or the
returned receipt leaves the stored report unchanged. The trial object
returned by `create_trial` is live. Use `get_trial` or `list_trials` for
independent snapshots.

**A code applies only where its descriptor names the service.** 90901 is biofeedback training by any modality and states no time; 90875 and 90876 are psychophysiological therapy incorporating biofeedback *with psychotherapy*, for 30 and 45 minutes, and each code carries `also_requires` (`""` or `"psychotherapy"`). The paraphrases were checked on 2026-11-26 against the descriptors reproduced in a published payer policy ([Anthem Clinical UM Guideline](https://www.anthem.com/medpolicies/abcbs/active/gl_pw_e003054.html)); coverage is not stated, and that policy, for example, treats EEG biofeedback under all three codes as not medically necessary. `/api/v3/clinical-cert/insurance/codes?service_type=…` returns the codes whose descriptor names the service: `biofeedback` gives all three, and `neurofeedback` gives none, because no descriptor names it. Until 2026-11-26 that route kept its own table (`biofeedback` → 90901 and 90875, `neurofeedback` → 90876) with no source. A Fluctara clinical report (`fluctara.clinical.reports.ReportGenerator`) shows biofeedback training and nothing more, so it carries 90901 only, whatever the session length; until 2026-11-26 it took its codes from a second table in `fluctara.clinical.terminology` with invented `rate_usd` values, the deleted code 97532 (replaced in 2018) and health-behaviour codes, assigned by session length.

### Endpoints

| Method | Path                                      | Request Model              | Description                                                                                                      |
|--------|-------------------------------------------|----------------------------|------------------------------------------------------------------------------------------------------------------|
| GET    | `/roadmap`                                | —                          | The steps of a certification route with the standards and articles behind them, plus `regulatory_status`. No cost, timeline, device class or progress is stated. |
| POST   | `/regulatory/submissions`                 | `CreateSubmissionRequest`  | Create a new regulatory submission record for a given region, device class, and submission type.                 |
| GET    | `/regulatory/submissions/{submission_id}` | —                          | Retrieve a submission by ID. Returns 404 if not found.                                                           |
| GET    | `/regulatory/510k/checklist`              | —                          | What a 510(k) submission contains. No item carries a completion state; nothing here tracks the product's own progress. |
| GET    | `/regulatory/ce/requirements`             | —                          | Return CE marking requirements for EU MDR compliance.                                                            |
| POST   | `/regulatory/compliance-gap`              | `ComplianceGapRequest`     | Compare the items the caller reports as complete against the 510(k) contents and name the rest. Nothing is inspected, scored or estimated. |
| POST   | `/trials`                                 | `CreateTrialRequest`       | Register a new clinical trial with template, sponsor, PI, and site list.                                         |
| GET    | `/trials`                                 | —                          | List all registered trials.                                                                                      |
| GET    | `/trials/{trial_id}`                      | —                          | Retrieve a single trial by ID. Returns 404 if not found.                                                         |
| POST   | `/trials/{trial_id}/enroll`               | `EnrollParticipantRequest` | Enrol a participant in a trial with consent date, site, and demographics.                                       |
| POST   | `/trials/{trial_id}/adverse-event`        | `AdverseEventRequest`      | Report an adverse event for a trial, including severity, seriousness, and relatedness classification.            |
| GET    | `/trials/{trial_id}/metrics`              | —                          | Retrieve aggregated trial metrics (enrolment, completion, adverse event rates). Returns 404 if trial not found. |
| GET    | `/insurance/codes`                        | —                          | List all supported insurance/reimbursement codes.                                                                |
| GET    | `/insurance/codes/{service_type}`         | —                          | List insurance codes filtered by service type category.                                                          |
| POST   | `/insurance/reimbursement`                | `ReimbursementRequest`     | Answers with `amount: null` and the reason: no fee schedule is loaded.                                           |

### Request Models

**CreateSubmissionRequest:**

``` json
{
  "region": "FDA",
  "device_class": "class_ii",
  "submission_type": "510k",
  "product_code": "QMT"
}
```

**ComplianceGapRequest:**

``` json
{
  "completed_items": ["biocompatibility", "electrical_safety", "labeling"]
}
```

**CreateTrialRequest:**

``` json
{
  "template": "efficacy_study",
  "sponsor": "Anulum Research",
  "principal_investigator": "Dr. Smith",
  "sites": ["site_prague", "site_vienna"]
}
```

**EnrollParticipantRequest:**

``` json
{
  "participant_id": "P-0042",
  "site": "site_prague",
  "consent_date": "2026-01-15",
  "demographics": {"age": 34, "sex": "F"}
}
```

**AdverseEventRequest:**

``` json
{
  "description": "Transient headache after session",
  "severity": "mild",
  "serious": false,
  "site": "site_prague",
  "relatedness": "possibly_related"
}
```

`severity` is required and is one of `mild`, `moderate`, `severe` and `urgent_help_suggested`, the reporter's own label (no diagnosis). An unknown or omitted value is answered 422 with the accepted values and nothing is recorded or counted; until 2026-11-25 an omitted value was recorded as `mild`.

**ReimbursementRequest:**

``` json
{
  "code": "CPT-90901",
  "units": 2.0,
  "payer": "Medicare"
}
```

## Clinical Validation

**Module:** `src/fluctara/api/v1/clinicalvalidation.py` **Prefix:** `/api/v1/clinicalvalidation`

ORM-backed endpoints for designing and running clinical validation studies with randomised controlled trial infrastructure, validated assessment instruments, adverse event tracking, regulatory compliance management, and built-in statistical analysis.

### Endpoints

| Method | Path                                 | Request Model          | Description                                                                                                |
|--------|--------------------------------------|------------------------|------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/create`                    | `CreateStudyRequest`   | Create a new validation study with arms, primary endpoints, blinding type, and randomisation method.       |
| GET    | `/studies`                           | —                      | List all studies. Accepts optional `status` query filter.                                                  |
| GET    | `/studies/{study_id}`                | —                      | Retrieve a single study by ID. Returns 404 if not found.                                                   |
| GET    | `/studies/{study_id}/analysis`       | —                      | Run analysis on a study. Returns study-level analysis summary.                                             |
| POST   | `/participants/enroll`               | `EnrollRequest`        | Enrol a participant in a study with demographics, consent version, and optional stratification variables. |
| GET    | `/participants/{participant_id}`     | —                      | Retrieve a participant record by ID.                                                                       |
| GET    | `/studies/{study_id}/participants`   | —                      | List all participants enrolled in a given study.                                                           |
| POST   | `/assessments/record`                | `AssessmentRequest`    | Score an assessment by the questionnaire catalogue and store it for an owned participant (PHQ-9, GAD-7).   |
| GET    | `/instruments`                       | —                      | List the instruments with licence and availability. Accepts optional `domain` query filter.                |
| GET    | `/instruments/{instrument_id}`       | —                      | Retrieve instrument details (items, cut-offs, MCID, licence, availability).                                |
| POST   | `/instruments/score`                 | `ScoreRequest`         | Score a set of responses by the questionnaire catalogue's rules without storing them.                      |
| POST   | `/adverse-events/report`             | `AERequest`            | Report an adverse event for a participant with severity, seriousness, and relatedness classification.      |
| GET    | `/studies/{study_id}/adverse-events` | —                      | List all adverse events for a given study.                                                                 |
| POST   | `/compliance/register`               | `RegisterStudyRequest` | Register a study for regulatory compliance tracking in a specified region.                                 |
| POST   | `/compliance/update`                 | `UpdateStatusRequest`  | Update the status of a specific compliance requirement for a study.                                        |
| GET    | `/compliance/{study_id}/report`      | —                      | Generate a compliance report for a study.                                                                  |
| GET    | `/compliance/{study_id}/audit-trail` | —                      | Retrieve the full audit trail for a study's compliance changes.                                            |
| POST   | `/statistics/effect-size`            | `EffectSizeRequest`    | Compute Cohen's d effect size between two groups.                                                          |
| POST   | `/statistics/t-test`                 | `TTestRequest`         | Run an independent or paired t-test between two groups.                                                    |
| POST   | `/statistics/responder-rate`         | `ResponderRateRequest` | Calculate responder rate given pre/post scores and a minimal clinically important difference (MCID).       |
| POST   | `/statistics/sample-size`            | `SampleSizeRequest`    | Estimate required sample size given effect size, alpha, and desired power.                                 |
| GET    | `/randomization/methods`             | —                      | List available randomisation methods (e.g. `block`, `stratified`, `minimization`).                         |
| GET    | `/dashboard/overview`                | —                      | Return a dashboard overview: total studies, participants, adverse events, and studies grouped by phase.    |

The three statistics `/statistics/effect-size`, `/statistics/t-test` and `/statistics/responder-rate` compute over scores that may be body readings, so each first requires the caller's `PUR-BIOMETRIC` choice and otherwise answers 403 `privacy_choice_required`; nothing is stored. `/statistics/sample-size` takes no scores and needs no choice.

Instruments (`PHQ-9`, `GAD-7`, `PSS-10`, `ISI`) are scored by the shared questionnaire catalogue (`src/fluctara/clinicalvalidation/instrument_scoring.py`): answers that do not fit the instrument are refused with 422 and the catalogue's sentence, an unknown instrument with 404 ("Instrument not found"), and one without a licence (PSS-10, ISI) with 403 ("Selected questionnaire requires an external publisher licence that is not active."); a refused assessment is not stored. A PHQ-9 with item 9 above zero carries `safety_flags` and `crisis_support` whatever the total. The listing names each instrument's licence and availability. The statistics calculators refuse with 422 and a fixed sentence the input they cannot answer honestly (`src/fluctara/clinicalvalidation/statistics_inputs.py`): a group of fewer than two values, groups or paired differences that do not vary (Cohen's d and t are undefined there, not 0), pairs that do not line up, a responder rate without pairs or with a threshold below one, and a sample size without a positive effect or with an alpha or power outside (0, 1); a small effect size is used as given.

### Request Models

**CreateStudyRequest:**

``` json
{
  "title": "Gamma Entrainment Efficacy RCT",
  "arms": [
    {"name": "active", "intervention_type": "active", "target_n": 50},
    {"name": "sham", "intervention_type": "sham", "target_n": 50}
  ],
  "primary_endpoints": ["THI_change", "EVS_improvement"],
  "blinding": "double_blind",
  "randomization": "block",
  "target_n": 100
}
```

**EnrollRequest:**

``` json
{
  "study_id": "study-abc123",
  "demographics": {"age": 45, "sex": "M"},
  "consent_version": "1.0",
  "strata": {"site": "prague", "severity": "moderate"}
}
```

**AssessmentRequest:**

``` json
{
  "participant_id": "P-0042",
  "instrument_id": "PHQ-9",
  "responses": [1, 2, 1, 0, 1, 2, 1, 0, 1]
}
```

**ScoreRequest:**

``` json
{
  "instrument_id": "GAD-7",
  "responses": [2, 1, 3, 0, 1, 2, 1]
}
```

**AERequest:**

``` json
{
  "participant_id": "P-0042",
  "description": "Mild dizziness during session",
  "severity": "mild",
  "seriousness": "non_serious",
  "relatedness": "possibly_related"
}
```

`severity` is required and is one of `mild`, `moderate`, `severe` and `urgent_help_suggested`, the reporter's own label (no diagnosis). An unknown or omitted value is answered 422 with the accepted values and nothing is stored; until 2026-11-25 the route stored `mild` when the field was omitted, and the in-process `AdverseEventTracker` recorded any unknown label as `mild`. A reported event does not yet stop the participant's sessions: that lockout policy awaits an owner decision.

**EffectSizeRequest:**

``` json
{
  "group1": [12.0, 14.5, 11.0, 13.2],
  "group2": [9.0, 10.5, 8.5, 9.8]
}
```

**TTestRequest:**

``` json
{
  "group1": [12.0, 14.5, 11.0, 13.2],
  "group2": [9.0, 10.5, 8.5, 9.8],
  "paired": false
}
```

**ResponderRateRequest:**

``` json
{
  "pre_scores": [18.0, 22.0, 15.0, 20.0],
  "post_scores": [10.0, 14.0, 12.0, 11.0],
  "mcid": 5
}
```

**SampleSizeRequest:**

``` json
{
  "effect_size": 0.5,
  "alpha": 0.05,
  "power": 0.80
}
```

## Legacy ARSIS synthetic outcomes

Known synthetic ARSIS history is excluded from outcome retrieval, recent lists,
compliance summaries and intelligence reads using separate annotations. Original
rows are retained. Exact legacy profile links identify the affected records;
unlinked history and other supplied outcomes retain unknown measurement
provenance. This correction establishes no clinical validation. Restart trackers
after restoring legacy databases. See the ARSIS observation-provenance section
of the Intelligence API documentation for the null/score-source contract.

## GENUS session tracking

The six compatibility routes under `/api/v5/genus` track sessions in
one server process. A restart clears the records. These routes do not
generate stimuli or perform the cognitive assessments below.

The process keeps the latest 16 session records per account. Starting
a session or completing a retained one makes it the newest record. A
completion link for an expired session returns 404. The progress and
compliance totals still include earlier starts and completed reports
since enrolment. An oversized enrolment returns 422 before any reset.

- `POST /enroll` replaces the signed-in account's enrolment, sessions
  and counters after successful validation. Earlier completion links expire.
- `POST /session/start` returns a session ID, settings and a completion
  link. An optional `protocol_type` selects the mode for this session.
- `POST /session/{session_id}/complete` accepts `duration_minutes`
  from 0 to 180. A second submission returns 409 and preserves the first
  result. Unknown and unowned sessions both return 404.
- `GET /compliance/{path_user_id}` counts each submitted session once.
  Sessions of at least 45 minutes qualify for the completed count.
  Streaks count consecutive UTC dates with qualifying reports. Multiple
  sessions on one date add at most one day. The quality average includes
  short sessions and uses the reported quality or the lock percentage
  divided by 100. The weekly adherence field compares qualifying sessions
  with the prorated five-per-week target since enrolment, capped at 100%.
- `GET /progress/{path_user_id}` counts all starts, including open sessions.
  Both private reads use the signed-in account regardless of the path ID.
- `GET /research-summary` returns a static study description.

## GENUS cognitive assessments

`GET /api/v1/genus/protocol` returns a detached copy of the static 40 Hz GENUS protocol descriptor, `GET /api/v1/genus/tests` lists the eleven supported cognitive-battery types, and `GET /api/v1/genus/results` returns the authenticated caller's stored assessments, oldest first, each with the `phase` it was taken in (`pre`, `post` or `score`).

`POST /api/v1/genus/assess/pre` and `/assess/post` score one administered test with its own cognitive-battery scorer.
The body names `test_type`, one of the types `GET /api/v1/genus/tests` lists, plus the inputs that test needs:

| Test type | Required inputs |
|---|---|
| `face_name` | `correct` (`total` defaults to 8) |
| `digit_span_forward`, `digit_span_backward` | `max_span` (0–20) |
| `trail_making_a`, `trail_making_b` | `time_s` (`errors` defaults to 0) |
| `verbal_fluency` | `word_count` (`duration_s` defaults to 60) |
| `stroop` | `congruent_time_s`, `incongruent_time_s` |
| `n_back` | `hits`, `misses`, `false_alarms` (`n_level` 2 and `total` optional) |
| `clock_drawing` | the six Shulman criteria (`contour_ok` … `hands_correct_time`) |
| `adas_cog` | the seven subtest error counts |
| `cdr_sb` | the six domain ratings, each 0–3 |

Dedicated per-test scoring routes are also served under `/api/v1/genus/score/{face-name,trail-making,verbal-fluency,stroop,n-back,clock-drawing}` using `CognitiveScoreRequest`.

- **Refusals.** Both `CognitiveAssessmentRequest` and `CognitiveScoreRequest` enforce `extra="forbid"`, finite numeric inputs, strict integer/number/boolean types (rejecting coerced booleans or integers in place of booleans), non-negative counts and timings, positive `total` and `duration_s`, trail version `A` or `B`, `n_level` in `1–9`, `correct <= total` on face-name, and `total > hits + misses` when `total` is supplied on N-back. Any unknown type, extra field, missing input, coerced type, or out-of-range value returns HTTP 422 and records nothing.
- **The answer** names the `test_type` it scored, with the result and the change from the caller's first result of that
  type.
- **Choice.** Cognitive screening results are health data (GDPR Article 9). Every scoring route keeps its result
  under its own purpose, `PUR-COGNITIVE` (an explicit grant, notice version `2026-12-15.1`). Without the caller's
  current choice it answers 403 `privacy_choice_required` naming `PUR-COGNITIVE` and keeps nothing; a grant of another
  purpose, such as `PUR-BIOMETRIC`, does not count.
- **Storage.** A kept result is sealed at rest when `FLUCTARA_PHI_ENCRYPTION_KEY` is set, survives a restart, and is
  the baseline later results of the same test are compared with. Only its owner reads it or is compared against it.
- **Withdrawal.** Withdrawing or refusing `PUR-COGNITIVE` deletes every stored result at once (`RET-COGNITIVE`);
  granting it again starts an empty history. A withdrawal that races a write either runs after it and deletes it, or
  before it and the write is refused. Account erasure deletes the results too.
- **Audit.** Each kept result and each erasure appear in `GET /api/v1/privacy/audit` as `cognitive_result_recorded`
  (test type and phase) and `cognitive_results_erased` (count), without any score.
- **Earlier versions** ignored `test_type` and recorded a forward digit span of 7 for every assessment, whatever the
  caller sent.

## Clinical core compatibility API

Use the prefix `/api/v3/clinical-core`. Study IDs belong to the account
that registers them. Two accounts can use the same ID. Consent lookup
and withdrawal use the authenticated account, regardless of the
`path_user_id` segment.

| Method | Path | Result |
| --- | --- | --- |
| POST | `/studies/create` | Stores the study and returns its ID. A duplicate on the same account returns 400. |
| POST | `/consent/record` | Records consent for the caller and study ID and returns the consent ID and date. |
| GET | `/consent/check/{path_user_id}/{study_id}` | Reports active consent. Missing and withdrawn records return `has_consent: false`. |
| POST | `/consent/withdraw/{path_user_id}/{study_id}` | Marks active consent withdrawn. A repeat returns `success: false`. |
| POST | `/export` | Returns a receipt with session field names and the requested validation flag. |
| GET | `/export/formats` | Lists JSON, CSV, EDF, BIDS and FHIR format identifiers. |
| POST | `/validate/eeg` | Checks the channel layout, duration and peak absolute amplitude. |
| POST | `/validate/hrv` | Counts RR intervals and checks total duration and the fraction outside the accepted range. |
| GET | `/validation/criteria` | Lists the compatibility thresholds for both checks. |
| GET | `/compliance/checklist` | Returns static review questions grouped by category. |

The export endpoint accepts format names in any letter case and
returns 400 for unknown formats. It returns no file or session values.
The response field `validated` echoes the request field `validate`,
which defaults to true. To obtain a validation result, call the relevant
validation endpoint and inspect `valid`, `errors`, `warnings` and `metrics`.

### Interpreting validation results

Send `eeg_data` as one row per entry in `channel_names`, with a common
`sampling_rate` in Hz. Rows must have equal length and span at least
10 seconds. The API rejects a peak magnitude above 500 µV. A peak
below 1 µV or a rate below 128 Hz produces a warning. Despite the
`artifact_detection` flag in the criteria, the validator only checks
shape, timing and amplitude. It performs no spectral artefact analysis.

Send `rr_intervals` in milliseconds. The validator requires at least ten
intervals. The default minimum duration is 60 seconds, adjustable with
`min_duration_seconds`. The API warns below 300 seconds. It counts
values below 200 ms or above 2,000 ms as out of range. Exactly 20%
outside that range passes the percentage check. Larger fractions fail.

## GENUS module reference

`fluctara.api.v1.genus` exposes the bearer-guarded `/api/v1/genus` router (`router`), detached static descriptor (`GENUS_PROTOCOL`), per-test required-input table (`ASSESSMENT_INPUTS`), and request contracts (`GenusSessionRequest`, `CognitiveScoreRequest`, `CognitiveAssessmentRequest`). `fluctara.clinical.cognitive_results` stores the results (`CognitiveResultStore`), keeps a result only after the choice check (`record_cognitive_result`) and deletes them when the choice ends (`forget_cognitive_results`).
