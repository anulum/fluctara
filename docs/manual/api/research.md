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
| POST   | `/participants/{participant_id}/adverse-event` | `AdverseEventRequest` | Record an adverse event for a participant. Accepts a description and severity level (`mild`, `moderate`, `severe`, `serious`). |

### Data Collection & Analysis

| Method | Path                             | Request Model      | Description                                                                                                                              |
|--------|----------------------------------|--------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/data`       | `DataPointRequest` | Record a data point for a study. Accepts participant ID, metric name, numeric value, and optional quality score (0.0--1.0, default 1.0). |
| GET    | `/studies/{study_id}/data`       | ---                | Retrieve collected data for a study. Accepts optional `metric` query parameter to filter by metric name.                                 |
| GET    | `/studies/{study_id}/statistics` | ---                | Compute descriptive statistics for a study's data (means, standard deviations, participant counts, effect sizes).                        |
| GET    | `/studies/{study_id}/export`     | ---                | Export study data. Accepts `format` query parameter (`json` or `csv`, default `json`).                                                   |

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

### Data Sharing Agreements (DSA)

| Method | Path                     | Request Model      | Description                                                                                                                  |
|--------|--------------------------|--------------------|------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/dsa`                   | `CreateDSARequest` | Create a data sharing agreement for a study. Accepts title, party identifiers, data types, purpose, and optional expiry.     |
| GET    | `/dsa`                   | ---                | List DSAs. Accepts optional `study_id` query parameter to filter by study.                                                   |
| GET    | `/dsa/{dsa_id}`          | ---                | Retrieve a DSA by ID. Returns 404 if not found.                                                                              |
| POST   | `/dsa/{dsa_id}/activate` | ---                | Activate a DSA, enabling data sharing under its terms. Returns 400 if the DSA cannot be activated.                           |
| POST   | `/dsa/{dsa_id}/revoke`   | ---                | Revoke an active DSA. Accepts optional `actor` query parameter (default `system`). Returns 400 if the DSA cannot be revoked. |

### Access Requests

| Method | Path                          | Request Model       | Description                                                                                                       |
|--------|-------------------------------|---------------------|-------------------------------------------------------------------------------------------------------------------|
| POST   | `/access`                     | `AccessRequestBody` | Submit a data access request under a DSA. Requires the DSA ID, requester identity, and a justification statement. |
| POST   | `/access/{request_id}/review` | `ReviewBody`        | Approve or deny an access request. Accepts reviewer identity, approval boolean, and optional note.                |
| GET    | `/access`                     | ---                 | List access requests. Accepts optional `dsa_id` query parameter to filter by agreement.                           |

### Comments & Discussion

| Method | Path                                              | Request Model | Description                                                                              |
|--------|---------------------------------------------------|---------------|------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/comments`                    | `CommentBody` | Add a comment to a study discussion. Supports threaded replies via optional `parent_id`. |
| GET    | `/studies/{study_id}/comments`                    | ---           | List all top-level comments for a study.                                                 |
| GET    | `/studies/{study_id}/comments/{parent_id}/thread` | ---           | Retrieve a comment thread (all replies to a parent comment).                             |

### Dataset Versioning

| Method | Path                                            | Request Model        | Description                                                                                                           |
|--------|-------------------------------------------------|----------------------|-----------------------------------------------------------------------------------------------------------------------|
| POST   | `/datasets/{dataset_id}/versions`               | `DatasetPublishBody` | Publish a new version of a dataset. Accepts version tag, record count, size in bytes, content hash, and publisher ID. |
| GET    | `/datasets/{dataset_id}/versions`               | ---                  | List all published versions of a dataset.                                                                             |
| GET    | `/datasets/{dataset_id}/versions/{version_tag}` | ---                  | Retrieve a specific dataset version. Returns 404 if not found.                                                        |

### Multi-Site Coordination

| Method | Path                          | Request Model | Description                                                                                                          |
|--------|-------------------------------|---------------|----------------------------------------------------------------------------------------------------------------------|
| POST   | `/sites`                      | `AddSiteBody` | Add a research site to a multi-site study. Accepts study ID, site name, institution, PI name, and target enrollment. |
| GET    | `/sites`                      | ---           | List research sites. Accepts optional `study_id` query parameter to filter.                                          |
| GET    | `/sites/{site_id}`            | ---           | Retrieve a site by ID. Returns 404 if not found.                                                                     |
| PATCH  | `/sites/{site_id}/status`     | ---           | Update a site's status. Accepts `status` as a query parameter. Returns 404 if not found.                             |
| PATCH  | `/sites/{site_id}/enrollment` | ---           | Update a site's current enrollment count. Accepts `count` as a query parameter. Returns 404 if not found.            |

### Activity Feed

| Method | Path        | Request Model | Description                                                                                                      |
|--------|-------------|---------------|------------------------------------------------------------------------------------------------------------------|
| GET    | `/activity` | ---           | Retrieve the collaboration activity feed. Accepts optional `study_id` and `limit` (default 50) query parameters. |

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

Supports federated model training with differential privacy guarantees. Participants contribute local model updates without sharing raw data. The server aggregates updates using configurable strategies (FedAvg, FedProx) and applies calibrated Gaussian or Laplace noise to preserve privacy budgets.

### Participants

| Method | Path                                    | Request Model        | Description                                                                                              |
|--------|-----------------------------------------|----------------------|----------------------------------------------------------------------------------------------------------|
| POST   | `/participants`                         | `ParticipantRequest` | Register a federated learning participant. Accepts user ID, display name, and initial data sample count. |
| GET    | `/participants`                         | ---                  | List participants. Accepts optional `status` query parameter to filter (`active`, `revoked`).            |
| GET    | `/participants/{participant_id}`        | ---                  | Retrieve a participant by ID. Returns 404 if not found.                                                  |
| POST   | `/participants/{participant_id}/revoke` | ---                  | Revoke a participant, removing them from future rounds. Returns 404 if not found.                        |

### Experiments

| Method | Path                                   | Request Model       | Description                                                                                                                                                                |
|--------|----------------------------------------|---------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/experiments`                         | `ExperimentRequest` | Create a federated learning experiment. Configures aggregation strategy, privacy mechanism, total epsilon budget, delta, and minimum participant threshold.                |
| GET    | `/experiments`                         | ---                 | List all experiments.                                                                                                                                                      |
| GET    | `/experiments/{experiment_id}`         | ---                 | Retrieve an experiment by ID. Returns 404 if not found.                                                                                                                    |
| POST   | `/experiments/{experiment_id}/join`    | ---                 | Join an experiment as a participant. Accepts `participant_id` as a query parameter. Returns 400 if the experiment is not active, not found, or the participant is revoked. |
| GET    | `/experiments/{experiment_id}/history` | ---                 | Retrieve the training history (all completed rounds with aggregated metrics and privacy spend).                                                                            |
| GET    | `/experiments/{experiment_id}/privacy` | ---                 | Retrieve the privacy report for an experiment showing epsilon consumed, epsilon remaining, delta, and per-round noise calibration. Returns 404 if not found.               |

### Training Rounds

| Method | Path                                        | Request Model   | Description                                                                                                                                                                                               |
|--------|---------------------------------------------|-----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/experiments/{experiment_id}/rounds/start` | ---             | Start a new training round for an experiment. Returns 400 if the privacy budget is exhausted or there are insufficient participants.                                                                      |
| POST   | `/rounds/{round_id}/submit`                 | `UpdateRequest` | Submit a local model update for a round. Accepts participant ID, weight vector, sample count, and loss value. Returns 400 if the round is not in the collecting state or the participant is not enrolled. |
| POST   | `/rounds/{round_id}/aggregate`              | ---             | Trigger aggregation for a round. Applies the configured aggregation strategy and differential privacy mechanism. Returns 400 if no updates have been submitted or the round is not found.                 |
| GET    | `/rounds/{round_id}`                        | ---             | Retrieve a round by ID with its status, participant count, and aggregated weights (if completed). Returns 404 if not found.                                                                               |

### Private Statistics

| Method | Path             | Request Model        | Description                                                                                                                                                                                                                          |
|--------|------------------|----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/stats/private` | `PrivateStatRequest` | Compute a differentially private statistic over provided values. Accepts an epsilon parameter and mechanism type (`gaussian` or `laplace`). Returns the privatized mean and variance with noise calibrated to the requested epsilon. |

### Federated Request Models

**ParticipantRequest:**

``` json
{
  "user_id": "usr_abc123",
  "display_name": "Lab Alpha",
  "data_samples": 5000
}
```

**ExperimentRequest:**

``` json
{
  "name": "Cross-site EEG classifier",
  "description": "Federated training of sleep stage classifier",
  "aggregation": "fed_avg",
  "privacy_mechanism": "gaussian",
  "epsilon_total": 10.0,
  "delta": 1e-5,
  "min_participants": 3
}
```

Supported `aggregation` values: `fed_avg`, `fed_prox`.

Supported `privacy_mechanism` values: `gaussian`, `laplace`.

**UpdateRequest:**

``` json
{
  "participant_id": "part_abc123",
  "weights": [0.12, -0.34, 0.56, 0.78, -0.91],
  "num_samples": 1200,
  "loss": 0.042
}
```

**PrivateStatRequest:**

``` json
{
  "values": [12.5, 13.1, 11.8, 14.2, 12.9],
  "epsilon": 1.0,
  "mechanism": "gaussian"
}
```
