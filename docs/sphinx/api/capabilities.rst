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

Consumer Output Adaptation
--------------------------

``fluctara.consumer-output-profile.v1`` specialises capability discovery for
browser and consumer audio routes. The client sends privacy-minimised runtime
facts: an opaque route fingerprint, permission/connection state, the actual
audio-engine sample rate, maximum channel count, latency when exposed, a broad
route class, platform/browser family, and exact application build. Device names
and model allowlists are neither required nor accepted.

The server returns a monotonic profile revision and one of three visible
states: ``adapted``, ``conservative``, or ``blocked``. Unknown, denied,
unsupported, stale, disconnected, or contradictory facts never become a claim
of compatibility. A conservative profile uses bounded render parameters and
disables binaural eligibility; a disconnected route blocks playback. Clients
must retest after the returned deadline and on route-change events.
The web client binds a current profile's sample rate and bit depth to both
independent and compiled local render requests. A blocked profile prevents
local playback; an absent or expired profile is a visible 44.1 kHz/16-bit
conservative fallback, not a compatibility claim.

Authenticated owner-scoped routes are:

* ``POST /api/v1/capabilities/consumer-output/profiles``
* ``GET /api/v1/capabilities/consumer-output/profiles``
* ``GET /api/v1/capabilities/consumer-output/profiles/{profile_id}``
* ``POST /api/v1/capabilities/consumer-output/feedback``
* ``GET /api/v1/capabilities/consumer-output/feedback``
* ``GET /api/v1/capabilities/consumer-output/feedback/{feedback_id}``
* ``POST /api/v1/capabilities/consumer-output/feedback/{feedback_id}/corrections``
* ``DELETE /api/v1/capabilities/consumer-output/feedback/{feedback_id}``

Feedback is explicitly voluntary, encrypted at rest in production, linked to
one exact build and profile revision, and retains negative/adverse reports.
Corrections append a revision; deletion erases report content and retains only
value-free idempotency/deletion evidence. Foreign-owner and missing records are
indistinguishable.

This layer validates software rendering compatibility only. It cannot identify
every physical transducer, verify an amplifier or acoustic level, control the
user's volume, establish EBU programme-loudness conformance by itself, or make
hearing-safety, efficacy, clinical, population, or universal-device claims.
Those physical/listening measurements remain owner-only engineering evidence.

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
