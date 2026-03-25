Startup Performance
====================

Fluctara's startup performance is tested via subprocess-isolated
benchmarks in ``tests/unit/test_startup.py``. These tests enforce
performance budgets that prevent architecture regressions.

Performance Budgets
--------------------

.. list-table::
   :header-rows: 1
   :widths: 40 20 20 20

   * - Metric
     - Budget
     - Current
     - Test
   * - fluctara modules at import
     - ≤ 15
     - 11
     - ``test_server_import_does_not_load_route_modules``
   * - Total new ``sys.modules``
     - < 500
     - 349
     - ``test_server_import_total_module_count``
   * - ``create_app()`` route count
     - ≥ 700
     - 748
     - ``test_create_app_route_count``
   * - ``create_app()`` wall time
     - < 10 s
     - ~2 s
     - ``test_create_app_timing``
   * - REST routers
     - == 67
     - 67
     - ``test_registry_load_produces_all_routers``
   * - WebSocket routers
     - == 7
     - 7
     - ``test_registry_load_produces_all_routers``

Lazy Router Registry
---------------------

The primary optimisation is the lazy router registry
(see :doc:`../architecture/lazy-registry`). Before its introduction,
``import fluctara.server`` eagerly loaded all 60+ route modules and
their transitive dependencies (~500 modules). After:

- **Module count at import dropped from 60+ to 11** (fluctara-specific)
- **Total new sys.modules dropped from 500+ to 349**
- **Route count unchanged** — all 748 routes still register correctly

Test Design
------------

Import-cost tests run in **subprocess isolation** to prevent
contamination from prior test imports:

.. code-block:: python

   result = subprocess.run(
       [sys.executable, "-c", script],
       capture_output=True, text=True, timeout=60,
   )

This ensures the test measures cold-import cost regardless of what
other tests have run in the same pytest session.

The ``test_server_import_does_not_load_route_modules`` test additionally
verifies that **zero route modules** (matching ``*.routes.*`` or
``*.v1.routes``) appear in ``sys.modules`` after importing
``fluctura.server``.

Budget Rationale
-----------------

Thresholds are set loose enough to absorb normal growth (new route
modules, new engines) while catching architecture regressions:

- A new route module adding 5 fluctara modules to the import would
  still pass the ≤ 15 threshold.
- But a route file that accidentally imports a heavy dependency at
  module level (e.g., importing an entire engine at the top of a route
  file) would breach the budget and fail the test.

Running the Benchmarks
-----------------------

.. code-block:: bash

   # Run startup tests only
   python -m pytest tests/unit/test_startup.py -v

   # Run with timing output
   python -m pytest tests/unit/test_startup.py -v --durations=10
