Delivery Receipts
=================

The delivery API records owner-scoped control-plane and execution evidence for
an exact InterventionIR. It does not establish physical effect, efficacy,
device qualification, human safety or release status.

Contract
--------

``fluctara.delivery-receipt.v1`` records requested, compiled, scheduled,
acknowledged, delivered, measured, dropped, clipped, delayed and stopped
checkpoints per expected channel. Each event carries a scientific
``TimePoint``, clock-alignment state, uncertainty, evidence availability and
observation layer.

Only requested, compiled and scheduled checkpoints may be declared. Executor
or device observations are required for delivered evidence, and measured
evidence requires device telemetry. Explicitly unavailable telemetry remains in
the receipt but never advances observed state.

Routes
------

All routes require authentication and derive ownership from the verified token:

- ``POST /api/v1/delivery/receipts``
- ``POST /api/v1/delivery/receipts/{receipt_id}/events``
- ``GET /api/v1/delivery/receipts``
- ``GET /api/v1/delivery/receipts/{receipt_id}``
- ``GET /api/v1/delivery/receipts/{receipt_id}/integrity``

Create and append operations are idempotent. Reusing a key with different
canonical content returns a conflict. Foreign and absent receipt IDs both
return not found.

Integrity and privacy
---------------------

The isolated SQLite authority authenticates immutable receipt headers, every
append-only event link, and the current event-count/head checkpoint. Raw
waveforms, sample arrays, signal payloads, credentials, tokens and secrets are
not accepted by the contract.
