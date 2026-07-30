Capability Discovery
====================

The capability API records what a runtime adapter observed. Manufacturer and
model strings are optional metadata and never substitute for measured channel,
rate, format, clock, permission, calibration, transport, telemetry, site, or
limit evidence.

Contracts
---------

``fluctara.capability-descriptor.v1``
   A complete revisioned snapshot for one runtime device identifier.

``fluctara.capability-event.v1``
   A monotonic hot-plug, permission-loss, firmware-drift, disconnect, or
   reconnect transition.

``fluctara.capability-negotiation-request.v1``
   Consumer requirements bound to one exact descriptor revision.

``fluctara.capability-negotiation-result.v1``
   Deterministic mutually supported selections and explicit rejections.

The JSON Schema is ``schemas/fluctara.capability.v1.schema.json``. Rust owns
the shared wire model in ``fluctara-types::capability``; Python mirrors that
model for API validation and persistence.

HTTP API
--------

All routes are authenticated and owner-scoped:

* ``POST /api/v1/capabilities/devices``
* ``GET /api/v1/capabilities/devices``
* ``GET /api/v1/capabilities/devices/{device_id}``
* ``POST /api/v1/capabilities/devices/{device_id}/events``
* ``GET /api/v1/capabilities/events``
* ``POST /api/v1/capabilities/negotiate``
* ``GET /api/v1/capabilities/negotiations/{negotiation_id}``

Unknown Devices
---------------

Unknown devices may be represented only with explicit observed or
adapter-reported bounds. Their actuator channels must remain
``unqualified_output``. Negotiation and physical connection reject them unless
the caller explicitly opts into unqualified use. This opt-in does not qualify
the device or imply human-effect evidence.

Lifecycle
---------

Descriptor revisions are monotonic. Permission loss marks the affected
permission denied; firmware drift blocks negotiation until a fresh reconnect
descriptor is supplied; disconnect and reconnect preserve an auditable event
history. Replaying the same event identifier with identical content is
idempotent, while conflicting reuse fails closed.

The :doc:`device_conformance` reference suite replays permission loss,
disconnect and reconnect through this same service. Its descriptor authority
remains ``replay``; passing those transitions does not create a qualification
claim.
