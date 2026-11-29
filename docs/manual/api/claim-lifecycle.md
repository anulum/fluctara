# Accountable Claim Lifecycle

The claim lifecycle is an authenticated, append-only firewall between source records, exact Evidence Graph revisions and product programme builds. It keeps evidence maturity separate from administrative disposition and does not infer clinical authority.

## Origin and intended-use boundary

An origin never changes:

- a `cultural_record` remains at `cultural` and is limited to `cultural_context`;
- an `experimental_lab` record remains an `exploratory_hypothesis` and cannot enter a product build; and
- an `evidence_review` begins at `speculative` and may advance one stage at a time through `exploratory`, `measured`, `analysed` and `replicated` to `product_supported`.

`health_recommendation` is unavailable under the current non-diagnostic intended use. A product claim is build-eligible only while its current record is active, unexpired and `product_supported`.

## Accountable review

Every promotion requires a fresh exact Evidence Graph revision, no missing or withdrawn evidence object, no relation contradicting the claim, a reason and an authenticated operator recorded as `accountable_human`. Software, scores and automated systems cannot approve a transition. Corrections append a replacement version and conservatively reset evidence maturity. Revocations are terminal; history is never deleted.

Owner routes require authentication. The review queue and promotion route also require operator authority:

- `POST /api/v1/claims` submits or idempotently replays a claim;
- `GET /api/v1/claims` lists the caller's current claims;
- `GET /api/v1/claims/disclosures` projects the caller's current claims through `evidence_class_for_claim()` onto the shared seven-class epistemic union with revision, expiry, and evidence-graph links;
- `GET /api/v1/claims/{claim_id}` returns one current owner claim;
- `GET /api/v1/claims/{claim_id}/history` returns immutable history;
- `POST /api/v1/claims/{claim_id}/corrections` appends a correction;
- `POST /api/v1/claims/{claim_id}/revocations` appends a revocation;
- `GET /api/v1/claims/review-queue` lists claims for an operator; and
- `POST /api/v1/claims/{claim_id}/promotions` records one adjacent human promotion.

Foreign and absent owner claim IDs both return `404`. Stale revisions and idempotency conflicts return `409`. Policy rejection returns `422`. Authenticated storage or Evidence Graph integrity failure returns `503`.

Conflict and policy refusals return the sentence written for that refusal; integrity failures return a fixed sentence without stored detail; any other server fault returns a plain `500` without exception text. A malformed body returns `422` and names the field in `detail`. This includes a timestamp without a UTC offset, a timestamp whose UTC instant lies outside the representable range (for example `9999-12-31T23:59:59-14:00` or `0001-01-01T00:00:00+01:00`), and text containing an unpaired UTF-16 surrogate escape, which the detail echoes as U+FFFD. Nothing is recorded for a refused write.

## Shared seven-class evidence contract

Every backend claim lifecycle stage maps onto the single seven-class epistemic union shared with the web application (`EvidenceClass` in `fluctara.claims.policy`): `astronomy`, `mathematics`, `established_science`, `history`, `contested_research`, `cultural_tradition`, and `esoteric_tradition`. Cultural records resolve to `cultural_tradition` (or `esoteric_tradition` for esoteric traditions); speculative, exploratory, measured, and analysed stages resolve to `contested_research`; replicated and product-supported stages resolve to `established_science`. No third vocabulary is permitted.

## Build authority

A product programme passport carries the exact claim revision, lifecycle digest and integrity receipt. Before writing a candidate, the programme builder resolves that receipt against the current claim authority. A stale, fabricated, corrected, expired or revoked receipt fails before a destination is assembled. Embedded status text is never sufficient build authority.

## Python contracts

::: fluctara.claims.contracts

::: fluctara.claims.policy

## Persistence and build gate

::: fluctara.claims.store

::: fluctara.claims.persistence

::: fluctara.claims.build

## HTTP router

::: fluctara.api.v1.claims
