.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — evidence graph documentation

Intervention Evidence Graph API
===============================

``fluctara.evidence-graph.v1`` records immutable pseudonymous whole-graph
revisions. It links exact versions of profiles, contexts, programmes, protocol
packages, compiler runs, setup qualifications, delivery receipts, measures,
outcomes, adverse events, consent and claim state.

Evidence semantics
------------------

Object state is one of ``present``, ``missing`` or ``withdrawn``. Missing
objects omit their digest; present and withdrawn objects require it. Withdrawal
remains part of history. Claim support and contradiction can coexist and are
reported together rather than resolved.

Relations express provenance, authorisation, observation, delivery, support
and contradiction. No causal relation exists. Every graph, summary, query and
export declares ``causal_conclusion=not_inferred``. Traversal is not scientific
or causal inference.

Privacy and integrity
---------------------

Create requests accept a private ``subject_id`` only at the authenticated
storage boundary. The graph stores a random ``subject:`` pseudonym. The
pseudonymisation route deletes the raw-subject mapping while retaining
immutable evidence history. Reusing the same raw subject later creates a new
pseudonym.

Each correction is a complete replacement revision with an exact expected
revision, previous digest and reason. An HMAC-authenticated revision chain and
head detect mutation, insertion, reordering, deletion and truncation.

Routes
------

All routes require an authenticated owner:

- ``POST /api/v1/evidence-graphs`` creates or idempotently replays revision 1.
- ``POST /api/v1/evidence-graphs/{graph_id}/revisions`` appends an exact
  correction.
- ``GET /api/v1/evidence-graphs`` queries latest graphs by object kind, object
  ID, object state or relation type.
- ``GET /api/v1/evidence-graphs/{graph_id}`` returns the latest revision.
- ``GET /api/v1/evidence-graphs/{graph_id}/inspection?expected_revision=N``
  returns a read-only, redacted projection of the exact current owned revision;
  a changed revision returns ``409``.
- ``GET /api/v1/evidence-graphs/{graph_id}/history`` returns every revision.
- ``GET /api/v1/evidence-graphs/{graph_id}/export`` returns pseudonymous
  portable history.
- ``GET /api/v1/evidence-graphs/{graph_id}/integrity`` replays the chain.
- ``POST /api/v1/evidence-graphs/subjects/pseudonymise`` removes a private
  subject mapping without placing that identifier in a URL.

Foreign and absent graph IDs both return ``404``. Idempotency or stale revision
conflicts return ``409``. Stored integrity failure returns ``503`` and no graph
payload.

Read-only inspector
-------------------

The ``fluctara.evidence-inspection.v1`` projection sorts stable graph-local
IDs and returns at most 256 nodes and 512 direct relations. It copies no
subject reference, raw metadata, chain MAC or private values. Explicit
``missing`` and ``withdrawn`` states remain visible; the canonical graph
contract refuses genuinely unresolved relation endpoints. Cycles require no
traversal. The app's ``/maps`` table view paginates 25 relations, supports
keyboard focus and never writes or promotes claims. Graph status is the latest
recorded revision state, not a live validation of every external source.
Relationships remain non-causal.

Python contract
---------------

.. automodule:: fluctara.contracts.evidence_graph
   :members:

Python authority
----------------

.. automodule:: fluctara.evidence.graph
   :members:

Inspector projection
--------------------

.. automodule:: fluctara.inspection.evidence
   :members:

HTTP router
-----------

.. automodule:: fluctara.api.v1.evidence_graph
   :members:
