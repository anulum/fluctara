Startup Benchmarks
==================

``tests/unit/test_startup.py`` enforces performance budgets for the API
server startup path. All import-cost tests run in subprocess isolation so
prior test imports cannot mask regressions.

Tests
-----

``test_create_app_route_count``
   Asserts ``create_app()`` registers >= 700 routes (currently 748).

``test_create_app_timing``
   Asserts ``create_app()`` completes in < 10 s.

``test_server_import_does_not_load_route_modules``
   Subprocess-isolated. Imports ``fluctara.server`` in a clean Python
   process and verifies:

   - <= 15 fluctara modules are loaded (currently 11).
   - Zero route modules (``*.routes.*``) appear in ``sys.modules``.

``test_server_import_total_module_count``
   Subprocess-isolated. Asserts total new ``sys.modules`` entries after
   importing ``fluctara.server`` stay < 500 (currently 349).

``test_registry_load_produces_all_routers``
   Loads every :class:`~fluctara.api.v1.registry.LazyRouter` entry and
   asserts exactly 67 REST + 7 WebSocket routers are returned.

``test_registry_lazy_entries_are_not_preloaded``
   Verifies each :class:`~fluctara.api.v1.registry.LazyRouter` has the
   expected ``_module``, ``_attr``, and ``load`` attributes.

Budgets
-------

=================================  ===========  ===============
Budget                             Threshold    Current value
=================================  ===========  ===============
fluctara modules at import         <= 15        11
Total new sys.modules              < 500        349
create_app route count             >= 700       748
create_app wall time               < 10 s       ~2 s
REST routers                       == 67        67
WebSocket routers                  == 7         7
=================================  ===========  ===============

These thresholds are intentionally loose enough to absorb normal growth
while catching architecture regressions (e.g. a route file importing a
heavy dependency at module level).
