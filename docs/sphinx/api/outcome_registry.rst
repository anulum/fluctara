.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Outcome and Endpoint Registry Documentation

Outcome and Endpoint Registry
=============================

The registry records what a FLUCTARA study intends to observe, when it is
observed, how values are reduced, and what interpretation the resulting data
may support. It prevents a convenient signal from silently becoming a claim
about benefit. Registry revisions are complete immutable snapshots with a
canonical SHA-256 digest and predecessor link.

Scientific Boundary
-------------------

The vocabulary follows the FDA-NIH BEST distinction between biomarkers,
clinical outcomes, and surrogate endpoints. A signal may be marked only as
``candidate_not_validated`` when used as a possible surrogate, and the registry
then caps the associated analysis at an association hypothesis. It cannot
represent a validated surrogate or a clinical-benefit claim.

The registry supports these explicit roles:

* ``subjective_goal`` — a user's stated non-clinical goal, never a primary
  endpoint;
* ``proximal_signal`` — an observed signal near the session or exposure;
* ``digital_measure`` — a sensor-derived or computed measurement;
* ``validated_outcome`` — a measurement with cited validation and
  responsiveness evidence for its declared context;
* ``harm`` — an unfavourable or safety-relevant observation;
* ``adherence`` — exposure or protocol-completion information;
* ``context`` — conditions that may affect observation or interpretation; and
* ``operational`` — delivery and system-performance facts.

No role authorises diagnosis, treatment, prevention, efficacy, or therapeutic
benefit. ``validated_outcome`` describes the measurement instrument and its
context-bound evidence; it does not validate FLUCTARA or a programme.

Prespecified Analysis
---------------------

Each outcome declares its concept, method, source, unit, direction,
observation windows, aggregation, missingness rule, evidence provenance, and
claim ceiling. Each analysis then binds exact outcome identifiers to primary,
secondary, exploratory, safety, adherence, context, or operational purposes.
It also records:

* the population, condition, variable, summary measure, and intercurrent-event
  strategy forming the estimand;
* missing-data assumptions and sensitivity analyses for inferential handling;
* descriptive or familywise multiplicity handling; and
* candidate-surrogate evidence without promoting it to validation.

This structure reflects ICH E9(R1) estimand and sensitivity-analysis principles,
FDA guidance on digital measurement and multiple endpoints, and the COSMIN
distinction between responsiveness and interpretation of meaningful change.
A meaningful-change threshold therefore requires its own population context,
unit, and evidence; responsiveness evidence cannot substitute for it.

Primary references:

* `FDA-NIH BEST taxonomy <https://www.ncbi.nlm.nih.gov/books/NBK338448/>`_
* `ICH E9(R1) estimands and sensitivity analysis <https://database.ich.org/sites/default/files/E9-R1_Step4_Guideline_2019_1203.pdf>`_
* `FDA digital health technologies guidance <https://www.fda.gov/regulatory-information/search-fda-guidance-documents/digital-health-technologies-remote-data-acquisition-clinical-investigations>`_
* `FDA multiple endpoints guidance <https://www.fda.gov/media/162416/download>`_
* `COSMIN responsiveness clarification <https://pmc.ncbi.nlm.nih.gov/articles/PMC2848183/>`_

Revision and Integrity Model
----------------------------

Creates start at revision one. Revisions require the exact current revision and
must change canonical content. Every read verifies the stored JSON digest,
contiguous revision numbers, and predecessor digests. Missing owner scope and
foreign owner scope both return ``404``. Conflicts return ``409``; corrupted
history fails closed with ``503``.

The machine-readable Draft 2020-12 contract is
``schemas/fluctara.outcome-registry.v1.schema.json``. Pydantic validation adds
cross-record scientific constraints beyond the structural JSON Schema.

HTTP API
--------

All routes require authentication and derive owner identity from the verified
request token:

* ``POST /api/v1/outcome-registries``
* ``GET /api/v1/outcome-registries``
* ``GET /api/v1/outcome-registries/{registry_id}``
* ``GET /api/v1/outcome-registries/{registry_id}/history``
* ``POST /api/v1/outcome-registries/{registry_id}/revisions``
* ``GET /api/v1/outcome-registries/{registry_id}/integrity``

Python API
----------

.. automodule:: fluctara.contracts.outcome_registry
   :members:

.. automodule:: fluctara.outcomes.registry
   :members:

.. automodule:: fluctara.api.v1.outcome_registry
   :members:
