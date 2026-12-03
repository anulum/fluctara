# Research Platform

This page covers three API groups: core research management, research collaboration, and federated learning with differential privacy.

## Research Management

**Module:** `src/fluctara/api/v1/research.py` **Prefix:** `/api/v1/research`

All endpoints are ORM-backed via `ORMResearchStore`.

### Institutions & Researchers

| Method | Path            | Request Model        | Description                                                                                                           |
|--------|-----------------|----------------------|-----------------------------------------------------------------------------------------------------------------------|
| POST   | `/institutions` | `InstitutionRequest` | Register a research institution. Accepts name, country, and optional IRB contact information.                         |
| GET    | `/institutions` | ---                  | List all registered institutions.                                                                                     |
| POST   | `/researchers`  | `ResearcherRequest`  | Register a researcher and link them to an institution. Accepts name, email, institution ID, optional ORCID, and role. |
| GET    | `/researchers`  | ---                  | List researchers. Accepts optional `institution_id` query parameter to filter by institution.                         |

### Studies

| Method | Path                         | Request Model          | Description                                                                                                                |
|--------|------------------------------|------------------------|----------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies`                   | `StudyRequest`         | Create a new study. Accepts title, principal investigator ID, institution ID, optional template ID, and target enrollment. |
| GET    | `/studies`                   | ---                    | List all studies. Accepts optional `status` query parameter to filter (e.g., `active`, `completed`, `draft`).              |
| GET    | `/studies/{study_id}`        | ---                    | Retrieve a study by ID. Returns 404 if not found.                                                                          |
| POST   | `/studies/{study_id}/status` | `StatusAdvanceRequest` | Advance the study lifecycle status. Returns 400 if the transition is invalid or the study is not found.                    |
| POST   | `/studies/{study_id}/irb`    | `IRBRequest`           | Attach IRB approval to a study. Accepts protocol number, approved date, and expiry date.                                   |

### Participants

| Method | Path                                           | Request Model         | Description                                                                                                                    |
|--------|------------------------------------------------|-----------------------|--------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/participants`             | `EnrollRequest`       | Enroll a participant in a study. Accepts an optional demographic group designation.                                            |
| GET    | `/studies/{study_id}/participants`             | ---                   | List all participants enrolled in a study.                                                                                     |
| POST   | `/participants/{participant_id}/withdraw`      | ---                   | Withdraw a participant from their study. Updates status and records the withdrawal timestamp.                                  |
| POST   | `/participants/{participant_id}/adverse-event` | `AdverseEventRequest` | Record an adverse event for a participant with a description and a required severity (`mild`, `moderate`, `severe`, `urgent_help_suggested`); 422 otherwise. |

### Data Collection & Analysis

| Method | Path                             | Request Model      | Description                                                                                                                              |
|--------|----------------------------------|--------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/data`       | `DataPointRequest` | Record a data point for a study. Accepts participant ID, metric name, numeric value, and optional quality score (0.0--1.0, default 1.0). |
| GET    | `/studies/{study_id}/data`       | ---                | Retrieve collected data for a study. Accepts optional `metric` query parameter to filter by metric name.                                 |
| GET    | `/studies/{study_id}/statistics` | ---                | Count the study's participants (enrolled, withdrawn), adverse events and data points, and summarise each metric: count, distinct participants, mean, sample standard deviation (`null` for one value), minimum, maximum. Every recorded data point counts. |
| GET    | `/studies/{study_id}/export`     | ---                | Download every data point of the study, oldest first, as a file named after the study. `format` is `json` (default) or `csv`; any other value is refused with 422. CSV columns: `datapoint_id, study_id, participant_id, metric, value, recorded_at`. |

### Publications & Templates

| Method | Path                               | Request Model        | Description                                                                                                                |
|--------|------------------------------------|----------------------|----------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/publications` | `PublicationRequest` | Create a publication record linked to a study. Accepts title, journal name, DOI, and PubMed ID.                            |
| GET    | `/publications`                    | ---                  | List publications. Accepts optional `study_id` query parameter to filter by study.                                         |
| GET    | `/templates`                       | ---                  | List available study templates (pre-configured study designs for common entrainment research protocols).                   |
| GET    | `/templates/{template_id}`         | ---                  | Retrieve a study template by ID. Returns 404 if not found.                                                                 |
| GET    | `/dashboard`                       | ---                  | Retrieve the research dashboard with aggregate metrics across all studies (active count, total participants, data points). |

### Research Request Models

**InstitutionRequest:**

``` json
{
  "name": "MIT Media Lab",
  "country": "US",
  "irb_name": "MIT COUHES",
  "irb_contact": "couhes@mit.edu"
}
```

**ResearcherRequest:**

``` json
{
  "name": "Dr. Alice Wavelet",
  "email": "a.wavelet@mit.edu",
  "institution_id": "inst_abc123",
  "orcid": "0000-0001-2345-6789",
  "role": "investigator"
}
```

**StudyRequest:**

``` json
{
  "title": "Gamma entrainment effects on working memory",
  "pi_id": "res_abc123",
  "institution_id": "inst_abc123",
  "template_id": "tmpl_gamma_wm",
  "target_enrollment": 60
}
```

**StatusAdvanceRequest:**

``` json
{
  "new_status": "active"
}
```

**IRBRequest:**

``` json
{
  "protocol_number": "IRB-2026-0042",
  "approved_date": "2026-01-15",
  "expiry_date": "2027-01-15"
}
```

**EnrollRequest:**

``` json
{
  "demographic_group": "18-30"
}
```

**AdverseEventRequest:**

``` json
{
  "description": "Mild headache reported after 40-Hz session",
  "severity": "mild"
}
```

`severity` is required and is one of `mild`, `moderate`, `severe` and `urgent_help_suggested`, the reporter's own label (no diagnosis). An unknown or omitted value is answered 422 with the accepted values and nothing is recorded; until 2026-11-25 an omitted value was recorded as `mild`.

**DataPointRequest:**

``` json
{
  "participant_id": "part_xyz789",
  "metric": "alpha_power",
  "value": 12.7,
  "quality_score": 0.95
}
```

**PublicationRequest:**

``` json
{
  "title": "Closed-loop gamma entrainment improves working memory",
  "journal": "Frontiers in Neuroscience",
  "doi": "10.3389/fnins.2026.12345",
  "pmid": "39876543"
}
```

## Research Data Export

**Module:** `src/fluctara/research/export.py`

The `ResearchExporter` converts study data records to portable research formats for use in statistical software (R, SPSS, Stata) and archival storage. Three output formats are supported:

| Format   | Extension | Description                                                                                                                                                                                               |
|----------|-----------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **CSV**  | `.csv`    | UTF-8 encoded, RFC 4180 compliant. Column headers derived from record keys. Compatible with all statistical tools.                                                                                        |
| **JSON** | `.json`   | Structured export with `study_id`, `record_count`, and `data` array. Preserves all field types without lossy string conversion.                                                                           |
| **HDF5** | `.h5`     | Binary columnar format via `h5py`. Numeric columns stored as float64 arrays; string columns as variable-length UTF-8. Falls back to JSON if `h5py` is not installed (format reported as `hdf5_fallback`). |

### Usage

``` python
from fluctara.research.export import ResearchExporter

exporter = ResearchExporter()
records = engine.get_study_data("study_abc")

# CSV export
result = exporter.export(records, fmt="csv", study_id="study_abc")
with open(result.filename, "wb") as f:
    f.write(result.content)

# Filter by metric before export
result = exporter.export(records, fmt="json", metric="evs_avg")
```

### ExportResult Fields

| Field          | Type  | Description                                               |
|----------------|-------|-----------------------------------------------------------|
| `format`       | str   | Output format (`csv`, `json`, `hdf5`, or `hdf5_fallback`) |
| `record_count` | int   | Number of records in the export                           |
| `byte_size`    | int   | Size of the export content in bytes                       |
| `content`      | bytes | Raw export data ready for writing to file or streaming    |
| `filename`     | str   | Suggested filename (e.g., `study_abc.csv`)                |

The `available_formats()` method returns the list of formats supported by the current installation, accounting for whether `h5py` is available.

## Research Collaboration

**Module:** `src/fluctara/api/v1/researchcollab.py` **Prefix:** `/api/v1/researchcollab`

Manages data sharing agreements, access requests, threaded comments, dataset versioning, and multi-site coordination. All endpoints are ORM-backed via `ORMCollaborationStore`.

Every endpoint in this section requires a deployment operator from a verified JWT
and the current `FLUCTARA_OPERATOR_USERS` allowlist. The default is deny: anonymous
callers receive 401 and signed nonoperators receive 403. Role changes and existing
operator suspensions apply through the normal authentication middleware.

This is an operator console for shared records, not a study-membership or consent
system. Free-text agreement parties grant no account authority. Verified study
membership, recipient-specific sharing, consent/revocation and actual dataset
delivery remain pending; activating an agreement only changes its stored status.
The current routes retain three functional limits: site creation ignores the
parsed PI name/enrolment target, version publication stores only the tag, and
activity is an empty feed. These records do not qualify research sharing.

### Data Sharing Agreements (DSA)

| Method | Path                     | Request Model      | Description                                                                                                                  |
|--------|--------------------------|--------------------|------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/dsa`                   | `CreateDSARequest` | Create a data sharing agreement for a study. Stores study, title and party identifiers; parsed data types, purpose and expiry are not passed to the store.     |
| GET    | `/dsa`                   | ---                | List DSAs. Accepts optional `study_id` query parameter to filter by study.                                                   |
| GET    | `/dsa/{dsa_id}`          | ---                | Retrieve a DSA by ID. Returns 404 if not found.                                                                              |
| POST   | `/dsa/{dsa_id}/activate` | ---                | Set a DSA status to active; this does not deliver or authorise data sharing. Returns 400 if the DSA cannot be activated.                           |
| POST   | `/dsa/{dsa_id}/revoke`   | ---                | Revoke an active DSA. The revoking identity comes from the authenticated operator token. Returns 400 if the DSA cannot be revoked. |

### Access Requests

| Method | Path                          | Request Model       | Description                                                                                                       |
|--------|-------------------------------|---------------------|-------------------------------------------------------------------------------------------------------------------|
| POST   | `/access`                     | `AccessRequestBody` | Submit a data access request under a DSA. Requires the DSA ID and justification; requester comes from the operator token. |
| POST   | `/access/{request_id}/review` | `ReviewBody`        | Approve or deny an access request. Uses the operator token as reviewer and the approval boolean; the parsed note is not stored.                |
| GET    | `/access`                     | ---                 | List access requests. Accepts optional `dsa_id` query parameter to filter by agreement.                           |

### Comments & Discussion

| Method | Path                                              | Request Model | Description                                                                              |
|--------|---------------------------------------------------|---------------|------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/comments`                    | `CommentBody` | Add a comment to a study discussion. Supports threaded replies via optional `parent_id`. |
| GET    | `/studies/{study_id}/comments`                    | ---           | List stored study comments, including roots and replies.                                                 |
| GET    | `/studies/{study_id}/comments/{parent_id}/thread` | ---           | Retrieve a comment thread (all replies to a parent comment).                             |

### Dataset Versioning

| Method | Path                                            | Request Model        | Description                                                                                                           |
|--------|-------------------------------------------------|----------------------|-----------------------------------------------------------------------------------------------------------------------|
| POST   | `/datasets/{dataset_id}/versions`               | `DatasetPublishBody` | Publish a new version of a dataset. Stores the version tag; parsed record count, size and content hash are not forwarded. |
| GET    | `/datasets/{dataset_id}/versions`               | ---                  | List all published versions of a dataset.                                                                             |
| GET    | `/datasets/{dataset_id}/versions/{version_tag}` | ---                  | Retrieve a specific dataset version. Returns 404 if not found.                                                        |

### Multi-Site Coordination

| Method | Path                          | Request Model | Description                                                                                                          |
|--------|-------------------------------|---------------|----------------------------------------------------------------------------------------------------------------------|
| POST   | `/sites`                      | `AddSiteBody` | Store study ID, site name and institution; parsed PI name and enrolment target are not forwarded. |
| GET    | `/sites`                      | ---           | List research sites. Accepts optional `study_id` query parameter to filter.                                          |
| GET    | `/sites/{site_id}`            | ---           | Retrieve a site by ID. Returns 404 if not found.                                                                     |
| PATCH  | `/sites/{site_id}/status`     | ---           | Update a site's status. Accepts `status` as a query parameter. Returns 404 if not found.                             |
| PATCH  | `/sites/{site_id}/enrollment` | ---           | Update a site's current enrollment count. Accepts `count` as a query parameter. Returns 404 if not found.            |

### Activity Feed

| Method | Path        | Request Model | Description                                                                                                      |
|--------|-------------|---------------|------------------------------------------------------------------------------------------------------------------|
| GET    | `/activity` | ---           | Retrieve the collaboration activity feed. Accepts optional `study_id` and `limit` (1–200, default 50) query parameters. |

### Collaboration Request Models

**CreateDSARequest:**

``` json
{
  "study_id": "study_abc123",
  "title": "EEG Data Sharing for Multi-Site Gamma Study",
  "parties": ["inst_mit", "inst_stanford"],
  "data_types": ["eeg_raw", "demographics", "outcomes"],
  "purpose": "Cross-site analysis of gamma entrainment efficacy",
  "expires_at": "2027-12-31"
}
```

**AccessRequestBody:**

``` json
{
  "dsa_id": "dsa_abc123",
  "requester": "res_xyz789",
  "justification": "Meta-analysis of alpha power changes across sites"
}
```

**ReviewBody:**

``` json
{
  "approved": true,
  "reviewer": "admin",
  "note": "Approved for read-only access to de-identified data"
}
```

**CommentBody:**

``` json
{
  "author": "res_abc123",
  "body": "Should we adjust the protocol duration for site B?",
  "parent_id": null
}
```

**DatasetPublishBody:**

``` json
{
  "version_tag": "v2.1.0",
  "record_count": 15000,
  "size_bytes": 52428800,
  "content_hash": "sha256:a1b2c3d4e5f6...",
  "published_by": "res_abc123"
}
```

**AddSiteBody:**

``` json
{
  "study_id": "study_abc123",
  "name": "Stanford Sleep Lab",
  "institution": "inst_stanford",
  "pi_name": "Dr. Bob Neuron",
  "target_enrollment": 30
}
```

## Federated Learning & Privacy

**Module:** `src/fluctara/api/v1/federated.py` **Prefix:** `/api/v1/federated`

Participants, experiments and rounds form a shared ORM-backed deployment registry. Every registry read and write requires the existing operator role resolved from verified JWT identity and `FLUCTARA_OPERATOR_USERS`. An unset or empty allowlist denies access; changes take effect on the next request. Anonymous callers receive 401 and authenticated non-operators receive 403. Participant user_id records the operator token and cannot be supplied by the body.

Stored training rounds use plain FedAvg without differential privacy. Their privacy report says so explicitly. The stateless `/aggregate` and `/stats/private` requests apply their own calibrated DP release and remain available to authenticated callers. This surface does not implement FedProx or a persisted per-experiment DP budget.

Round rules: a revoked participant cannot join, submit or count in an aggregate; a repeated join is listed once; a round starts only with at least `min_participants` active members; each active member submits once, with the round's weight length; a round is aggregated once, from at least `min_participants` active members' updates (updates of members revoked after submitting are left out). Refusals answer 409, a malformed update 422.

The native `/api/v1/hub` partner and webhook reads/writes also require an operator because their shared records include managed API keys and webhook secrets. Authenticated template catalogue reads remain available. Research collaboration membership and recipient-sharing qualification remain separate requirements.

| Method | Path | Request model | Access | Behaviour |
|---|---|---|---|---|
| POST | /aggregate | GlobalSyncRequest | Authenticated | Clip and average submitted updates, then apply calibrated Laplace or Gaussian noise. |
| GET | /status | --- | Operator | Report the active federation roster count to an authorised operator. |
| POST | /participants | ParticipantCreate | Operator | Register a participant with the authenticated operator as provenance. |
| GET | /participants | --- | Operator | Return the deployment federation roster to an authorised operator. |
| GET | /participants/{pid} | --- | Operator | Read one federation participant after operator authorisation. |
| POST | /participants/{pid}/revoke | --- | Operator | Revoke a participant after deployment operator authorisation. |
| POST | /experiments | ExperimentCreate | Operator | Create a shared federation experiment as an authorised operator. |
| GET | /experiments | --- | Operator | List the shared experiment registry after operator authorisation. |
| GET | /experiments/{eid} | --- | Operator | Read one shared experiment after operator authorisation. |
| POST | /experiments/{eid}/join | --- | Operator | Enroll an existing participant by participant_id query parameter (once); missing records return404, a revoked participant 409. |
| POST | /experiments/{eid}/rounds/start | --- | Operator | Start a shared experiment round; missing experiment returns404, fewer active members than min_participants 409. |
| POST | /rounds/{rid}/submit | RoundSubmit | Operator | Submit participant_id, weights and num_samples once per active member; missing records return404, a non-member, revoked, repeated or late update 409, a different weight length 422. |
| POST | /rounds/{rid}/aggregate | --- | Operator | Apply sample-weighted FedAvg without DP over active members' updates, once; no submissions return400, a missing round404, below quorum or repeated 409. |
| GET | /rounds/{rid} | --- | Operator | Read the shared round after deployment operator authorisation. |
| GET | /experiments/{eid}/history | --- | Operator | Read the shared experiment history after operator authorisation. |
| GET | /experiments/{eid}/privacy | --- | Operator | Report plain FedAvg rounds: mechanism none, epsilon_spent zero, rounds_apply_dp false. |
| POST | /stats/private | PrivateStatRequest | Authenticated | Return a clamped, noised mean with epsilon, n, mechanism and sensitivity; no variance is returned. |

### Federated Request Models

**ParticipantCreate:**

```json
{
  "display_name": "Lab Alpha",
  "data_samples": 5000
}
```

**ExperimentCreate:**

```json
{
  "name": "Cross-site EEG classifier",
  "min_participants": 3
}
```

**RoundSubmit:**

```json
{
  "participant_id": "part_abc123",
  "weights": [
    0.12,
    -0.34,
    0.56
  ],
  "num_samples": 1200
}
```

**PrivateStatRequest:**

```json
{
  "values": [
    0.2,
    0.4,
    0.7
  ],
  "epsilon": 1.0,
  "delta": 1e-05,
  "mechanism": "gaussian",
  "lower": 0.0,
  "upper": 1.0
}
```

**GlobalSyncRequest:**

```json
{
  "updates": [
    {
      "protocol_id": "protocol.example",
      "parameters": {
        "w": 0.3
      },
      "evs_score": 1.0
    }
  ],
  "epsilon": 1.0,
  "delta": 1e-05,
  "clip_norm": 1.0,
  "mechanism": "laplace"
}
```

## BIDS-EEG v1.9.0 export and validation

`POST /api/v2/research-export/export` with `format="bids"` exports EEG rows as a BIDS Specification v1.9.0 dataset. The code is split by responsibility:

| Module | Responsibility |
|---|---|
| `src/fluctara/research/bids_model.py` | Recordings, channels, events, export policy, privacy classification, validation report, manifest, errors |
| `src/fluctara/research/brainvision.py` | BrainVision Core Data Format 1.0 writer and reader (`.vhdr`, `.vmrk`, little-endian `IEEE_FLOAT_32` `.eeg`) |
| `src/fluctara/research/bids_telemetry.py` | Typed telemetry companion under `derivatives/fluctara-telemetry/` (JSON Lines, Parquet, or HDF5) |
| `src/fluctara/research/bids_validation.py` | BIDS rule checks, personal-data scan, optional official `bids-validator` |
| `src/fluctara/research/bids_export.py` | Consent filter, subject labels, staging, fail-closed validation, publication |
| `src/fluctara/clinicalvalidation/research_export_bids.py` | Research-export EEG rows to recordings |

**From rows to recordings.**

- Rows are grouped per participant and session, after withdrawn participants have been removed.
- Each participant's id is used only for the consent check and the subject label.
- Each sample's time is used only for ordering and the sample interval, never written.
- Everything written comes from the de-identified rows: channel values, device, session label, protocol name, and age. A field that `full` de-identification drops never reaches the dataset.
- The sampling rate is a declared rate (`sampling_frequency_hz`, `sampling_rate_hz`, `sampling_frequency` or `sampling_rate`), or one over the median interval between sample times.

**What is refused.** The export is refused, and nothing is guessed or filled in, when:

- a row names no participant;
- a sample lacks a channel, or the same channel appears twice at one time;
- the intervals deviate from the median by more than 1 %;
- a declared rate disagrees with the times;
- a single sample, or rows without times, have no declared rate.

**Subject labels.**

| Level | Subject label | Classification |
|---|---|---|
| `pseudonymized`, `full` | `sub-` and 16 hex digits of an HMAC-SHA256 pseudonym (`fluctara.config.require_privacy_hmac_key`; production fails closed without `FLUCTARA_PRIVACY_HMAC_KEY` of at least 32 bytes) | `personal_data_pseudonymised` |
| `none` | the participant's own ASCII letters and digits | `personal_data_identified` |

An identified export that would give two participants one label is refused. A participant with several sessions gets numbered runs, in time order.

**Validation before publication.** The staged dataset is published only when it passes:

- the BIDS rules;
- a scan of every text and Parquet file for e-mail addresses, phone numbers and raw participant ids. A Parquet file that cannot be read is itself a finding;
- when installed or required, the official `bids-validator`. A validator that cannot start, times out or prints no report counts as an error.

**BrainVision details.** The marker file carries no acquisition date. The reader refuses a `DataFile` or `MarkerFile` that is not a file beside the header.
