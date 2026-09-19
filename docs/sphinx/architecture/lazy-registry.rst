Lazy Router Registry
====================

The lazy router registry (``src/fluctara/api/v1/registry.py``) defines
every API router as a deferred-import descriptor. This keeps
``import fluctara.server`` cheap: router modules are imported when
``create_app()`` loads them, not when the server module is imported.

LazyRouter
----------

.. code-block:: python

   class LazyRouter:
       __slots__ = ("_module", "_attr", "_router")

       def __init__(self, module: str, attr: str = "router"):
           self._module = module
           self._attr = attr
           self._router = None

       def load(self):
           if self._router is None:
               mod = importlib.import_module(self._module)
               self._router = getattr(mod, self._attr)
           return self._router

Each ``LazyRouter`` stores a dotted module path and attribute name.
The actual ``importlib.import_module()`` call is deferred until
``create_app()`` iterates the registry and calls ``load()`` on each
entry.

After the first ``load()``, the router is cached in ``_router`` —
subsequent calls return the cached reference without re-importing.

Registry Contents
-----------------

On 2026-09-15 the registry holds 215 registrations: 200 in ``ROUTERS``
and 15 WebSocket routers in ``WS_ROUTERS``. Most modules export a single
``router``; some export several named routers, and a registration may
include further routers of its own. ``src/fluctara/api/v1/registry.py``
is the list; the :doc:`api-surface-ledger` records who consumes each
registration and what happens to it next, and its tests fail when a
registration has no record.

Startup Budgets
---------------

``tests/unit/test_startup.py`` measures the import cost in isolated
subprocesses and enforces:

.. list-table::
   :header-rows: 1
   :widths: 60 40

   * - Budget
     - Limit
   * - fluctara modules loaded by ``import fluctara.server``
     - at most 30
   * - All new ``sys.modules`` entries on that import
     - fewer than 500
   * - ``create_app()`` wall-clock time
     - under 30 s, scaled for coverage and hosted CI
   * - Routes registered by ``create_app()``
     - at least 700

When the registry was introduced it cut the modules loaded at import from
more than 60 to 11 and the total new modules from more than 500 to 349,
without changing the route count. Those figures describe that change, not
the current tree; the budgets above are what the tests hold today.
