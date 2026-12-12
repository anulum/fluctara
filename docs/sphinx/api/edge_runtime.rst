.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — edge runtime documentation

Privacy-Sovereign Edge Runtime
==============================

The edge runtime is an embeddable reference implementation for approved
Fluctara clients that must keep signal processing and protocol compilation on
the user's device. It installs authenticated protocol packages, compiles them
through the same constraint engine as the server, derives local regulation
decisions, and synchronises only fields covered by one explicit purpose.

This is infrastructure for the main Fluctara application and its approved
clients. It is not a second product, a provider integration, or a physical
device qualification.

Authority Boundary
------------------

The runtime fails closed at every authority transition:

* protocol packages require a valid detached Ed25519 signature whose key ID
  and public key are pinned by the host application;
* updates are expiring and monotonic, and successors name the exact current
  package digest;
* host or platform attestation, when required, must match the exact device and
  application compatibility tuple;
* compilation calls ``compile_protocol_package`` and therefore retains the
  server's capability, qualification, safety-limit and resource checks;
* a restart clears compiled state, so output cannot resume until a fresh
  compilation succeeds;
* entering offline state stops runnable output rather than assuming that an
  absent authority remains valid.

Platform attestation must be verified by the approved native host before it is
passed to this library. The Python reference validates the attestation tuple,
level and lifetime; it does not manufacture or independently certify platform
evidence.

Local Custody
-------------

``EdgeRuntimeStore`` uses a dedicated SQLite database with AES-256-GCM values.
The 32-byte key is supplied by the host and is never stored in the database or
accepted as a command-line argument. Runtime ownership and the key are checked
on every open. Package values and event payloads are encrypted; event headers
form a SHA-256 chain and bind the ciphertext as authenticated data.

Source EEG or biometric samples are transient. The queue stores only derived
decisions and value-free digests. It is bounded to 4,096 pending events by
default, each canonical payload is bounded to 65,536 bytes, and transient
signal input is bounded to 32 equal-length channels with 262,144 samples per
channel.

Selective Disclosure
--------------------

An ``EdgeDisclosurePolicy`` names one current ``purpose_id``, permitted event
kinds, permitted fields, expiry and item limit. The closed field vocabulary is:

* event kind;
* package digest;
* derived-result digest;
* stop reason;
* deletion receipt.

There is no raw-signal, coherence, profile, subject or free-form projection.
A server acknowledgement must bind the exact batch digest and the complete set
of event IDs before local events can be marked acknowledged. Ciphertext may be
redacted only after acknowledgement; value-free chain headers remain so that
recovery can still detect history tampering.

Wire Contracts
--------------

Rust owns the shared records in ``fluctara-types::edge_runtime``. Python mirrors
them in ``fluctara.edge_runtime.contracts`` and
``fluctara.edge_runtime.sync_contracts``. The Draft 2020-12 discovery schema is
``schemas/fluctara.edge-runtime.v1.schema.json``. A single fixture is validated
and hash-checked by Rust, Python and JSON Schema.

``fluctara.edge-package-update.v1``
   Signed, expiring, monotonic package custody with optional required
   attestation level.

``fluctara.edge-runtime-sync-batch.v1``
   Ordered, hash-bound owner-purpose projection of encrypted local events.

``fluctara.edge-runtime-sync-ack.v1``
   Exact acknowledgement receipt for all events in one batch.

Python API
----------

Keep one runtime instance alive inside the approved client process:

.. code-block:: python

   from fluctara.edge_runtime import EdgeRuntime, EdgeRuntimeStore

   store = EdgeRuntimeStore("edge.db", key_from_secure_storage, "client-runtime-1")
   runtime = EdgeRuntime(store, trusted_package_keys)
   runtime.install_update(update, attestation=verified_attestation)
   compiled = runtime.compile(compilation_request)
   decision = runtime.observe_stream(channels, sample_rate=256.0)

Pass one sample sequence or NumPy array per channel.

The return values are decisions and receipts, not authorisation to bypass an
approved host's output, stop, permission or lifecycle controls.

Recovery and Deletion
---------------------

Opening the store authenticates the key, newest package, complete event chain
and every non-deleted ciphertext. A wrong key, modified header, modified
ciphertext or inconsistent deletion tombstone aborts recovery. Call
``restart_safe()`` after host recovery; it verifies custody and returns to
``idle`` with no compiled output.

The local CLI is documented in :doc:`../userguide/cli`. Smartwatch provider
feasibility and deterministic relay replay remain a separate evidence boundary
in :doc:`edge_sync`.
