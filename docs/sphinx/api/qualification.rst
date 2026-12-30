.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Qualification claim evidence

Qualification Registry
======================

The qualification registry records evidence-bounded claims for an exact
device, firmware, operating-system, application, site, protocol, measure, and
actuator tuple. A connected device and a discovered capability descriptor are
not qualification evidence and cannot create an active status.

Contracts
---------

Rust owns the wire model in ``fluctara-types::qualification``. Python mirrors
it in :mod:`fluctara.contracts.qualification`. The structural JSON Schema is
``schemas/fluctara.qualification.v1.schema.json``.

Every evidence item carries a SHA-256 artifact digest. Optional Ed25519
provenance is verified against that digest. Every claim version hashes all
immutable content and links to the preceding version. Negative, inconclusive,
and adverse evidence is retained rather than overwritten.

Lifecycle
---------

A claim starts as ``draft``. An operator moves it through ``under_review``
before assigning ``qualified`` or ``limited``. A limited claim must state its
limitations. A qualified claim cannot have any. Revocation is terminal.

At least one positive observation cited in the active decision must still be
current. The claim retains other observations for review. Appending another
positive observation does not change the citations of that decision. To
approve a different set after suspension, review the claim again and
explicitly cite the replacement evidence.

A positive observation stops counting at its exact expiry time. If it has no
deadline it continues to count. Negative results and adverse events still
block approval after their own deadlines. A corrective action can resolve the
results it names while that correction is current. If the last correction of
a result expires, the result blocks the claim again.

Effective status and history
----------------------------

Reading a claim or listing claims updates the effective status before
applying filters. Evidence appends and transitions also check it before
accepting a version number. When a claim reaches its own deadline, it becomes
``expired``. This takes precedence over a simultaneous loss of evidence.
Earlier loss of support changes an active claim to ``suspended``.

One immutable version and one linked audit event record each automatic
change. The event ``automatic_suspension`` names the expired citations or the
results whose corrections lapsed. Repeated reads at the same instant leave
the history unchanged. The versions and audit endpoints inspect existing
records without triggering a decision.

A write against an older version returns ``409``. Read the current claim and
review the change before retrying. If the registry cannot verify the approval
record needed to reassess evidence, it returns ``409`` without creating a new
version. Check the recorded decision and its audit history before proceeding.
The audit endpoint also returns ``409`` if it cannot decode a record.

HTTP API
--------

All routes authenticate the caller and scope both records and audit events to
that owner:

* ``POST /api/v1/qualification/claims``
* ``GET /api/v1/qualification/claims``
* ``GET /api/v1/qualification/claims/{qualification_id}``
* ``GET /api/v1/qualification/claims/{qualification_id}/versions``
* ``GET /api/v1/qualification/claims/{qualification_id}/audit``
* ``POST /api/v1/qualification/claims/{qualification_id}/evidence``
* ``POST /api/v1/qualification/claims/{qualification_id}/transitions``

Query filters cover effective status, device, protocol, measure, actuator, and
site identifiers. A foreign identifier is indistinguishable from a missing
identifier.

Persistence and Migration
-------------------------

``qualification_claims`` stores immutable versions.
``qualification_audit_events`` stores append-only operator actions with a
SHA-256 predecessor chain. Alembic revision ``b8c9d0e1f2a3`` creates and
reversibly removes only those tables.

Python API
----------

.. automodule:: fluctara.contracts.qualification
   :members:

.. automodule:: fluctara.qualification.registry
   :members:

.. automodule:: fluctara.api.v1.qualification
   :members:
