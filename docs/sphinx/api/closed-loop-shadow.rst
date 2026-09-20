Closed-loop control admission and shadow qualification
======================================================

The control-admission gate decides whether acquired data may drive a command;
the shadow qualification replays a fixed recording through the real controller
and the real gate and judges it against bounds fixed before the run. Neither
reaches a device, qualifies hardware, or authorizes live output. See the
`closed-loop shadow manual <../../manual/api/closed-loop-shadow.md>`_ for the
admission table, the separation of measurement and command receipts, and the
limits of each measured quantity.

.. automodule:: fluctara.closedloop.trust
   :members:
   :undoc-members:

.. automodule:: fluctara.replay.shadow_qualification
   :members:
   :undoc-members:
