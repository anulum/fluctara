.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Experimental geometry workbench guide

Geometry lab
============

Sign in and open **Practice → Geometry lab** (``/ssgf``). The compiled
SSGF 16-layer numerical model exposes simulated coherence, spectral
values, costs and audio intent. These are not physiological
measurements, clinical evidence or emitted audio. The interface follows
English or Slovak preferences.

Controls and deliberate execution
---------------------------------

+------------------+----------------------------------------------------------+
| Control          | Accepted value                                           |
+==================+==========================================================+
| Layers           | Fixed at 16                                              |
+------------------+----------------------------------------------------------+
| Learning rate    | Finite number from 0 to 1                                |
+------------------+----------------------------------------------------------+
| Micro iterations | Integer from 1 to 100                                    |
+------------------+----------------------------------------------------------+
| Noise amplitude  | Finite number from 0 to 1                                |
+------------------+----------------------------------------------------------+
| PGBO bridge      | On or off                                                |
+------------------+----------------------------------------------------------+
| Seed             | Canonical decimal integer from 0 to 18446744073709551615 |
+------------------+----------------------------------------------------------+
| Outer cycles     | Integer from 1 to 100 per advancement                    |
+------------------+----------------------------------------------------------+

The seed is text so every digit survives browser storage and transport.
Leading zeros, signs, exponent notation and values beyond the maximum
are refused. A blank or invalid control remains an editable draft; it
cannot initialise, advance or save. Changing controls does not change a
running geometry until you explicitly initialise it again. Outer cycles
select the next batch size.

Two independent geometry lifetimes
----------------------------------

**Account geometry** uses the authenticated REST engine. Initialise
replaces that account’s geometry. Advance reads one complete native
batch; Read state and Read audio intent inspect the account engine.
Reset forgets it. Reads after reset may lazily create native defaults;
their initialisation controls remain labelled unknown. Another tab can
change this account engine. If its state differs from the observed
receipt, prior history is discarded rather than joining different runs.

**Connection geometry** requires Connect, then Initialise. This socket
has its own engine and never advances the REST engine. Reset removes
connection geometry; disconnect or leaving the page closes the owned
connection. Reconnecting starts without geometry. A completed receipt
retained after disconnection belongs to the previous connection.

Each geometry lifetime permits **200 cumulative outer cycles**.
Excessive work is rejected before any cycles run. Initialise or Reset
starts a new lifetime. REST geometry is process-local: restart, idle
expiry or eviction can discard it. Multiple workers need sticky routing.
Saved controls do not make native geometry durable.

One operation runs at a time. Cancel stops accepting its response. A
cancelled or failed REST mutation may already have advanced the account
engine; its local receipt is discarded and Advance stays disabled until
an explicit Read state or Initialise. The mutation is not automatically
repeated. Socket interruption closes the connection; reconnect and
initialise before further work. Socket connection and command deadlines
are 15 seconds.

Saved controls and account privacy
----------------------------------

Save settings explicitly commits a complete private control document.
Reload settings reads it. Default settings changes the draft only.
Remove saved settings deletes that account document without resetting
either geometry. Unsaved defaults are labelled absent. Lost write
acknowledgement makes saved state unverified until a fresh read.

Authenticated GET, PUT and DELETE use ``/api/v1/ssgf/workspace``. GET
returns ``preferences: null`` when no document exists. PUT requires all
eight fields, including ``schema_version: "fluctara.ssgf.workspace.v1"``
and decimal-text ``seed_decimal``. The existing sealed account store
persists only controls. Corrupt or inaccessible records are unavailable
rather than fake defaults. Explicit removal can recover an unreadable
document.

Preferences remain available in a Python-only installation. Execution
needs the real ``RustSSGFEngine``; absent compiled support is shown as
unavailable. Changing account removes the previous draft, observations
and owned connection.

Observed results and private JSON
---------------------------------

Admitted batches display all twelve native log fields and seventeen
audio intent fields. The static chart selects actual coherence, Fiedler
value, spectral gap, total cost or micro cost. Dimensionless values
remain dimensionless; intended frequencies use Hz and spatial angles use
degrees. There is no browser solver or invented node geometry. See
`native computation and field meaning <../theory/ssgf.html>`__.

Choose account or connection scope and explicitly download its observed
JSON. The ``fluctara.ssgf.observation.v1`` document contains scope,
complete actual logs, state, audio intent and known initialisation
controls. Unknown controls remain null. Provenance identifies synthetic
geometry and compiled Rust; physiological measurement, emitted audio and
persisted geometry flags are false. No authentication token or account
identifier enters the download.

Replay is deliberate: enter the recorded complete controls, initialise a
new geometry and advance the same batch. Export is an observation
receipt, not a native checkpoint or a portability promise across engine
revisions. Empty observations cannot be exported. Retain downloaded
settings privately.
