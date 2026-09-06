# Clinical Outcomes, Certification & Validation

This page documents three related API modules that cover clinical functionality: outcome tracking, regulatory certification, and study-level validation with statistical analysis.

## Clinical Outcomes

**Module:** `src/fluctara/api/v1/clinical.py` **Prefix:** `/api/v1/clinical`

Tracks session outcomes, protocol compliance, and FHIR-compatible observation export.

### Endpoints

| Method | Path                 | Request Model   | Description                                                                                                                                          |
|--------|----------------------|-----------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/record`            | `RecordRequest` | Record a clinical outcome for a completed session. Stores protocol ID, duration, EVS grade/averages, band powers, HRV metrics, and adaptation count. |
| GET    | `/outcomes`          | —               | List recent outcomes. Accepts optional `limit` query parameter (default 20).                                                                         |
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

ORM-backed endpoints for managing regulatory submissions (FDA 510(k), CE marking), clinical trial administration, and insurance reimbursement code lookup.

### Endpoints

| Method | Path                                      | Request Model              | Description                                                                                                      |
|--------|-------------------------------------------|----------------------------|------------------------------------------------------------------------------------------------------------------|
| GET    | `/roadmap`                                | —                          | Return the full certification roadmap with milestones and completion status.                                     |
| POST   | `/regulatory/submissions`                 | `CreateSubmissionRequest`  | Create a new regulatory submission record for a given region, device class, and submission type.                 |
| GET    | `/regulatory/submissions/{submission_id}` | —                          | Retrieve a submission by ID. Returns 404 if not found.                                                           |
| GET    | `/regulatory/510k/checklist`              | —                          | Return the FDA 510(k) submission checklist with item status.                                                     |
| GET    | `/regulatory/ce/requirements`             | —                          | Return CE marking requirements for EU MDR compliance.                                                            |
| POST   | `/regulatory/compliance-gap`              | `ComplianceGapRequest`     | Assess compliance gaps by comparing completed items against the full regulatory requirement set.                 |
| POST   | `/trials`                                 | `CreateTrialRequest`       | Register a new clinical trial with template, sponsor, PI, and site list.                                         |
| GET    | `/trials`                                 | —                          | List all registered trials.                                                                                      |
| GET    | `/trials/{trial_id}`                      | —                          | Retrieve a single trial by ID. Returns 404 if not found.                                                         |
| POST   | `/trials/{trial_id}/enroll`               | `EnrollParticipantRequest` | Enroll a participant in a trial with consent date, site, and demographics.                                       |
| POST   | `/trials/{trial_id}/adverse-event`        | `AdverseEventRequest`      | Report an adverse event for a trial, including severity, seriousness, and relatedness classification.            |
| GET    | `/trials/{trial_id}/metrics`              | —                          | Retrieve aggregated trial metrics (enrollment, completion, adverse event rates). Returns 404 if trial not found. |
| GET    | `/insurance/codes`                        | —                          | List all supported insurance/reimbursement codes.                                                                |
| GET    | `/insurance/codes/{service_type}`         | —                          | List insurance codes filtered by service type category.                                                          |
| POST   | `/insurance/reimbursement`                | `ReimbursementRequest`     | Calculate expected reimbursement for a given code, unit count, and payer.                                        |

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

ORM-backed endpoints for designing and running clinical validation studies with randomized controlled trial infrastructure, validated assessment instruments, adverse event tracking, regulatory compliance management, and built-in statistical analysis.

### Endpoints

| Method | Path                                 | Request Model          | Description                                                                                                |
|--------|--------------------------------------|------------------------|------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/create`                    | `CreateStudyRequest`   | Create a new validation study with arms, primary endpoints, blinding type, and randomization method.       |
| GET    | `/studies`                           | —                      | List all studies. Accepts optional `status` query filter.                                                  |
| GET    | `/studies/{study_id}`                | —                      | Retrieve a single study by ID. Returns 404 if not found.                                                   |
| GET    | `/studies/{study_id}/analysis`       | —                      | Run analysis on a study. Returns study-level analysis summary.                                             |
| POST   | `/participants/enroll`               | `EnrollRequest`        | Enroll a participant in a study with demographics, consent version, and optional stratification variables. |
| GET    | `/participants/{participant_id}`     | —                      | Retrieve a participant record by ID.                                                                       |
| GET    | `/studies/{study_id}/participants`   | —                      | List all participants enrolled in a given study.                                                           |
| POST   | `/assessments/record`                | `AssessmentRequest`    | Record an assessment for a participant using a validated instrument (e.g. PHQ-9, GAD-7, THI).              |
| GET    | `/instruments`                       | —                      | List available validated instruments. Accepts optional `domain` query filter.                              |
| GET    | `/instruments/{instrument_id}`       | —                      | Retrieve instrument details (items, scoring rules, MCID).                                                  |
| POST   | `/instruments/score`                 | `ScoreRequest`         | Score a set of responses against an instrument's scoring rules.                                            |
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
| GET    | `/randomization/methods`             | —                      | List available randomization methods (e.g. `block`, `stratified`, `minimization`).                         |
| GET    | `/dashboard/overview`                | —                      | Return a dashboard overview: total studies, participants, adverse events, and studies grouped by phase.    |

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
