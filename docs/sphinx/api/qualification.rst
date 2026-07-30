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

Claims start as ``draft``. An operator must move a claim through
``under_review`` before ``qualified`` or ``limited``. Active status requires
current positive evidence. ``limited`` also requires explicit limitations;
``qualified`` rejects them. Unresolved negative or adverse evidence blocks
active status and automatically suspends an active claim when appended.

Corrective evidence may name retained negative evidence that it resolves.
Revocation is terminal. Reached expiry is materialized as a new immutable
``expired`` version and a hash-chained operator event. No transition deletes a
prior result.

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
