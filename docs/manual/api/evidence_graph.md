<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — evidence graph documentation
-->

# Intervention Evidence Graph API

`fluctara.evidence-graph.v1` records immutable pseudonymous whole-graph revisions. It links exact versions of profiles, contexts, programmes, protocol packages, compiler runs, setup qualifications, delivery receipts, measures, outcomes, adverse events, consent and claim state.

## Evidence semantics

Object state is one of `present`, `missing` or `withdrawn`. Missing objects omit their digest; present and withdrawn objects require it. Withdrawal remains part of history. Claim support and contradiction can coexist and are reported together rather than resolved.

Relations express provenance, authorisation, observation, delivery, support and contradiction. No causal relation exists. Every graph, summary, query and export declares `causal_conclusion=not_inferred`. Traversal is not scientific or causal inference.

## Privacy and integrity

Create requests accept a private `subject_id` only at the authenticated storage boundary. The graph stores a random `subject:` pseudonym. The pseudonymisation route deletes the raw-subject mapping while retaining immutable evidence history. Reusing the same raw subject later creates a new pseudonym.

Each correction is a complete replacement revision with an exact expected revision, previous digest and reason. An HMAC-authenticated revision chain and head detect mutation, insertion, reordering, deletion and truncation.

## Routes

All routes require an authenticated owner:

- `POST /api/v1/evidence-graphs` creates or idempotently replays revision 1.
- `POST /api/v1/evidence-graphs/{graph_id}/revisions` appends an exact correction.
- `GET /api/v1/evidence-graphs` queries latest graphs by object kind, object ID, object state or relation type.
- `GET /api/v1/evidence-graphs/{graph_id}` returns the latest revision.
- `GET /api/v1/evidence-graphs/{graph_id}/inspection?expected_revision=N` returns a redacted, read-only projection of exactly the current owned revision. `N` is required; a correction since the caller read the head answers `409` and must be reloaded. It never returns the raw subject mapping, `subject_ref`, metadata values, chain MAC, or a write capability.
- `GET /api/v1/evidence-graphs/{graph_id}/comparison?base_revision=A&target_revision=B&expected_current_revision=N` compares two ascending immutable revisions after verifying the owner-scoped chain and exact current head. `A < B ≤ N`; a stale head returns `409` and malformed selection returns `422`.
- `GET /api/v1/evidence-graphs/{graph_id}/comparison/export` accepts the same query and returns a redacted machine-readable diff: digest-bound revision IDs, anonymous object handles, changed field names and evidence-state counts, but no graph-local IDs, raw versions, route names, parameter values, intervals, subject references or chain MACs.
- `GET /api/v1/evidence-graphs/{graph_id}/history` returns every revision.
- `GET /api/v1/evidence-graphs/{graph_id}/export` returns pseudonymous portable history.
- `GET /api/v1/evidence-graphs/{graph_id}/integrity` replays the chain.
- `POST /api/v1/evidence-graphs/subjects/pseudonymise` removes a private subject mapping without placing that identifier in a URL.

Foreign and absent graph IDs both return `404`. Idempotency or stale revision conflicts return `409`. Stored integrity failure returns `503` and no graph payload.

## Read-only inspector

The `fluctara.evidence-inspection.v1` projection validates the store's latest integrity-checked graph and its exact revision digest before copying a small allowlist of fields. Nodes retain graph-local stable object ID, kind, version, `present`/`missing`/`withdrawn` status, optional UCUM unit from the graph metadata, canonical `EvidenceObject` schema reference, constructed source reference, and at most a SHA-256 evidence digest. Relations retain their stable relation ID, typed endpoints and endpoint states. The graph contract rejects unresolved endpoint IDs, so a genuinely dangling reference fails closed rather than becoming an invented node; an explicitly missing object remains visible. Cycles are represented as direct edges, never traversed recursively. Sorting by recorded IDs preserves identity across layouts. One projection is bounded by the existing 256-object/512-relation contract; the browser displays relation pages of 25 rows in stable order.

The authenticated `/maps` workspace (app repository) lists up to 100 recent owned IDs and accepts an exact ID for older graphs. It reads the head, then requests inspection for that revision and refuses a changed digest. Search, status filters, native expand/collapse, two accessible tables and a details panel provide keyboard-reachable alternatives to a canvas. It offers no graph write, claim promotion, export or actuation controls. Neither endpoint nor UI verifies the *current external record* represented by a graph object; `status` is the latest evidence-graph revision's recorded state, not a live cross-store lookup. The schema link points to the backend API contract, while evidence detail is digest-only. Relationship adjacency or temporal proximity never implies causality or clinical effect. Rollback can remove the inspector route/UI while retaining the immutable graph authority.

## Revision comparison and export

The comparison does not alter history. The store verifies the complete HMAC chain, then reads the base, target and current revisions in one owner-scoped SQLite snapshot. Changed objects receive a before/after comparison for kind, version, state, SHA-256 digest, recorded timestamp, bounded UCUM unit, source-declared route and interval; unchanged objects are omitted. If `parameter_value` metadata changes, the response reports that *field* changed but withholds both values. An exact interval is displayed only when both stored source-declared endpoints are aware ISO timestamps with the end after the start; otherwise the interval is **unavailable**. This is not a separate verification of physical delivery or source custody. A version, digest, state, unit, route, interval or parameter change means old evidence cannot simply be transferred to the changed source; it does not erase the older evidence.

The delivery sequence groups recorded programme, compiler, setup qualification, receipt and measure references. Its `present`, `missing`, `withdrawn` and `unavailable` states are graph-recorded, not live qualifications. When a programme, package, compiler, setup-qualification or receipt reference changes in version, digest, state, unit, route, interval or parameter, `qualification_implication=recheck_required` means the existing qualification authority must be consulted again. It does **not** revoke or issue qualification. The evidence lens retains support, contradiction, adverse-event and outcome references. Claim support and contradiction may coexist; a missing or withdrawn endpoint appears as unavailable. The graph does not contain the study analysis or causal inference authority, so `inference_status=unavailable` and `causal_conclusion=not_inferred` are explicit. `/maps` links to the existing study and accountable claim-review workspaces but grants neither review nor promotion authority.

The share export copies only an allowlist and substitutes local `object-001` handles for graph IDs. It omits even source-declared interval values and route names. Both owner comparison and export bind the exact current head; after a correction the caller must reload and repeat. Rollback removes the two read-only routes and app controls; immutable revisions, claims, studies and consent records remain intact.

## Python contract

::: fluctara.contracts.evidence_graph

## Python authority

::: fluctara.evidence.graph

## Inspector projection

::: fluctara.inspection.evidence

## Comparison projection

::: fluctara.inspection.comparison

## HTTP router

::: fluctara.api.v1.evidence_graph
