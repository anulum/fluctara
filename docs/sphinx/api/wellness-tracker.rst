Personal Wellness Tracker — ``/api/v1/health-data``
======================================================================

**Modules:** ``src/fluctara/api/v1/health_data.py``,
``src/fluctara/health_data/observations.py``, ``src/fluctara/health_data/consent.py``,
``src/fluctara/health_data/store.py``, ``src/fluctara/health_data/report_retention.py``

A person's own wellness record: the ratings they enter, the readings a connected
source produces, the nights they slept, the meals and supplements they logged. Every
route acts on the caller's own observations; nothing here reads or writes another
account's.

What every observation carries
------------------------------

``provenance`` says where the value came from — ``self_report``, ``device``,
``connected_app`` or ``session`` — and ``consent_basis`` describes how it arrived.
For an import, this field refers to the source consent recorded in
``consent_id``. ``type``, ``kind`` and ``unit`` describe what it is a reading of;
``started_at``, ``ended_at`` and ``recorded_at`` are ISO 8601 **with a time zone
offset**, and a moment without one is refused, because it cannot be placed in a day.
``source``, ``source_record_id`` and ``dedupe_key`` let a resynchronisation be
recognised and kept once.

Measured types are readings of metrics the product already defines — the 0–10
self-ratings of :mod:`fluctara.wellness.self_ratings`, device metrics of
:mod:`fluctara.predictive.metrics`, and ``resting_hr`` from
:mod:`fluctara.analytics.metric_categories`. The last is explicitly a resting
heart-rate reading, separate from an arbitrary ``heart_rate`` sample; its
direction is lower-is-better. Trends use the shared direction rules.

Endpoints
---------

.. list-table::
   :header-rows: 1
   :widths: 10 30 60

   * - Method
     - Path
     - Description
   * - GET
     - ``/types``
     - Every observation type with its kind, unit, bounds and direction, and the per-account limits.
   * - POST
     - ``/observations``
     - Record one observation the caller entered. 403 when biometric processing is unavailable. 400 names the rule it broke; 409 when the account holds the most observations we keep.
   * - GET
     - ``/observations``
     - The caller's observations, newest first. Filters: type (repeatable), since, until, limit (at most 500).
   * - GET
     - ``/observations/{id}``
     - One observation of the caller; a foreign id is the same 404 a missing one gives.
   * - DELETE
     - ``/observations/{id}``
     - Delete one of the caller's observations.
   * - GET
     - ``/today``
     - Today's observations grouped by type. time_zone is required (IANA name): the day runs from local midnight to local midnight. 400 for a zone this system does not know, with no fall back to the server's.
   * - GET
     - ``/trends/{type}``
     - The trend of one type over the caller's own records, with the basis it rests on. 409 for a type that carries no value, 400 for one we do not keep.
   * - POST
     - ``/consents``
     - Record a consent to import from one source, naming the observation types it covers.
   * - GET
     - ``/consents``
     - Every consent the caller holds, granted or withdrawn, oldest first.
   * - DELETE
     - ``/consents/{id}``
     - Withdraw one consent: it stops further imports and deletes nothing, and the receipt counts visible stored observations and names the erasure route.

Time windows
------------

Use an ISO 8601 timestamp with Z or a numeric offset for ``since`` and ``until``. An
invalid timestamp or missing offset returns 400. Both bounds include the instant they
name. For example, ``02:45+02:00`` occurs before ``02:15+01:00`` on the same date.

A manual value, interval or event (even a note alone) requires current
``PUR-BIOMETRIC`` permission. The label ``entered by the account holder``
identifies the source. The app checks permission before sending the entry
and the server checks again before writing. A temporary restriction hides
these reports from lists, day totals and trends. An individual lookup returns
404. The owner can still delete a stored entry by ID. Refusal or withdrawal
deletes the reports and notes, including older entries. Granting permission
again cannot restore them. Imported records retain separate source controls.

The tracker checks consent before waiting to save a report and again
after it reserves the account's storage. If the owner withdraws consent
and grants it again during the wait, the earlier submission returns
``403`` with reason ``choice_changed``. Submit a new report under the new
grant. Renewing consent without a withdrawal leaves queued reports valid.

The tracker orders stored and journal observations by start instant before applying
``limit``. It preserves the original offsets. Trends accept the same inclusive ``since``
filter. The ``today`` route includes local midnight and excludes the next midnight.

Records the tracker shows but does not own
------------------------------------------

The tracker includes journal values only while ``PUR-BIOMETRIC`` allows
processing. Without it, lists, today’s totals and trends omit those values.
A lookup or deletion by projected ID returns 404. Withdrawing removes the
source entries and refreshes the open tracker. The tracker stores its own entries
separately and removes them on the same withdrawal.

A person who already used the mood journal does not have to enter their mood twice. Journal
entries are projected on read: each entry appears as observations of the types it carries,
timed at the entry, marked with ``projected_from`` naming the record that owns them and the
route where they can be changed or removed. Nothing is copied into the observation store, so
editing an entry in the journal changes what the tracker shows, and deleting a projected entry
answers 409 naming ``/api/v1/therapy/mood/entries``. A trend reports ``projected_entries`` so a
reader knows how much of it came from elsewhere.

Consent and erasure
-------------------

Importing from a device or an application requires an active consent covering that
source and that observation type; without one the import is refused. Withdrawing a
consent stops further imports under it. Erasing what was already imported is the
privacy pipeline's job (``/api/v1/privacy/rights/jobs``), and the withdrawal answer
says so rather than implying the data is gone. Tracker rows are owned by the account
in the shared store, so the rights pipeline exports and erases them with everything
else that account holds.

Limits
------

At most 50 000 observations and 200 consent records per account, and 500 observations
per response.

Connector core — not a live provider connection
-----------------------------------------------

``health_data/connectors/core.py`` keeps per-account provider credentials and an
incremental cursor in a sealed GenericStore engine. Its internal bind needs active
source consent. The bounded sync runner rechecks consent, sends each row through
the tracker's validated/de-duplicating import, and advances the cursor only after
a page succeeds. A failed page can be replayed. Status, receipts and rights export
do not disclose bearer or cursor tokens. Local disconnect removes local
credentials, but does not revoke upstream OAuth access, withdraw consent or
erase imported observations. A provider-specific worker must serialize sync
per account/provider across processes; this core does not provide a distributed
lease or claim cross-process exactly-once import.

Each connector import uses the exact consent recorded when the account
connected. The tracker checks the owner, source, scope and withdrawal
state again before saving each reading. Another active grant cannot take
over a withdrawn permission. If withdrawal interrupts a page, earlier
readings retain their original consent and the cursor stays at the last
completed page. Replaying the same reading after reconnecting preserves
its original consent identifier.

The framework is exercised against a fake provider and real SQLite. Provider
OAuth callbacks, refresh, upstream revocation, a vendor sandbox or real-account
sync and app connection UI remain unimplemented. No route claims a connected
source until these provider-specific requirements are met.
