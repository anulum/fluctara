.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Accountable Claim Lifecycle

Accountable Claim Lifecycle
===========================

The claim lifecycle is an authenticated, append-only firewall between source
records, exact Evidence Graph revisions and product programme builds. It keeps
evidence maturity separate from administrative disposition and does not infer
clinical authority.

Origin and intended-use boundary
--------------------------------

An origin never changes:

* a ``cultural_record`` remains at ``cultural`` and is limited to
  ``cultural_context``;
* an ``experimental_lab`` record remains an ``exploratory_hypothesis`` and
  cannot enter a product build; and
* an ``evidence_review`` begins at ``speculative`` and may advance one stage at
  a time through ``exploratory``, ``measured``, ``analysed`` and ``replicated``
  to ``product_supported``.

``health_recommendation`` is unavailable under the current non-diagnostic
intended use. A product claim is build-eligible only while its current record is
active, unexpired and ``product_supported``.

Accountable review
------------------

Every promotion requires a fresh exact Evidence Graph revision, no missing or
withdrawn evidence object, no relation contradicting the claim, a reason and an
authenticated operator recorded as ``accountable_human``. Software, scores and
automated systems cannot approve a transition. Corrections append a replacement
version and conservatively reset evidence maturity. Revocations are terminal;
history is never deleted.

Owner routes require authentication. The review queue and promotion route also
require operator authority:

* ``POST /api/v1/claims`` submits or idempotently replays a claim;
* ``GET /api/v1/claims`` lists the caller's current claims;
* ``GET /api/v1/claims/disclosures`` projects the caller's current claims
  through ``evidence_class_for_claim()`` onto the shared seven-class epistemic
  union with revision, expiry, and evidence-graph links;
* ``GET /api/v1/claims/{claim_id}`` returns one current owner claim;
* ``GET /api/v1/claims/{claim_id}/history`` returns immutable history;
* ``POST /api/v1/claims/{claim_id}/corrections`` appends a correction;
* ``POST /api/v1/claims/{claim_id}/revocations`` appends a revocation;
* ``GET /api/v1/claims/review-queue`` lists claims for an operator; and
* ``POST /api/v1/claims/{claim_id}/promotions`` records one adjacent human
  promotion.

Foreign and absent owner claim IDs both return ``404``. Stale revisions and
idempotency conflicts return ``409``. Policy rejection returns ``422``.
Authenticated storage or Evidence Graph integrity failure returns ``503``.

Shared seven-class evidence contract
------------------------------------

Every backend claim lifecycle stage maps onto the single seven-class epistemic
union shared with the web application (``EvidenceClass`` in
``fluctara.claims.policy``): ``astronomy``, ``mathematics``,
``established_science``, ``history``, ``contested_research``,
``cultural_tradition``, and ``esoteric_tradition``. Cultural records resolve to
``cultural_tradition`` (or ``esoteric_tradition`` for esoteric traditions);
speculative, exploratory, measured, and analysed stages resolve to
``contested_research``; replicated and product-supported stages resolve to
``established_science``. No third vocabulary is permitted.

Build authority
---------------

A product programme passport carries the exact claim revision, lifecycle
digest and integrity receipt. Before writing a candidate, the programme builder
resolves that receipt against the current claim authority. A stale, fabricated,
corrected, expired or revoked receipt fails before a destination is assembled.
Embedded status text is never sufficient build authority.

Python contracts
----------------

.. automodule:: fluctara.claims.contracts
   :members:

.. automodule:: fluctara.claims.policy
   :members:

Persistence and build gate
--------------------------

.. automodule:: fluctara.claims.store
   :members:

.. automodule:: fluctara.claims.persistence
   :members:

.. automodule:: fluctara.claims.build
   :members:

HTTP router
-----------

.. automodule:: fluctara.api.v1.claims
   :members:
