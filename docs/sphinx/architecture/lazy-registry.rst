Lazy Router Registry
====================

The lazy router registry (``src/fluctara/api/v1/registry.py``) defines
all 74 API routers as deferred-import descriptors. This keeps
``import fluctara.server`` cheap — only 11 fluctara modules load at
import time instead of 60+, halving the server's module import cost.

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
------------------

**REST routers (67):**

The ``ROUTERS`` list contains one ``LazyRouter`` per API route module.
Most modules export a single ``router`` object; the CGP module exports
seven named routers (``cgp_router``, ``sw_alerts_router``,
``group_router``, ``edu_router``, ``kb_router``, ``coach_router``,
``cgm_router``).

Full list of registered modules (alphabetical):

``advancedai``, ``analytics``, ``auth``, ``audio``, ``biometrics``,
``cgp`` (×7 routers), ``clinical``, ``clinicalcert``,
``clinicalvalidation``, ``closedloop``, ``collab``, ``community``,
``content``, ``cosmic``, ``crossmodal``, ``cymatics``,
``datacollection``, ``devices``, ``enterprise``, ``entrainment``,
``evs``, ``expansion``, ``federated``, ``fnirs``, ``gamification``,
``globalexp``, ``hardwarev2``, ``hub``, ``i18n``, ``immersive``,
``intelligence``, ``marketplace``, ``membership``, ``mobile``,
``multitenant``, ``notifications``, ``onboarding``, ``orchestrator``,
``personalization``, ``presets``, ``privacy``, ``profileio``,
``protocolgen``, ``protocols``, ``predictive``, ``reporting``,
``research``, ``researchcollab``, ``scpn``, ``sdk``, ``sessions``,
``sleep``, ``spaceweather``, ``ssgf``, ``sync``, ``temporal``,
``therapy``, ``voice``, ``voiceai``, ``webxr``, ``wellnessai``

**WebSocket routers (7):**

The ``WS_ROUTERS`` list contains routers for real-time streaming:

.. list-table::
   :header-rows: 1

   * - Module
     - WebSocket path
   * - ``fluctara.ws.closedloop``
     - ``/ws/closedloop``
   * - ``fluctara.ws.devices``
     - ``/ws/devices``
   * - ``fluctara.ws.entrainment``
     - ``/ws/entrainment``
   * - ``fluctara.ws.evs``
     - ``/ws/evs``
   * - ``fluctara.ws.orchestrator``
     - ``/ws/orchestrator``
   * - ``fluctara.ws.scpn``
     - ``/ws/scpn``
   * - ``fluctara.ws.ssgf``
     - ``/ws/ssgf``

Startup Impact
---------------

Measured via subprocess-isolated import tests
(``tests/unit/test_startup.py``):

.. list-table::
   :header-rows: 1
   :widths: 40 30 30

   * - Metric
     - Before lazy registry
     - After
   * - fluctara modules at import
     - 60+
     - 11
   * - Total new ``sys.modules``
     - 500+
     - 349
   * - ``create_app()`` route count
     - 748
     - 748 (unchanged)
   * - REST routers
     - 67
     - 67 (unchanged)
   * - WebSocket routers
     - 7
     - 7 (unchanged)

The lazy registry preserves full functionality while cutting the
cold-import cost roughly in half. The startup benchmark test suite
enforces these budgets — see ``tests/unit/test_startup.py``.
