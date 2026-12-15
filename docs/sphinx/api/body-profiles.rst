.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Body and sensory profile API

Body and Sensory Profiles
=========================

The Body and Sensory Profile service stores optional, owner-scoped presentation
preferences as immutable encrypted snapshots. It is non-diagnostic: fields
describe requested presentation constraints or comfort bands and never establish
a medical condition. Exact birth data, diagnosis narratives, raw longitudinal
signals, biometric identifiers, free-form body imagery, and unregistered fields
are rejected rather than stored.

Authority and encryption
------------------------

Every write requires an authenticated owner, the current profile schema
version, the current notice version of the revision's purpose, and an active
``PUR-PERSONALISE`` decision from the
cross-store privacy authority. The service requires
``FLUCTARA_PHI_ENCRYPTION_KEY`` even outside production. Field payloads are
AES-GCM sealed before the database transaction commits; the database retains
only ciphertext plus value-free field identifiers and integrity metadata.

The schema endpoint lists reviewed fields whose ``available`` flag states
whether their implementation gates are currently satisfied. Biometric,
session-context, calibration, and provider-import fields remain unavailable
until their separate DPIA, retention, security, device, or provider gates pass.

Revision contract
-----------------

``POST /api/v1/body-profile/revisions`` appends one complete snapshot. Requests
carry an idempotency key and ``expected_revision``. Exact retries return the
original object; changed reuse of a key or a stale revision returns ``409``.
Concurrent writers cannot create two successors from the same revision.

Each field supplies:

* a registered ``field_id``;
* exactly one state: ``value``, ``unknown``, ``prefer_not_to_say``, or
  ``cleared``;
* allowlisted provenance and taxonomy-matched confidence;
* an offset-aware effective time and bounded expiry;
* a measurement method for calibrated provenance;
* an optional earlier revision containing the corrected field.

No value is inferred from identity, demographics, absence, or another profile
field. When expiry is omitted, the service applies the field's reviewed maximum
freshness. An expiry beyond that ceiling is rejected.

Disclosure and audit
--------------------

``GET /api/v1/body-profile/disclosure?purpose_id=PUR-PERSONALISE`` requires an
active use decision and returns only live fields belonging to that exact
purpose. Expired identifiers are reported separately; cleared values are not
disclosed. ``GET /api/v1/body-profile/audit`` returns revision, purpose,
field identifiers, timestamp, and chained digest without decrypting or exposing
stored values. Both routes derive owner scope exclusively from the verified
authentication token, preventing caller-selected subject access.

``GET /api/v1/body-profile/schema`` is authenticated but value-free, so signed-in
clients can discover the current schema before collecting anything. Schema
discovery is not collection authority and does not grant consent.

Migration and compatibility
---------------------------

Alembic revision ``c4d5e6f7a8b9`` creates the stable owner identity and encrypted
append-only history tables and is reversible. It deliberately does not copy the
legacy ``profiles`` table: that table contains exact birth data, diagnosis-shaped
flags, free-form preferences, and other values prohibited by the reviewed
taxonomy. Existing users must explicitly choose new minimised fields; silent
conversion or demographic inference is forbidden.

Python API
----------

.. automodule:: fluctara.profiles.contracts
   :members:

.. automodule:: fluctara.profiles.policy
   :members:

.. automodule:: fluctara.profiles.store
   :members:
