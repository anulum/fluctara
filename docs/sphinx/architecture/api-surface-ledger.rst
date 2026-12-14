.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — API surface ledger reference

API surface ledger
==================

Every capability of Fluctara is moving into the web app (``fluctara-app``). A
route the server mounts may only be retired once nothing depends on it, and until
now nothing recorded who depends on which route. The API surface ledger does: one
record for every lazy router registration and every route the server mounts
outside the registry, each with its product area, its disposition and its
consumers other than the app.

- Vocabulary and checks: ``src/fluctara/api/v1/surface_ledger.py``
- Records: ``src/fluctara/api/v1/surface_ledger_records.py``
- Product-area records: ``src/fluctara/api/v1/surface_ledger_*.py``
- Copy of the app's consumption snapshot:
  ``src/fluctara/api/v1/app_api_consumption.json``

Comparing HTTP responses
------------------------

Use ``fluctara.parity`` to compare response semantics. Define one
``EndpointCase`` per request with a unique name. Select fields with
dot-separated object keys in ``semantic_paths``. An empty selection
checks only the HTTP status. A missing field fails even when both
responses omit it. An explicit JSON null matches another null.

The comparison preserves integer precision and distinguishes booleans
from numbers. ``numeric_tolerance`` is a finite, nonnegative absolute
difference. The default is zero. It applies to numeric values inside
selected objects and arrays. Objects must have the same keys and arrays
must retain their length and element order. Nonfinite numbers fail.

Run ``probe_standalone_import`` with the trusted CCW installation root
and its Python executable. Use ``run_standalone_endpoint_cases`` for the
batch and ``run_endpoint_case`` with the local test client. Pass both
snapshots to ``compare_snapshots``. Inspect ``status_match`` and
``field_results`` separately. The standalone process reads requests from
standard input. Treat reports as sensitive because they contain response
bodies. Use isolated test data for operations that change state.

Who consumes a route
--------------------

**The app.** Use by the app is never written by hand. ``fluctara-app`` extracts
every request it sends with the TypeScript checker and commits the result as
``config/api-consumption.json`` (``pnpm api:consumption``). The server keeps a
byte-identical copy, because CI in one repository cannot read the other, and
records the app commit it was taken from in ``APP_CONSUMPTION_SOURCE_COMMIT``.

The snapshot may over-state use but never under-state it. A part of a path it
cannot resolve is written ``{}`` and stands for any characters, possibly none and
possibly several segments; ``ANY`` stands for every method including a WebSocket
upgrade.

**The public website.** The site in ``docs/site`` posts purchase forms to
``https://api.fluctara.com/api/v1/public-purchases/checkout`` and links to
``/api/v1/public-purchases/recover``. The ledger reads every HTML page for form
actions and links on that origin, so a new call from the site is seen without a
copy.

**Everyone else** is named on the record: ``payment_provider`` (Polar webhooks),
``operator`` (operator-only routes, metrics), ``platform_probe`` (``/health``),
``development`` (schema pages outside production), ``mail_link``, ``website``.

The current consumer snapshot includes the studio export client. Its
``studio_exports`` registration is ``in_app``, and the mounted-route test binds
submission, listing, reading, cancellation, download-access issuance and
download delivery to the maintained client. The cross-repository parity guard
uses this snapshot and the active ``fluctara-app`` source; it does not read the
archived Svelte endpoint catalogue.

The snapshot also includes the calibration passport page (``/calibration``). Its
``calibration_passport`` registration is ``in_app``, and the mounted-route test
binds reading, saving and deleting the passport to the page;
``POST /api/v1/calibration/passport/iaf-from-eeg`` is reached by no app request
yet. The browser sensor bus reaches ``/ws/devices``, so ``fluctara.ws.devices``
is ``in_app`` as well; a socket connection is not physical acquisition or output
qualification.

When a request reaches a route
------------------------------

A consumed operation reaches a mounted operation when the methods agree (or either
side is ``ANY``) and some concrete path matches both patterns. On the route side
``{name}`` is one non-empty segment and ``{name:path}`` one or more characters; on
the consumed side ``{}`` is any characters. The check intersects the two patterns
as automata instead of testing a sample path, because a sample would silently
miss ``/api/v1/audio/{}`` reaching ``/api/v1/audio/binaural/chaos``. A
trailing-slash difference still reaches the route, since the server redirects it.

Routes are flattened from the routers themselves, through nested
``include_router`` calls and mounts; the test suite checks that the flattened
operations cover every operation in the OpenAPI schema, so a lost include prefix
would fail.

Dispositions
------------

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Disposition
     - Meaning
   * - ``in_app``
     - The app reaches at least one operation of the registration. Derived,
       never chosen.
   * - ``server_only``
     - A consumer outside the app needs it (website, payment provider,
       operator, probe). Names its consumers and reason.
   * - ``port``
     - Real and wanted; needs a screen in the app.
   * - ``finish_then_port``
     - Wanted, but fabricated, unfinished or unwired; made real first.
   * - ``retire``
     - Replaced or not part of the product; names the reason.
   * - ``owner_decision``
     - A product-scope question for the owner.
   * - ``triage_pending``
     - Not examined yet.

Every disposition other than ``in_app`` and ``triage_pending`` needs a reason;
``server_only`` also needs a consumer.

What the tests enforce
----------------------

``tests/integration/test_surface_ledger_registry.py`` builds the real application
with every lazy router materialised and fails when:

- a registration has no record, or a record names no registration (checked with
  an added unrecorded registration, so the gate is shown to see what never
  entered it);
- a server-level route has no record, or a record that is not conditional is not
  mounted;
- the app reaches a registration whose record is not ``in_app``, or an
  ``in_app`` record is reached by nothing;
- the website reaches a registration whose record does not name the website;
- an app or website request reaches no mounted route;
- two registrations mount the same operation;
- any registration, across all ten product areas, has no disposition or no mounted operations;
- the count of ``triage_pending`` records differs from
  ``TRIAGE_PENDING_CEILING``, which is lowered as triage proceeds.

``tests/unit/test_surface_ledger.py`` calibrates the parsing, the website scan,
route flattening and the pattern intersection on small fixtures.

Keeping the copy current
------------------------

.. code-block:: bash

   python tools/check_app_api_consumption.py              # compare with ../fluctara-app
   python tools/check_app_api_consumption.py --update     # copy, then record the app commit

The tool exits 1 when the copy is missing, differs from the app's snapshot, or
the sibling app checkout is absent; pass ``--app-root`` when ``fluctara-app`` is
checked out at another path.

State on 2026-09-15
-------------------

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * -
     - Count
   * - Registrations
     - 215 (200 REST, 15 WebSocket)
   * - ``in_app``
     - 50
   * - ``server_only``
     - 3 (``purchase_access``, ``purchase_pages``, ``operations``)
   * - ``triage_pending``
     - 162, including all 74 compatibility families
   * - Server-level routes
     - 8 (``/``, ``/static``, ``/health``, ``/metrics``, and the four schema
       pages)
   * - App requests in the snapshot
     - 203, all reaching a mounted route
   * - Website requests
     - 2, both reaching a mounted route

Account binding of compatibility routes
---------------------------------------

Compatibility routes keep the legacy wire shape, which names an account with
``user_id`` in the path, query or body. The token is authoritative:
``require_same_account`` (``api/v1/deps.py``) refuses a request that names
another account with 403 and acts on the caller when no account is named. On
2026-09-15 a scan of every registered route for a ``user_id`` parameter without
the token dependency found ``advanced-ai``, ``wellness-ai`` and ``analytics``
(v3) serving and changing any account's data; they are bound as above, and so
are ``coach`` (v2 by the same check; every v3 route acts on the caller's own
sessions, which had all been kept under one shared key). The same scan found
``POST /api/v1/predictive/cohorts/{cohort_id}/members`` enrolling any named
account; membership is now the caller's own, and defining, listing and reading
cohorts and the population summary require the operator role. The other
candidates were not defects: ``auth /audit/events`` checks the operator role
inside the handler, community ``profile/{user_id}`` is public by design,
community ``challenges/user/{user_id}`` lists challenges whose public
leaderboards already name every participant, and the space-weather correlation
and recommendation routes answer 501.

Practice registrations
----------------------

Practice records cover 65 REST and WebSocket registrations. The app reaches 28;
the other 37 are retained as ``finish_then_port`` with their required app workflow
and qualification recorded. This classification does not establish an effect,
hardware eligibility or production availability. It does not retire any route.

``in_app`` means that at least one operation is consumed; it does not mean that
every operation of that registration has a finished interface. Route order stays
owned by the router registry; grouping the ledger records does not reorder routes.
The pending-registration ceiling is zero across every product area. All current
registrations have a decision, and an added unrecorded registration still fails
the real-registry check. The consumption copy records the current 299-request
app snapshot, including the single-neuron, Cymatics, ARSIS, SSGF, reported sleep/dream journal, calibration passport, resonance-test, functional-carrier, signed offline listening lease, synthetic biometrics demonstration lab, synthetic EVS demonstration and synthetic theta–gamma demonstration workflows.

Complete classified catalogue on 2026-10-03
-------------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 60 40

   * - Measure
     - Count
   * - Registrations
     - 220
   * - Registered REST/WebSocket operations
     - 2,411
   * - Registrations reached by app requests
     - 62
   * - ``server_only``
     - 6
   * - ``port``
     - 0
   * - ``finish_then_port``
     - 151
   * - ``retire``
     - 1
   * - ``owner_decision`` / ``triage_pending``
     - 0 / 0
   * - Server-level records
     - 8

The nine non-Practice record owners cover Wellness, Insight, Devices, Community,
Immersive, Research, Business, Account and Platform. Combining their immutable
records does not change the router registry's mounting order or public routes.
Existing app reach and server-only consumers remain authoritative.

A classification records the next construction or consumer decision. It does
not establish tested behaviour, a completed app workflow, provider/hardware
access, medical eligibility, regulatory clearance or production availability.
Some operations in an ``in_app`` registration may still have no interface.

The Predictor alias delegates to the canonical ARSIS contract used by ``/arsis``;
its ``retire`` disposition records that replacement, without removing the route.
Compatibility KEEP, deployed replacement and external-client evidence still gate
any actual removal. Operator monitoring remains server-side, including explicit
absence when metrics or a queryable log store do not exist.

For maintainers, change the owning area's records and run the actual registry,
client-snapshot and OpenAPI checks together. Keep the old public routes and
snapshot copy intact when rolling back a classification; no database migration
is involved.

Complete reported journal registration
---------------------------------------

The authenticated ``/sleep`` journal consumes all 13 native recording operations
for caller-reported sleep, dream narratives and civil-clock preferences. Its
registration is ``in_app``; this does not supply detected sleep, a validated
score, physiological estimates or emitted cues. The separate nine-operation
``/api/v3/advanced-sleep`` compatibility family remains mounted and
``finish_then_port``, without an app consumer. Its questionnaire, audio, debt
and recovery workflow still requires independent completion.
