Lazy Router Registry
====================

.. module:: fluctara.api.v1.registry
   :synopsis: Deferred-import router registry for FastAPI.

The lazy router registry defines all API routers as :class:`LazyRouter`
descriptors that defer their ``import`` to application startup. This keeps
``import fluctara.server`` cheap (~11 fluctara modules instead of 60+) and
lets CI import-cost tests run in isolation.

LazyRouter
----------

.. class:: LazyRouter(module: str, attr: str = "router")

   Thin descriptor that stores a module path and attribute name.
   The actual ``importlib.import_module`` call happens only when
   :meth:`load` is invoked by ``create_app()``.

   :param module: Dotted Python module path (e.g. ``fluctara.api.v1.auth``).
   :param attr: Name of the router object inside the module. Defaults to
                ``"router"``.

   .. method:: load() -> APIRouter

      Import the module (if not yet imported) and return the router object.
      Subsequent calls return the cached reference.

Router lists
------------

.. data:: ROUTERS
   :type: list[LazyRouter]

   67 REST routers covering all ``/api/v1/`` endpoints.

.. data:: WS_ROUTERS
   :type: list[LazyRouter]

   7 WebSocket routers (``fluctara.ws.*``).

Startup cost
------------

Before the lazy registry, ``import fluctara.server`` pulled in all 60+
route modules and ~500 transitive modules. After:

=============================  ======  =====
Metric                         Before  After
=============================  ======  =====
fluctara modules at import     60+     11
Total new ``sys.modules``      500+    349
``create_app()`` route count   748     748
=============================  ======  =====

The benchmark test suite in ``tests/unit/test_startup.py`` enforces these
budgets via subprocess-isolated import measurement.
