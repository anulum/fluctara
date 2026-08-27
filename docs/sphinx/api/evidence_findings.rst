.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Evidence Findings Documentation

Evidence Findings
=================

Evidence Findings preserve negative, null, adverse and contradictory evidence
without turning a descriptive observation into a diagnosis or causal claim.
Every finding binds an exact source object to an exact authenticated evidence-
graph revision and retains its complete correction history.

Recorded findings include null results, worsening observations, intolerance,
non-adherence, device artefacts, subgroup differences, protocol deviations,
contradictory replications, withdrawals and safety signals. The service stores
only structured pseudonymous content. Direct identifiers, contact information,
credentials, device tokens, waveforms, raw samples and free-text clinical
narratives are outside this contract.

Authority Boundary
------------------

The service produces deterministic review proposals: promotion holds, safety-
review proposals, analysis-qualification review, no-positive-evidence markers
and interpretation limits. These values have ``mutation_authority=none``. The
service cannot diagnose, contact a participant, send an urgent message, change
a claim, suppress a programme or mutate safety and notification state.

``urgent_review`` is therefore a review priority, not an emergency
adjudication. An authorised operator and the existing safety policy remain
responsible for any action.

Revision and Privacy Model
--------------------------

Creates are idempotent per owner. Corrections require the exact current
revision and SHA-256 digest. Withdrawal and rights pseudonymisation append
tombstone revisions; they never delete the original result. Every immutable
revision carries its canonical digest and a domain-separated HMAC chain. The
mutable head is authenticated independently, so mutation, insertion,
reordering, deletion and truncation fail closed with ``503``.

Raw records are visible only inside the authenticated owner boundary. Foreign
and absent identifiers both return ``404``. Aggregates require the configured
minimum of 5–100 distinct pseudonymous subjects. Each cell and its complement
must satisfy the same threshold; hidden cells omit counts, proportions,
protocol versions and setup versions rather than returning a misleading zero.

HTTP API
--------

All routes require an authenticated owner:

* ``POST /api/v1/evidence-findings`` creates or exactly replays a finding.
* ``GET /api/v1/evidence-findings`` lists bounded latest findings.
* ``GET /api/v1/evidence-findings/impact-summary`` returns review proposals.
* ``GET /api/v1/evidence-findings/aggregate`` returns thresholded aggregates.
* ``GET /api/v1/evidence-findings/{finding_id}`` returns the latest revision.
* ``GET /api/v1/evidence-findings/{finding_id}/history`` returns all revisions.
* ``POST /api/v1/evidence-findings/{finding_id}/revisions`` appends a correction.
* ``POST /api/v1/evidence-findings/{finding_id}/withdrawals`` appends a withdrawal.
* ``POST /api/v1/evidence-findings/{finding_id}/pseudonymisations`` appends a
  rights tombstone.
* ``GET /api/v1/evidence-findings/{finding_id}/integrity`` authenticates history.
* ``GET /api/v1/evidence-findings/{finding_id}/export`` exports bounded history.

Idempotency and stale compare-and-set conflicts return ``409``. Bounded query
or export refusal returns ``413``. The Draft 2020-12 machine contract is
``schemas/fluctara.evidence-findings.v1.schema.json``.

Python Contracts
----------------

.. automodule:: fluctara.contracts.evidence_findings
   :members:

Python Service
--------------

.. automodule:: fluctara.evidence_findings.service
   :members:

.. automodule:: fluctara.evidence_findings.store
   :members:

HTTP Router
-----------

.. automodule:: fluctara.api.v1.evidence_findings
   :members:
