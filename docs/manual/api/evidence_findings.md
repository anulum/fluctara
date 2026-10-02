# Evidence Findings

Evidence Findings preserve negative, null, adverse and contradictory evidence without turning a descriptive observation into a diagnosis or causal claim. Every finding binds an exact source object to an exact authenticated evidence-graph revision and retains its complete correction history.

Recorded findings include null results, worsening observations, intolerance, non-adherence, device artefacts, subgroup differences, protocol deviations, contradictory replications, withdrawals and safety signals. The service stores only structured pseudonymous content. Direct identifiers, contact information, credentials, device tokens, waveforms, raw samples and free-text clinical narratives are outside this contract.

## Authority Boundary

The service produces deterministic review proposals: promotion holds, safety-review proposals, analysis-qualification review, no-positive-evidence markers and interpretation limits. These values have `mutation_authority=none`. The service cannot diagnose, contact a participant, send an urgent message, change a claim, suppress a programme or mutate safety and notification state.

`urgent_review` is therefore a review priority, not an emergency adjudication. An authorised operator and the existing safety policy remain responsible for any action.

## Revision and Privacy Model

Creates are idempotent per owner. Corrections require the exact current revision and SHA-256 digest. Withdrawal and rights pseudonymisation append tombstone revisions; they never delete the original result. Every immutable revision carries its canonical digest and a domain-separated HMAC chain. The mutable head is authenticated independently, so mutation, insertion, reordering, deletion and truncation fail closed with `503`.

Raw records are visible only inside the authenticated owner boundary. Foreign and absent identifiers both return `404`. Aggregates require the configured minimum of 5–100 distinct pseudonymous subjects. Each cell and its complement must satisfy the same threshold; hidden cells omit counts, proportions, protocol versions and setup versions rather than returning a misleading zero.

## HTTP API

All routes require an authenticated owner:

- `POST /api/v1/evidence-findings` creates or exactly replays a finding.
- `GET /api/v1/evidence-findings` lists bounded latest findings.
- `GET /api/v1/evidence-findings/impact-summary` returns review proposals.
- `GET /api/v1/evidence-findings/aggregate` returns thresholded aggregates.
- `GET /api/v1/evidence-findings/{finding_id}` returns the latest revision.
- `GET /api/v1/evidence-findings/{finding_id}/history` returns all revisions.
- `POST /api/v1/evidence-findings/{finding_id}/revisions` appends a correction.
- `POST /api/v1/evidence-findings/{finding_id}/withdrawals` appends a withdrawal.
- `POST /api/v1/evidence-findings/{finding_id}/pseudonymisations` appends a rights tombstone.
- `GET /api/v1/evidence-findings/{finding_id}/integrity` authenticates history.
- `GET /api/v1/evidence-findings/{finding_id}/export` exports bounded history.

Idempotency and stale compare-and-set conflicts return `409`. Bounded query or export refusal returns `413`. The Draft 2020-12 machine contract is `schemas/fluctara.evidence-findings.v1.schema.json`.

## Application Workspace

The authenticated app exposes all eleven operations at `/evidence/findings`.
English and Slovak controls cover source selection, complete structured findings,
exact corrections, history, explicit terminal revisions, server integrity receipts,
read-only reports and full JSON download. Every operation verifies the actual
cookie-account identity. A new account lineage discards personal state; successful
same-lineage token rotation retains it. Reads have a 15-second operation deadline
and an 8 MiB streamed-body limit. A refusal is not converted into an empty result.

Creation selects a current owned graph and one exact non-missing object. The app
rechecks that source before submitting; subject and source digests are never
invented by the form. Categories and optional versioned links are caller declarations,
not independent record qualification. Corrections retain the original source and
require its exact current graph revision; advancing that graph can refuse a
correction. The read-only source inspector does not create source evidence.

The app refuses new custom IDs containing `/`, the URL dot segments `.` and `..`,
or the reserved paths `aggregate` and `impact-summary`. These IDs cannot be
addressed consistently by the existing single-segment API. Existing colliding
IDs remain a backend limitation and fail explicitly; the app does not substitute
a different record. Empty create IDs use the server-generated identity.

An explicit retry of unchanged create content retains its idempotency key while
that editor remains open. An interrupted write may already have been recorded;
reload before changing or abandoning it. Corrections and terminal actions use the
exact head revision and digest. Privacy pseudonymisation changes the current
subject, while earlier subject references remain in history and exports. The
browser displays a server verification receipt; it does not independently verify
server HMACs. Framework `422` validation output is deliberately preserved, and the
closed service refusal types originate from authored messages.

See [the finding workspace guide](../userguide/evidence_findings.md).

## Python Contracts

::: fluctara.contracts.evidence_findings

## Python Service

::: fluctara.evidence_findings.service

::: fluctara.evidence_findings.store

## HTTP Router

::: fluctara.api.v1.evidence_findings
