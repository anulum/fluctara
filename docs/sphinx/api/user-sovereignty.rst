.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — User sovereignty API

User Sovereignty
================

The user-sovereignty surface lets an authenticated owner inspect, correct,
export, selectively delete, or request account-wide erasure of personal data.
It extends the existing restart-safe privacy-rights coordinator; it does not
create a second rights engine.

Owner inspection
----------------

``GET /api/v1/privacy/sovereignty`` returns only the authenticated owner's data:

* every retained body/sensory profile revision and the current short-lived
  context projection;
* each value's field identifier, source or provenance, confidence or quality,
  human explanation, and minimisation rule;
* value-free field-deletion tombstones;
* current consent decisions, known compiler lineage, and deletion boundaries.

A different authenticated owner receives an empty personal projection, not the
target owner's existence or values. Anonymous requests are rejected.

Calibration-first onboarding composition
----------------------------------------

The current frontend onboarding is a progressive, optional client of these
existing authorities; it does not create another profile store. An interrupted
draft remains in first-party browser storage and is not sent to the service.
Saving requires an explicit ``PUR-PERSONALISE`` grant, then appends only
allowlisted self-reported comfort and accessibility fields through
``POST /api/v1/body-profile/revisions``. The returned revision digest is shown
as the calibration receipt and the before/after values are shown as a profile
diff.

``prefer_not_to_say`` and ``unknown`` are explicit value-free field states. A
no-device answer is used only to shape the browser journey; unsupported tactile
output and the current device answer are not persisted. Goal selection uses the
existing value-free goal catalogue for the immediate recommendation but is not
persisted because no reviewed, selectively revocable goal field exists. The UI
always retains a skip path and states that comfort setup is not hearing, vision,
neurological, or medical testing.

The completion view links to the same inspection and portable export surface
described below. Its revoke action first withdraws ``PUR-PERSONALISE`` and then
submits the exact receipt field identifiers and revision to the selective
deletion route. A concurrent revision fails closed instead of deleting against
stale state.

Correction and selective deletion
----------------------------------

Body/sensory corrections use ``POST /api/v1/body-profile/revisions``. A
correction supplies the exact current revision and ``correction_of_revision``;
the server validates the field taxonomy, allowlist, provenance, freshness, and
privacy-notice version before appending the new encrypted snapshot.

``POST /api/v1/privacy/sovereignty/field-deletions`` accepts one domain,
``body_profile`` or ``context_profile``, an idempotency key, the exact expected
revision, and one or more reviewed field identifiers. In one database
transaction the service:

#. removes each selected value from every retained encrypted revision or event;
#. recomputes the digest chain;
#. advances the source revision with a reset record; and
#. writes a value-free tombstone binding the previous and resulting digests.

An exact replay returns the original result. Reusing an idempotency key with
different input, submitting a stale revision, or naming an unknown field fails
closed. Tombstones keep field identifiers and integrity metadata, never the
deleted values.

Compiler reset and derived data
-------------------------------

The personal-constraint compiler binds its input to exact profile and context
revisions. Correction or deletion advances a source revision, so a request that
names an earlier revision is stale and must be compiled again. Compiler results
are not persisted by this service. A package already downloaded or delivered
cannot be remotely retracted and must follow its own deletion or expiry path.

Portable exports
----------------

``GET /api/v1/privacy/sovereignty/export`` creates and runs a durable
``portability`` rights job. ``format=machine`` returns receipt-bound JSON;
``format=human`` returns a stable plain-text rendering. Both formats cover the
same current cross-store adapter set. A supplied idempotency key makes retry and
process restart exact; the rights coordinator rejects rehydrated artifacts that
no longer match their original digest.

Consent withdrawal and account erasure
---------------------------------------

**Typed reports.** The signed-in account's ``PUR-BIOMETRIC`` choice covers
reported state in protocol generation, personal input for exercise recommendations
and nonempty AI content completion feedback. These operations use the input only
for the current request. A later request needs a current grant. A different
account's choice or a personalisation grant cannot authorise it.

Symbolic chakra scores refer to seven domains such as stability and connection.
The calculator does not store them or interpret them as health measurements.
Challenge progress uses session counts. Achievement rules use session counts,
streak days and the number of distinct families. These counters and symbolic
scores remain available after withdrawal. Keep health reports out of these fields.

Optional consent is withdrawn through
``POST /api/v1/privacy/consent/withdraw/{purpose}``. The processing gate blocks
later collection or use; connected-device withdrawal also disconnects active
devices. Withdrawal does not silently substitute for deleting already retained
data; the deletions it performs are that withdrawing ``PUR-BIOMETRIC``
removes the calibration passport's measured anchors and a breath-pacer
resonance frequency derived from heart beats (a frequency the user set stays;
rows stored before their source was recorded count as derived), fNIRS
recording sessions and neurofeedback trainings, the intelligence optimiser's
Q-table learned from reported states and its monitoring sessions, the
continuous monitor's sessions with their readings and the resting baseline,
the wearable bridge's pushed HealthKit samples, watch sessions and retained
Terra webhook events, ANS sessions with their autonomic metrics, and the
closed loop's baseline and signature history together with the bridge's
adaptation results, the account's readings in every multi-person room and
its EVS score in every group room, and protocol-tuning sessions, achievement scores and scripts labelled from
biometrics, XR fixation counts and total durations, adaptive entrainment sessions, effectiveness
baselines and scores, the VIBRANA bridge's HRV-scaled visual parameters, the
biofeedback readings of a multi-protocol entrainment session
(``/api/v2/phase14``) with the scores derived from them, the
``biometric_baseline`` section of the stored portable profile
(``/api/v1/profile``), and readings recorded with advanced AI session outcomes, readings recorded with
analytics sessions, readings recorded with data-collection outcomes, session
recording samples and session EVS scores with their linked
ARSIS observations and optimiser rewards, the HRV
coherence logs of assessment sessions, and the
beat windows and coherence of breath-pacer sessions and tests, the heart rate,
HRV, coherence and biofeedback sent to the legacy compatibility sockets
(``/ws/biometrics``, ``/ws/adaptation``, ``/ws/audio``), the EVS values,
band powers and HRV metrics of clinical outcomes, personal questionnaire responses with or without a session ID, reported sleep and dream records and the morning notes within saved learning plans (clock preferences and plans stay), the account's recorded wellness series and its compatibility ratings in the serving process, the voice biomarker history
of ``/api/v1/voiceai``, notifications that keep a key named like a body
reading (fired alerts, sent context, metadata or template variables), such
metrics in ``/api/v3/ai-gen`` outcomes (the rating stays), and
the readings the streaming engines hold in memory:
the R-R intervals buffered by ``/api/v1/biometrics`` with its closed-loop
controller, the EVS scorer's baseline and scored windows, the closed-loop
coordinator's ingested frames and history, the session orchestrator's samples
and telemetry, the scorer of every open ``/ws/evs`` socket, and the compiled
Kuramoto program of ``/api/v1/scpn`` — a running
orchestrated session ends without being recorded, and a socket opened before
the withdrawal continues from a new, stopped loop or idle orchestrator
(``RET-BIOMETRIC``, owner decision 2026-11-19: delete without undue delay).
If another worker holds a breathing session, it discards earlier beats and
scores on the next session read, score, summary or socket update. Renewing
consent cannot restore those readings. You can continue the breathing rhythm
without sharing new beats.

Declining or withdrawing ``PUR-BIOMETRIC`` deletes your therapy mood entries,
including notes and activities, and your questionnaire answers, scores and
associated flags in both therapy APIs. Your preferences and conversations
remain available. Granting permission again starts an empty journal.

Refusing or withdrawing ``PUR-BIOMETRIC`` also deletes manual tracker values,
intervals, events and notes. A temporary restriction hides them from the
tracker and weekly plan while preserving the records. Source-specific
import permissions and imported observations remain separate. An open
tracker discards its draft on withdrawal.

What a withdrawal deletes is declared in one list, ``BIOMETRIC_FORGETTERS`` in
``fluctara.privacy.biometric_retention``, and account erasure runs the same list
(component ``CMP-BIOMETRIC``); a store that keeps biometric data adds
its forgetter there, and a test fails when a declared forgetter cannot be
imported or does not take ``(user_id, db)``. Which operations receive
biometric values is declared in ``fluctara.privacy.biometric_routes``: each is
gated (its endpoint checks ``PUR-BIOMETRIC``), pending with the reason it is
not gated yet (for example, research results awaiting a separate purpose), or explained
as carrying no reading; a test scans
every route's body and query fields for biometric names; for generic reading
names (``signal``, ``samples``, ``voltages``, ``readings``, ``audio_samples``,
…), body quantities (``ecg``, ``veog``, ``thoracic``, ``etco2``, ``pupil``, …)
and units only body readings carry (``uv``, ``mmhg``, ``µV`` in a description,
…) on fields that hold numbers or lists; and for unlabelled series of numbers,
which count as readings until their operation is classified. It fails on an
operation that is in none of the lists, on a gated endpoint that does not check
the choice, and on a gated operation the scan cannot see that is not listed by
hand with the reason (``SEEN_BY_HAND``), so taking any operation off the gated
list fails. The scan cannot see inside a free-form mapping (a ``dict`` or
``Any`` body, such a field at any depth, or a body model that keeps unknown keys
with ``extra="allow"``), where readings can arrive under caller-chosen names, so
every writing operation that has one must be gated (and in ``SEEN_BY_HAND``
when the field scan does not already see it), pending, or listed in
``FREE_FORM_NOT_READINGS`` with the reason; a new route with a free-form body
fails the inventory until it is classified.

``DELETE /api/v1/privacy/data?idempotency_key=...`` runs account erasure through
the cross-store rights coordinator. Its receipt reports every component as
``completed``, ``retained``, ``delayed``, ``failed``, or ``not_applicable``. In
addition to durable stores and biometric forgetters (``CMP-BIOMETRIC``),
account erasure clears non-biometric per-account records kept in process memory
by registered current and compatibility routers and services in the
serving process (``CMP-COMPAT-MEMORY``, declared in
``fluctara.privacy.compat_memory_erasure.COMPAT_MEMORY_ERASERS``, manifest
``2026-11-24.2``). Process-memory erasure applies to the serving process only.
The session outcomes in ``outcomes.db`` and the ARSIS profile in
``arsis_profiles.db`` are exported and erased with the account too
(``CMP-AUXILIARY``, manifest ``2026-11-24.3``). Delivery receipts, evidence
graphs and claims are exported but kept on erasure, which reports
``CMP-INTEGRITY`` as ``retained`` under ``RET-INTEGRITY`` (manifest
``2026-11-24.4``).
Clients must display component states honestly and must not collapse them into
a claim that data was “deleted everywhere.”

Retention, backup, and restore boundaries
-----------------------------------------

Active primary-store rows are deleted by their owner columns. A coded legal or
operational hold may instead report ``retained`` with a reason code and review
boundary; the receipt does not expose the retained value.

Backups are not rewritten in place. Account erasure records a delayed backup
tombstone so an authorised restore cannot silently reintroduce erased data.
Reconciliation or backup expiry must later close that component. Copies already
downloaded by the owner or held by an external processor are outside a local
receipt and require separate deletion or expiry evidence.

Migration and verification
--------------------------

Alembic revision ``e6f7a8b9c0d1`` creates
``personal_data_field_tombstones`` with owner lookup and owner/domain/
idempotency replay indexes. The migration is reversible without removing the
body or context stores.

Focused verification covers encrypted history-wide redaction, digest-chain
reconstruction, stale/conflicting requests, owner isolation, anonymous denial,
restart replay, both export formats, account-erasure component truth, migration
upgrade/downgrade/re-upgrade, and the production-exported browser journey.


EVS and individual alpha frequency
----------------------------------

Submitting EVS or individual alpha frequency (IAF) requires ``PUR-BIOMETRIC``, even for
one-time calculations such as a coach debrief, protocol rotation, federated EVS aggregation
or theta-gamma personalization. A missing choice returns HTTP 403. A protocol outcome
without EVS or an ordinary profile edit without readings can still be submitted.

Withdrawal removes EVS scores and grades, dose and washout projections, IAF anchors and
IAF-adjusted theta-gamma sessions. It also removes values without an origin label.
Independent protocol reports, coach session settings and profile safety flags remain.
This includes nested profile and preference data. Average and peak EVS scores and
estimated IAF are removed. Pulse volume and notification settings remain.
Only sessions with a score count toward a coach fingerprint or mean.
