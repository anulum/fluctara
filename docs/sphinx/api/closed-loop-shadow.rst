.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Closed-loop control admission and shadow qualification

Closed-loop control admission and shadow qualification
======================================================

The control-admission gate decides whether acquired data may drive a command;
the shadow qualification replays a fixed recording through the real controller
and the real gate and judges it against bounds fixed before the run. Neither
reaches a device, qualifies hardware, or authorizes live output. See the
`closed-loop shadow manual <../../manual/api/closed-loop-shadow/>`_ for the
admission table, the separation of measurement and command receipts, and the
limits of each measured quantity.

.. automodule:: fluctara.closedloop.trust
   :members:
   :undoc-members:

.. automodule:: fluctara.replay.shadow_qualification
   :members:
   :undoc-members:
