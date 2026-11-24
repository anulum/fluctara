Closed-Loop Coordinator
=======================

**Module:** ``src/fluctara/api/v1/closedloop.py``
**WebSocket:** ``src/fluctara/ws/closedloop.py``
**Prefix:** ``/api/v1/closedloop``

The closed-loop coordinator orchestrates real-time feedback between
biometric signal processing and entrainment parameter adaptation. It
wraps the Rust-backed ``ClosedLoopController`` and manages the control
loop lifecycle: start, monitor, and stop. Adaptation events — parameter
changes triggered by incoming biometrics — are recorded in an event
history for post-session analysis.

Each account has its own coordinator; the REST routes, the WebSocket and that
account's session orchestrator drive the same loop. Withdrawing
``PUR-BIOMETRIC`` stops and drops the account's coordinator with its ingested
frames and adaptation history; the REST routes and the WebSocket look the
coordinator up for every request and message, so a socket opened before the
withdrawal continues from a new, stopped loop.

REST Endpoints
--------------

.. list-table::
   :header-rows: 1
   :widths: 10 25 20 45

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/start``
     - —
     - Start the closed-loop coordinator. Initializes the Rust
       ``ClosedLoopController`` via PyO3, configures it, and begins the
       feedback loop. Returns HTTP 503 if the Rust engine is
       unavailable.
   * - POST
     - ``/stop``
     - —
     - Stop the closed-loop coordinator and freeze the control loop.
   * - GET
     - ``/status``
     - —
     - Return the coordinator's current status: running state, attached
       engine flags, adaptation count, current target beat frequency, and
       frequency adjustment count.
   * - GET
     - ``/history``
     - —
     - Return recent adaptation events. Accepts optional ``n`` query
       parameter (1–200, default 20) to limit the number of events returned.

WebSocket
---------

**Path:** ``/ws/closedloop``

The WebSocket interface mirrors the REST endpoints but enables
persistent, bidirectional communication for continuous closed-loop
operation. The client sends JSON messages with an ``action`` field and
receives JSON responses with a ``type`` field.

Frequency Adaptation
--------------------

Rule-engine outcomes that target ``param_index = 0`` are applied through
``FrequencyController`` rather than an inline clamp in the coordinator. The
shared controller clamps every requested delta to the supported 0.5–40 Hz beat
band, records the accepted adjustment, and resets to the configured base
frequency when a new closed-loop session starts. REST status exposes both
``target_frequency`` and ``frequency_adjustment_count`` so API and WebSocket
clients can confirm that closed-loop frequency adaptation is active.

**Client messages:**

.. list-table::
   :header-rows: 1
   :widths: 20 40 40

   * - Action
     - Payload
     - Description
   * - ``start``
     - —
     - Initialize the Rust engine and start the closed-loop
       coordinator.
   * - ``stop``
     - —
     - Stop the closed-loop coordinator.
   * - ``status``
     - —
     - Request current coordinator status.
   * - ``history``
     - ``{"n": 20}``
     - Request the last *n* adaptation events.

**Server responses:**

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Type
     - Description
   * - ``started``
     - Confirms the coordinator has started.
   * - ``stopped``
     - Confirms the coordinator has stopped.
   * - ``status``
     - Contains coordinator status fields (running state, iteration
       count, etc.).
   * - ``history``
     - Contains an ``events`` array of recent adaptation events.
   * - ``error``
     - Contains a ``msg`` field describing the error (e.g. unknown
       action, Rust engine unavailable).

**Example exchange:**

.. code-block:: json

   {"action": "start"}

.. code-block:: json

   {"type": "started"}

.. code-block:: json

   {"action": "status"}

.. code-block:: json

   {"type": "status", "running": true, "iterations": 42, "last_adapt_ts": 1711300000.0}

.. code-block:: json

   {"action": "history", "n": 5}

.. code-block:: json

   {"type": "history", "events": ["..."]}
