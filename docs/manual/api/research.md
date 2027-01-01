<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Research platform and dataset export manual
-->

# Research Platform

This page covers research management, one-way ANOVA, data export,
research collaboration and federated learning with differential privacy.

## Research Management

**Module:** `src/fluctara/api/v1/research.py` **Prefix:** `/api/v1/research`

The signed-in account that creates a study owns it. Supplying another
investigator's `pi_id` does not transfer ownership. Use that same account
to read or update the study, its participants and measurements. A foreign
study or participant ID returns the same 404 as an unknown ID.

Institution and researcher records are shared across signed-in accounts.
Use a directory contact for `irb_contact`. The supplied ORCID and role describe
the researcher and grant no permissions. The study owner can retrieve the
template reference and enrolment target from the study record.

The owner can replace the IRB record with a POST and read it back with a GET.
Dates are stored as reported. The service does not verify approval or enforce
expiry. Records created before expiry was stored can lack `expiry_date`.

Reading study data returns the reported `quality_score` for new measurements.
The default is 1.0. Values outside 0–1 return HTTP 422. Older measurements can
lack this field. Quality does not weight the statistics or change the six
columns in the JSON and CSV exports. Publication records retain DOI and PMID.

Lists show the newest matching records first. When creation times tie,
the higher database row ID comes first. Filters apply before the size
limits below. Study statistics and exports include every matching record.

### Institutions & Researchers

| Method | Path            | Request Model        | Description                                                                                                           |
|--------|-----------------|----------------------|-----------------------------------------------------------------------------------------------------------------------|
| POST   | `/institutions` | `InstitutionRequest` | Register a research institution. Accepts name, country, and optional IRB contact information.                         |
| GET    | `/institutions` | ---                  | List up to 100 institutions. |
| POST   | `/researchers`  | `ResearcherRequest`  | Register a researcher and link them to an institution. Accepts name, email, institution ID, optional ORCID, and role. |
| GET    | `/researchers`  | ---                  | List up to 200 researchers matching the optional `institution_id`. |

### Studies

| Method | Path                         | Request Model          | Description                                                                                                                |
|--------|------------------------------|------------------------|----------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies`                   | `StudyRequest`         | Create a new study. Accepts title, principal investigator ID, institution ID, optional template ID, and target enrolment. |
| GET    | `/studies`                   | ---                    | List up to 50 owned studies matching the optional `status`. |
| GET    | `/studies/{study_id}`        | ---                    | Retrieve a study by ID. Returns 404 if not found.                                                                          |
| POST   | `/studies/{study_id}/status` | `StatusAdvanceRequest` | Set a status label without enforcing a transition order. Missing or foreign studies return 404.                    |
| POST   | `/studies/{study_id}/irb`    | `IRBRequest`           | Record the reported IRB details. Accepts protocol number, approved date, and expiry date.                                   |
| GET    | `/studies/{study_id}/irb`    | ---                    | Read the latest reported protocol number and dates. Returns 404 if the owner has no record for this study. |

### Participants

| Method | Path                                           | Request Model         | Description                                                                                                                    |
|--------|------------------------------------------------|-----------------------|--------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/participants`             | `EnrollRequest`       | Enrol a participant in a study. Accepts an optional demographic group designation.                                            |
| GET    | `/studies/{study_id}/participants`             | ---                   | List up to 100 registrations in this study, including withdrawn participants. |
| POST   | `/participants/{participant_id}/withdraw`      | ---                   | Mark the participant as withdrawn. Prior observations remain in the study and its data export.                                  |
| POST   | `/participants/{participant_id}/adverse-event` | `AdverseEventRequest` | Record an adverse event for a participant with a description and a required severity (`mild`, `moderate`, `severe`, `urgent_help_suggested`); 422 otherwise. |

### Data Collection & Analysis

| Method | Path                             | Request Model      | Description                                                                                                                              |
|--------|----------------------------------|--------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/data`       | `DataPointRequest` | Record a data point for a study. Accepts participant ID, metric name, numeric value, and optional quality score (0.0--1.0, default 1.0). |
| GET    | `/studies/{study_id}/data`       | ---                | List up to 500 points from this study matching the optional `metric`. |
| GET    | `/studies/{study_id}/statistics` | ---                | Count the study's participants (enrolled, withdrawn), adverse events and data points, and summarise each metric: count, distinct participants, mean, sample standard deviation (`null` for one value), minimum, maximum. Every recorded data point counts. |
| GET    | `/studies/{study_id}/export`     | ---                | Download every data point of the study, oldest first, as a file named after the study. `format` is `json` (default) or `csv`; any other value is refused with 422. CSV columns: `datapoint_id, study_id, participant_id, metric, value, recorded_at`. |
| POST   | `/bids-export`                   | `MultimodalBidsExportRequest` | Export consented BrainVision EEG, continuous physiological (`*_physio.tsv.gz`, `PhysioType: "generic"`), and BIDS v1.11.1 eye-tracking (`*_recording-<label>_physio.tsv.gz`, `PhysioType: "eyetrack"`) recordings with HED v8.3.0 event annotations as a validated BIDS v1.11.1 ZIP archive. Requires bearer authentication and `PUR-BIOMETRIC`, charges one durable export unit on delivery, and retains zero server residue. |

### Publications & Templates

| Method | Path                               | Request Model        | Description                                                                                                                |
|--------|------------------------------------|----------------------|----------------------------------------------------------------------------------------------------------------------------|
| POST   | `/studies/{study_id}/publications` | `PublicationRequest` | Create a publication record linked to a study. Accepts title, journal name, DOI, and PubMed ID.                            |
| GET    | `/publications`                    | ---                  | List up to 200 owned publications matching the optional `study_id`. |
| GET    | `/templates`                       | ---                  | List up to 50 stored templates. |
| GET    | `/templates/{template_id}`         | ---                  | Retrieve a study template by ID. Returns 404 if not found.                                                                 |
| GET    | `/dashboard`                       | ---                  | Return the full count of owned studies in `total_studies` and the newest 50 in `studies`. |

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

## Research core compatibility API

Use the prefix `/api/v3/research-core` and authenticate each request.
A restart clears these studies. Workers do not share them. The account
that creates a study owns it. Missing and foreign studies return 404
for details, IRB updates, enrolment and export. The participant list
is empty in either case.

The process keeps 16 studies per account and 16 participants per study.
The oldest entry leaves its list first. The recruitment count and
export receipt refer to retained enrolments. A study or participant
record larger than 64 KiB of UTF-8 JSON returns 422 before any change.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/status` | Study and participant counts for this account and the list of templates |
| GET | `/templates` | Accepted values for `study_type` |
| POST | `/study/create` | A draft with an ID, title and status |
| GET | `/study/{study_id}` | Investigator, institution, recruitment counts, status and IRB approval flag |
| POST | `/study/{study_id}/approve-irb` | Records `irb_number`, sets `irb_approved` to true and sets status to `irb_pending` |
| POST | `/study/{study_id}/participant/enroll` | Adds a participant and advances only a draft to `enrolling` |
| GET | `/study/{study_id}/participants` | Participant IDs, statuses and enrolment timestamps |
| POST | `/study/{study_id}/export` | A receipt with the study ID, format, privacy preference, participant count and timestamp |
| POST | `/analysis/ttest` | A two-sided paired test of post minus pre |
| POST | `/analysis/anova` | A one-way comparison of group means |
| POST | `/publication/generate-abstract` | Markdown and a word count excluding the title |

`/analysis/ttest` and `/analysis/anova` compute over values that may be body readings, so both first require the caller's `PUR-BIOMETRIC` choice and otherwise answer 403 `privacy_choice_required`; nothing is stored.

Create a study with `title`, `pi_name` and `institution`. The default
template is `rct_parallel`. An unknown template returns 400. The
`target_n` field accepts 1 through 100,000 and defaults to 100.
The enrolment route accepts `demographics` and `consent_version`.
Recording an IRB number does not independently verify approval.
Even with `include_pii` set to true, export returns no participant
records or downloadable file.

Supply equal-length `pre_data` and `post_data` arrays with at least
two finite values each for the paired test. Unequal lengths return 400.
For ANOVA, send a `groups` array with at least two groups of finite
measurements. A group with fewer than two observations returns 400.
Fewer than two groups or a nonfinite measurement returns 422.
The abstract formatter uses the supplied `title`, `methods`,
`results` and `conclusions`.

A null F statistic can mean either an undefined ratio or an infinite
one. For identical observations the p value is null. For distinct
constant groups it is zero. See the one-way ANOVA examples below.

## One-way ANOVA

Send `POST /api/v3/research-core/analysis/anova` with at least two independent
groups of finite measurements. Each group needs at least two observations.
The classical one-way F test assumes normal populations with equal variance.
The response includes the between-group and within-group degrees of freedom.
For finite results, the API rounds F and p to four decimal places and compares
the unrounded p value with 0.05.

For example, `{"groups": [[5, 5], [5, 5]]}` has no variation at all.
The ratio is undefined. The API returns `null` for both `f_statistic` and
`p_value`, with `significant` set to `false`.

If each group is constant but the constants differ, the limiting F statistic
is infinite. The API represents it as `null` with `p_value` equal to 0 and
`significant` set to `true`. Check the observations before interpreting this
degenerate case. Equal means with positive within-group variance give F = 0
and p = 1.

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

## Research archive API

Use the authenticated `/api/v2/research-export` routes to download a ZIP
of records you supply. Consent records, pseudonyms and the audit log
belong to the calling account and live in the server process.

Numbers in a JSON or CSV export must be finite. This includes nested
objects and lists in CSV cells and the CSV files supplied for Excel.
If a selected record still contains a non-finite number after filtering
and de-identification, the server returns HTTP 400. It records no export
and spends no export unit. The text `"NaN"` remains a string.

A grant belongs to the exact pair of participant and study IDs. Colons in
either ID are literal characters. Granting consent for another pair cannot
restore records withheld after a withdrawal.

With `include_data_dictionary` enabled, the ZIP contains the same variable
definitions in `data_dictionary.json` and `data_dictionary.csv`. Python
callers can annotate the result of `DataDictionary.generate([DataType.ALL])`.
Those edits do not affect later exports or other accounts.

In Python, omit `participant_ids` or use `None` to export all eligible
participants. An empty list raises `ResearchExportRefusal` before the
service creates a ZIP or logs an export.

- `GET /formats`, `GET /data-types` and `GET /deidentification-levels`
  list the available options.
- `POST /consent/record` records a versioned grant for a participant and
  study. `POST /consent/withdraw` withdraws it or returns 404 if absent.
- `GET /consent/check` checks a participant's grant and
  `GET /consent/participants` lists granted participants for a study.
  Both accept an optional `consent_type`.
- `GET /audit-log` returns the latest entries in chronological order.
  The default limit is 100 and the maximum is 1,000.

For `POST /export`, send the record groups in `data` at the top level.
Place all options either alongside `data` or inside a sibling `request`
object. Mixing the two shapes or nesting `data` inside `request` returns
400. Omit `participant_ids` or use null to apply no participant filter.
An explicit empty list returns 400. If a selection contains no participants,
stop before requesting the export.

At `deidentification_level: full`, the service pseudonymises participant
IDs, removes direct identifiers and reduces dates to midnight on the
first day of the month. This includes EEG timestamps in seconds. Numeric
measurements declared for the selected table, including questionnaire
scores and EEG sampling rates, keep their values. Boolean flags remain
intact outside time and identifier fields. The service still treats other
numbers as possible times in seconds and recognisable date strings as
dates. For example, `heart_rate: 72` stays 72 in `biometrics` but becomes
a date in January 1970 in an unrelated table.

When you select participants, every ID on a row must belong to your
selection. Rows without an ID are left out. The filter reads
`participant_id`, `user_id` and `subject_id` in any letter case. It
compares IDs as text, ignoring surrounding spaces. A blank ID in the
selection returns HTTP 400.

The ZIP metadata and Python result configuration now report
`participant_filter_applied` instead of listing `participant_ids`.
The account audit log retains the selection. In Python,
`ExportConfig.to_dict()` still includes the input IDs. Use
`ExportConfig.delivery_options()` for the shareable configuration.

The filter selects records before the service withholds participants
whose consent was withdrawn. Set `study_id` to check that study and
unscoped withdrawals. Without a study, a withdrawal in any study counts.
A missing grant alone does not exclude a record. Supply only records
you are authorised to export.

A successful response costs one export unit. The server discards the
archive and retains an audit entry. Read `X-Fluctara-Export-Records`
and `X-Fluctara-Export-Withheld` for the delivered and withheld totals.
Refused requests release the reservation.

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
| PATCH  | `/sites/{site_id}/enrollment` | ---           | Update a site's current enrolment count. Accepts `count` as a query parameter. Returns 404 if not found.            |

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

Stored training rounds use plain FedAvg without differential privacy. Their privacy report says so explicitly. The stateless `/aggregate` and `/stats/private` requests apply their own calibrated DP release and remain available to authenticated callers who hold the `PUR-BIOMETRIC` choice, since the values they release may be readings. This surface does not implement FedProx or a persisted per-experiment DP budget.

Round rules: a revoked participant cannot join, submit or count in an aggregate; a repeated join is listed once; a round starts only with at least `min_participants` active members; each active member submits once, with the round's weight length; a round is aggregated once, from at least `min_participants` active members' updates (updates of members revoked after submitting are left out). Refusals answer 409, a malformed update 422.

Use nonblank labels for participants and experiments. Set
`min_participants` to at least 1 (default 2). The sample counts
`data_samples` and `num_samples` default to zero. Counts must be
nonnegative signed 64-bit integers. Send finite JSON numbers for
weights, scores, parameters and privacy settings. Booleans and quoted
numbers return 422. A rejected submission leaves the member's slot open.

Each round weights updates by sample count. If all counts are zero,
the round uses equal weights. Otherwise a zero count contributes no
weight. The registry sums weighted values exactly before dividing, so
large opposing terms can cancel without losing smaller contributions.
A round with invalid stored counts or inconsistent dimensions returns
409 and stays open.

For `/aggregate`, use the same nonblank `protocol_id` for every update.
A mixed batch returns 422. For `/stats/private`, supply an increasing
interval whose sensitivity can be represented as a positive finite
number. Gaussian calibration supports epsilon up to 500. An unavailable
calibration or unrepresentable release returns 400.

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
| POST | /experiments/{eid}/join | --- | Operator | Enrol an existing participant by participant_id query parameter (once); missing records return404, a revoked participant 409. |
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

A release takes at most 1 000 updates, and all of them together name at most
1 000 different parameters; more is refused with HTTP 422.

## BIDS multimodal export and validation (v1.9.0 EEG / v1.11.1 multimodal)

`POST /api/v2/research-export/export` with `format="bids"` exports pure EEG rows as a BIDS Specification v1.9.0 dataset, and `POST /api/v1/research/bids-export` exports structured multimodal BIDS v1.11.1 EEG, continuous physiological (`*_physio.tsv.gz`, `PhysioType: "generic"`), and eye-tracking (`*_recording-<label>_physio.tsv.gz`, `PhysioType: "eyetrack"`) datasets with Hierarchical Event Descriptors (HED v8.3.0) annotations as a deterministic ZIP archive. The code is split by responsibility:

| Module | Responsibility |
|---|---|
| `src/fluctara/research/bids_model.py` | Recordings, channels, events (including optional HED strings), export policy (`BIDSVersion` v1.9.0 / v1.11.0 / v1.11.1), privacy classification, validation report, manifest, errors |
| `src/fluctara/research/bids_event_table.py` | Shared reader for EEG and behavioural event rows, trial labels and timing |
| `src/fluctara/research/bids_hed.py` | HED v8.3.0 syntax validation, `HED8.3.0.xml`-verified Fluctara trial-type HED map, and `*_events.json` sidecar builder/validator (including `StimulusPresentation`) |
| `src/fluctara/research/bids_multimodal_io.py` | Canonical BIDS v1.11.1 entity stem builder (`run` before `recording`), deterministic `mtime=0` gzip writer, and bounded decompression |
| `src/fluctara/research/bids_multimodal.py` | Continuous physiological (`*_physio.tsv.gz`, `PhysioType: "generic"`) records and codec (re-exporting eye-tracking symbols) |
| `src/fluctara/research/bids_eyetrack.py` | BIDS v1.11.1 eye-tracking (`*_recording-<label>_physio.tsv.gz`, `PhysioType: "eyetrack"`, `RecordedEye`, `SampleCoordinateSystem`, `BidsStimulusPresentation`, required `timestamp`/`x_coordinate`/`y_coordinate` initial columns) |
| `src/fluctara/research/brainvision.py` | BrainVision Core Data Format 1.0 writer and reader (`.vhdr`, `.vmrk`, little-endian `IEEE_FLOAT_32` `.eeg`) |
| `src/fluctara/research/bids_telemetry.py` | Typed telemetry companion under `derivatives/fluctara-telemetry/` (JSON Lines, Parquet, or HDF5) |
| `src/fluctara/research/bids_multimodal_validation.py` | Canonical BIDS v1.11.1 filename entity-order checks, `PhysioType` (`generic`/`eyetrack`) and `StimulusPresentation` checks |
| `src/fluctara/research/bids_validation.py` | Dataset checks for EEG, physio, eye-tracking and HED and the combined validation report |
| `src/fluctara/research/bids_validator.py` | Discovery and execution of the optional official `bids-validator` |
| `src/fluctara/research/bids_validator_report.py` | Errors and HED warnings from legacy v1 and Deno v2/v3 validator reports |
| `src/fluctara/research/bids_privacy.py` | Personal-data checks for text, compressed TSV and Parquet files |
| `src/fluctara/research/bids_export.py` | Consent filter, subject labels, multimodal staging (`export_bids_multimodal_dataset`), fail-closed validation, atomic publication |
| `src/fluctara/api/v1/research_bids.py` | Authenticated `POST /api/v1/research/bids-export` endpoint with durable export-unit accounting, ephemeral staging, deterministic ZIP streaming, and caller-safe refusals |
| `src/fluctara/clinicalvalidation/research_export_bids.py` | Research-export EEG rows to recordings |

**From rows to recordings.**

- Rows are grouped per participant and session, after withdrawn participants have been removed.
- Each EEG row must identify one participant. The fields `participant_id`,
  `user_id` and `subject_id` are read in any letter case. Nonblank values
  must agree after conversion to text and removal of surrounding spaces.
- Participant and session IDs accept text and finite numbers. A missing
  or null `session_id` groups with an empty label. Session zero has its
  own label and stays separate from an unlabelled recording.
- Sample timestamps without a time zone use UTC. Timestamps with an
  offset refer to the corresponding UTC instant. This rule applies to
  both sample order and run order on every server.
- Conversion refuses timing values that overflow the recording duration,
  sampling rate or BrainVision interval. An interval that rounds to zero
  at six decimal places in microseconds is also refused.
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

- the BIDS rules across EEG (`*_eeg.json`/BrainVision), continuous physiological (`*_physio.tsv.gz`/`*_physio.json`, `run` before `recording`), BIDS v1.11.1 eye-tracking (`PhysioType: "eyetrack"` inside `beh` or `eeg` with `recording-<label>`, `timestamp`/`x_coordinate`/`y_coordinate` initial columns, and `BIDSVersion` ≥ `1.11.0`), and HED v8.3.0 event annotations (`HEDVersion` required in `dataset_description.json` whenever HED annotations are present);
- a scan of every text, gzipped TSV (bounded to 64 MiB decompressed), and Parquet file for e-mail addresses, phone numbers and raw participant ids. The scanner reads Parquet in batches and checks each column separately. An unreadable file in any of these formats blocks publication. The report names the file and retains findings from the other files in the dataset.
- the official `bids-validator` when installed or required. A launch failure, timeout, unreadable issue list or unsuccessful exit blocks publication. A successful command with only warnings passes.

The validation functions use `official_validator_bin` first, then `FLUCTARA_BIDS_VALIDATOR_BIN`, then `bids-validator` on `PATH`. Set `require_official_validator=True` or `FLUCTARA_BIDS_REQUIRE_OFFICIAL_VALIDATOR=1` to reject datasets when the executable is absent. An explicit path that fails to run always produces an error.

The default limits are 15 seconds for `--version` and 60 seconds for `--json`. For a different waiting budget, pass `official_validator_timeouts=BidsValidatorTimeouts(version_s=15, validation_s=120)` to `validate_bids_eeg_dataset` or `validate_bids_multimodal_dataset`. The lower-level `run_official_bids_validator` accepts the same limits as `timeouts`. Each limit must be finite and nonnegative. Zero allows no wait.

To review an archived run, use `parse_official_bids_validator_report(output, returncode=status)` from `fluctara.research`. Supply the original JSON output and exit status. The function reads legacy `issues.errors` and schema `issues.issues` lists. It returns the original validation errors when available and a diagnostic if a failed command supplies none.

EEG sidecars must contain a JSON object with a positive, finite numeric
sampling frequency. Event rows require a nonempty trial type and finite,
nonnegative onset and duration. Onsets can be equal. Invalid timing does
not change the previous accepted onset. The validator reports malformed
EEG and behavioural tables in `errors` and continues inspecting the other files.

Dataset validation checks timing and HED annotations in one pass through
each event table. The privacy scan still reads each file separately.
`validate_events_hed_files` checks annotations alone, so a table without
timing columns can still be inspected. An unreadable table or sidecar
produces a diagnostic. A missing optional JSON sidecar is allowed.

**Multimodal physiological and eye-tracking details.** Continuous physiological and BIDS v1.11.1 eye-tracking streams are written as headerless deterministic `mtime=0` gzipped `*_physio.tsv.gz` files paired with `*_physio.json` sidecars inside `beh/` or `eeg/` (`run` preceding `recording`). Eye-tracking exports declare `PhysioType: "eyetrack"`, lowercase `RecordedEye` (`left`, `right`, or `cyclopean`), required initial columns `timestamp`, `x_coordinate`, and `y_coordinate` (plus optional `pupil_size`), and task-level `StimulusPresentation` in `*_events.json` whenever `SampleCoordinateSystem` is `gaze-on-screen`. Blink-occluded gaze or pupil cells use `"n/a"` and raw ocular video is never persisted.

**BrainVision details.** The marker file carries no acquisition date. The reader refuses a `DataFile` or `MarkerFile` that is not a file beside the header.

The writer checks sample values, the sampling interval and event positions
before writing any file. A nonzero value must remain finite and nonzero
when rounded to 32-bit floating point. Invalid numeric input raises
`ValueError` and leaves any existing recording unchanged. The reader
rejects an interval that would yield an infinite sampling rate.

The reader multiplies each sample by its channel resolution and keeps
the declared unit. An empty resolution field means 1. For example, a
stored value of 12 with resolution 0.5 gives 6 in that channel's unit.
The reader rejects missing fields, nonpositive or nonfinite resolutions,
overflow and nonzero samples that would become zero.

BrainVision channel numbers determine sample order even if the header
lists them out of order. Each number from 1 through the channel count
must appear once. The writer encodes commas in channel names and marker
descriptions as `\1`. The reader restores commas in channel names.
Use printable labels without a literal `\1` and keep commas out of units.
The file stem must be a printable name without directory components.
