Middleware Stack
================

Fluctara's middleware pipeline processes every HTTP request. The stack
is defined in ``src/fluctara/server.py`` and the implementations live
in ``src/fluctara/middleware/``.

Starlette processes middleware bottom-to-top (last added = outermost),
so the registration order in ``create_app()`` determines execution
order.

Execution Order
---------------

The table follows incoming HTTP request order, outermost first. When enabled, tracing and request metrics wrap the listed layers.

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Middleware
     - Purpose
   * - ``RequestIDMiddleware``
     - Reuses a supplied request ID or generates one, stores it on request
       state and echoes it in the response.
   * - ``AccessLogMiddleware``
     - Logs completed HTTP requests, including their request ID, safe path,
       status and elapsed time.
   * - ``CORSMiddleware``
     - Applies the configured origin list and explicit method and header lists.
   * - ``RateLimiterMiddleware``
     - One pure-ASGI limiter holds every configured route-family budget. It
       applies sliding-window client limits and optional shared limits, returns
       429 when a limit is reached, and does not read the request body.
   * - ``AuthMiddleware``
     - Authenticates protected requests and attaches the verified account and
       starting tier before quota enforcement.
   * - ``QuotaManagerMiddleware``
     - Applies daily request and resource budgets per authenticated account or
       anonymous network.
   * - ``InputValidatorMiddleware``
     - Enforces body-size limits and validates inspected request bodies.
       If the client disconnects during the read, the server records status
       499 and discards the partial body before routing. The Studio ZIP
       importer handles its own streamed reads with the same status.
   * - ``SecurityHeadersMiddleware``
     - Adds the configured security headers to downstream responses and
       preserves an explicit route referrer policy.
   * - ``FrontendCompatMiddleware``
     - Rewrites recognised legacy HTTP paths before capability policy and
       routing.
   * - ``CapabilityPolicyMiddleware``
     - Checks the configured capability policy before calling the application.
   * - ``ResponseCacheMiddleware``
     - Supplies conditional caching for eligible API responses.
   * - ``JsonUnicodeBoundaryMiddleware``
     - Checks the JSON Unicode boundary before routing.
   * - ``ChoiceAdmissionMiddleware``
     - Keeps the privacy choices that a request or a socket message has checked
       entered until it is handled, so the erasure after a withdrawal waits for
       it.

HEAD Requests
-------------

A route answers ``HEAD`` only when it declares it. ``refuse_undeclared_head``
(``src/fluctara/api/v1/head_requests.py``) runs before the plan check of every
API route and answers any other ``HEAD`` request with status 405 and the
declared methods in ``Allow``. FastAPI 0.170 and later would otherwise run the
``GET`` function of the route, and the plan check, which knows a paid route by
its method, would let it pass.

Validation-Error Responses
--------------------------

``fluctara.middleware.validation_errors`` pairs
``JsonUnicodeBoundaryMiddleware`` (the ASGI JSON boundary
refusing unpaired UTF-16 surrogates before routing, bounded to
``MAX_BODY_BYTES``) with the ``RequestValidationError`` handler
``validation_error_response``.

``validation_error_response`` and ``json_safe`` encode validation error
details iteratively (no Python recursion) under explicit bounds so
deeply nested or oversized client payloads never turn a ``422`` into a
``500``:

- Nested containers beyond ``MAX_ECHO_DEPTH`` (``16``) are replaced
  with ``MAX_DEPTH_MARKER`` (``"<truncated: maximum depth exceeded>"``).
- Echoed error fields exceeding ``MAX_ECHO_NODES`` (``512``) containers
  and items are replaced with ``MAX_NODES_MARKER``
  (``"<truncated: maximum size exceeded>"``), while ``loc`` path lists
  remain intact.
- Circular references become ``CYCLE_MARKER``
  (``"<circular reference>"``); shared non-cyclic siblings are
  preserved.
- Non-finite floats (``NaN``, ``Infinity``, ``-Infinity``) become
  strings, lone UTF-16 surrogates in strings and keys become
  ``U+FFFD``, and raw byte buffers decode as UTF-8 with ``U+FFFD``
  replacement.

These bounds apply to bodies the interpreter's ``json`` decoder takes. It
refuses deeper nesting: beyond about 65,000 levels on CPython 3.14 and later,
whose decoder is bounded by a guard on the real C stack (default 8 MiB).
FastAPI's body parser answers such a body with a fixed
``400`` (``{"detail": "There was an error parsing the body"}``) before
validation, so it never reaches the ``422`` handler and never becomes a
``500``.

Configuration
--------------

Middleware parameters are configured via ``create_app()`` arguments or
environment variables:

.. code-block:: python

   app = create_app(
       cors_origins=["https://fluctara.com", "http://localhost:5173"]
   )

Several route-family rate limits read environment settings. Body and
security-header policies are passed when the application registers their
middleware.

Recovery Utilities
------------------

The recovery module supplies three utilities for callers. CircuitBreaker
tracks availability across failures and trial successes. RetryPolicy
calculates capped delays without sleeping. FallbackRegistry stores and
retrieves configured service values.

Response Caching Middleware
---------------------------

``ResponseCacheMiddleware`` (``src/fluctara/middleware/response_cache.py``) is
mounted in ``create_app()`` on ``/api/v1/`` as a pure-ASGI middleware that adds
``ETag`` (truncated SHA-256) and default ``Cache-Control`` headers and handles
conditional ``304 Not Modified`` requests for small known-length ``GET`` ``200``
responses up to ``max_cache_bytes`` (default ``1 MiB``). Unknown-length chunked
streams of any media type (responses without ``Content-Length``),
streaming/archive media types (``audio/*``, ``video/*``, ``text/event-stream``,
``application/octet-stream``, ``application/zip``), ``Content-Disposition:
attachment`` downloads, responses with ``Content-Length > max_cache_bytes``, and
responses carrying ``Cache-Control: no-store`` or an upstream ``ETag`` bypass
buffering immediately and stream directly to the client with strictly bounded
memory. Existing upstream ``Cache-Control`` headers and multi-value response
headers (such as multiple ``Set-Cookie`` entries) are preserved intact.

Multi-Worker Shared Runtime State
---------------------------------

Single-worker deployments keep rate-limit sliding windows, daily usage quotas,
and per-account closed-loop coordinators in process memory by default. When
running multiple API worker processes, configure shared cross-process state so
budgets and live adaptation state never split across workers:

- **Shared rate-limit and quota counters** (``src/fluctara/middleware/shared_counters.py``):
  set ``FLUCTARA_SHARED_COUNTERS_DB_PATH`` for a WAL SQLite counter store
  (``BEGIN IMMEDIATE`` transactions with wall-clock sliding windows) or
  ``FLUCTARA_REDIS_URL`` for atomic Redis Lua counters. Both
  ``RateLimiterMiddleware`` (per-surface namespaces: ``auth``,
  ``purchase_initiation``, ``purchase_delivery``, ``audio``,
  ``marketplace_votes``) and ``QuotaManagerMiddleware`` offload counter updates
  via ``run_in_threadpool``.
- **Closed-loop cross-worker state mirror** (``src/fluctara/closedloop/state_mirror.py``):
  set ``FLUCTARA_CLOSEDLOOP_STATE_DB_PATH`` so real per-account coordinators
  mirror status, bounded adaptation history, cross-worker
  ``POST /api/v1/closedloop/stop`` signals, and ``PUR-BIOMETRIC`` erasures
  across workers. Payloads seal at rest with AES-GCM under
  ``FLUCTARA_PHI_ENCRYPTION_KEY`` (failing closed in production when unset).
  Demonstration loops stay process-local and never write to the mirror.
