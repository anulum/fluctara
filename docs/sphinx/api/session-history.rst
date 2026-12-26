.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Session history and recovery API

Session History and Recovery
============================

The session-history API retains an encrypted, owner-scoped original of an exact
registered constraint compilation after its compiler checkpoints have entered
delivery-receipt custody. It supports retrospective review, explicit user
observations, comparison and conservative reconstruction. History is not proof
of benefit, efficacy or causation.

Custody and reconstruction
--------------------------

Creation sends programme, profile, context, capability and qualification
identities to the server. The server reruns the registered compiler, verifies
the constraint and IR digests against the receipt, and encrypts the resulting
snapshot. It rejects incomplete or integrity-invalid compiler receipts.

Reconstruction reruns the current programme/profile/context, capability,
qualification, privacy and receipt authorities. It refuses withdrawn,
unavailable, unsafe or changed inputs. A successful response is labelled
``reconstructed`` and never starts playback or physical device output.

Annotations and offline recovery
--------------------------------

Outcome, adverse-response and note annotations are append-only. A correction
references its prior annotation; exports retain the full revision chain.
Mutations use expected revisions and idempotency keys. Offline sync returns a
durable acknowledgement for every ordered operation so clients can distinguish
applied, replayed, conflicting and absent records without guessing.

Shown history
-------------

The list and the page that a sync returns show the window of the plan: seven
days on Free, ninety on Premium, everything above. ``shown_since`` names its
start and ``older_entries`` counts what lies before it. The window hides, it
never deletes: the export, a single entry, comparison and deletion cover the
complete history. When the plan cannot be confirmed, the list is complete.

Privacy and deletion
--------------------

All lookups and opaque cursors are bound to the authenticated owner. Foreign
identifiers are indistinguishable from absent ones. Deletion redacts the
encrypted snapshot and annotation ciphertext while retaining a value-free
tombstone. Delivery receipts and source programme/profile/context authorities
remain subject to their separate retention controls.

Routes
------

- ``POST /api/v1/session-history``
- ``GET /api/v1/session-history``
- ``GET /api/v1/session-history/compare``
- ``POST /api/v1/session-history/{history_id}/replay``
- ``POST /api/v1/session-history/{history_id}/annotations``
- ``DELETE /api/v1/session-history/{history_id}``
- ``POST /api/v1/session-history/sync``
- ``GET /api/v1/session-history/export``

Python reference
----------------

.. automodule:: fluctara.history.contracts
   :members:

.. automodule:: fluctara.history.store
   :members:

.. automodule:: fluctara.api.v1.session_history
   :members:
