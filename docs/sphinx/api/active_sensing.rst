.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Active-Sensing API

Active Sensing
==============

Active sensing is measurement that also emits physical energy. Fluctara
therefore admits it as a composition of an existing intervention IR, device
capability revision, qualification claim, authorization, consent revision,
emission budget, acquisition window, calibration evidence, interference
decision, and stop policy. An active sensor cannot enter the runtime as a
passive ``SignalFrame`` alone.

Wire Contracts
--------------

``fluctara.active-sensing-plan.v1``
   Binds each active intervention channel to one qualified emitter and one
   receiver, including exact calibrations, timing, duty and exposure ceilings.

``fluctara.active-sensing-admission-result.v1``
   Records either accepted binding identities or sorted fail-closed reason
   codes. Accepted and rejected fields are mutually exclusive.

``fluctara.active-sensing-observation.v1``
   Binds an accepted plan to observed delivery events and acquired frame
   digests. Declared delivery is never promoted to measured emission, and
   unavailable telemetry stays unavailable.

Rust owns the shared wire model in ``fluctara-types::active_sensing``. Python
mirrors it in :mod:`fluctara.contracts.active_sensing`. The JSON Schema is
``schemas/fluctara.active-sensing.v1.schema.json`` and the shared cross-runtime
examples are ``tests/fixtures/active_sensing_v1_examples.json``.

Admission Boundary
------------------

:func:`fluctara.active_sensing.admit_active_sensing` is deterministic and has
no device side effects. It requires exact IR and capability revisions, an
authentic current qualification claim for the hardware/software/protocol/site
tuple, current emitter and receiver calibrations, granted permissions, bounded
clock error, emission budgets, acquisition timing, stop-together coupling, and
explicit decisions for every overlapping live channel.

Permission loss, disconnect state, stale qualification, acknowledgement timeout
policy drift, missing cross-talk evidence, or an unsupported emitter rejects
active emission. The v1 capability contract cannot prove that an acquisition
path remains genuinely passive when its emitter is stopped, so
``passive_measurement_only`` fallback is rejected rather than guessed.

Evidence Boundary
-----------------

:func:`fluctara.active_sensing.verify_active_sensing_observation` verifies exact
plan, admission, receipt, delivery-event, frame, stream, digest, and source-time
relationships. It does not claim that commanded energy reached tissue, that an
exposure is safe, that a device is medically qualified, or that a physiological
effect occurred. Those claims require separately governed physical evidence.

Python Reference
----------------

.. automodule:: fluctara.contracts.active_sensing
   :members:
   :undoc-members:

.. automodule:: fluctara.active_sensing
   :members:
   :undoc-members:
