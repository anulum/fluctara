Single-neuron simulation
========================

The authenticated ``/api/v1/lif`` API runs an illustrative model under
``model_version: fluctara.lif.v1``. Its threshold crossings are synthetic;
no brain signal, physical device response, individual effectiveness or
recommended stimulus dose is measured.

Operations and controls
-----------------------

* ``POST /simulate-entrainment`` accepts strict JSON: required finite
  ``entrainment_freq_hz`` 0.1–100; ``duration_s`` 0.1–10 (default 1);
  ``amplitude`` 0–1 (default 0.5); ``tau_mem`` 5–100 ms (default 20);
  ``noise_std`` 0–0.5 (default 0); ``dt_ms`` positive and <= min(tau,100)
  (default 0.1), with at most 100000 intervals; integer ``seed``
  0 through 2**64−1 (default 0).
* ``GET /frequency-response`` accepts ``min_freq`` 0.1–50 Hz (default 1),
  ``max_freq`` 1–100 Hz (default 50) and integer ``steps`` 5–50 (default 10).
  Minimum must not exceed maximum. Endpoints are exact and included.
  Equal endpoints are allowed; the first maximum is returned.
* ``GET /brainwave-entrainment`` compares fixed delta 2, theta 6, alpha 10,
  beta 20 and gamma 40 Hz inputs. Existing ``effectiveness_ranking`` is only
  simulated PLV; ``ranking_basis`` explicitly states its synthetic meaning.

Every response includes ``basis: synthetic_single_neuron_model``,
``physiological_measurement: false``, version and
``implementation: python-standard-library``. Comparisons use amplitude 0.5,
tau 20 ms, dt 0.1 ms, no noise, seed 0; duration is one second per sweep point
and two seconds per band.

Booleans, numeric strings, nonfinite values and extra JSON fields refuse with
the application's sanitised HTTP 422 validation response. Numerical refusals
also return authored 422 text: ``The timestep must not exceed the membrane
time constant`` or ``The simulation exceeds the 100000-step budget``.
A reversed sweep returns ``The maximum frequency must not be below the minimum``.
Validation precedes computation; invalid input never produces a fabricated result.

.. code:: json

   {"entrainment_freq_hz":10.0,"duration_s":0.2,"amplitude":0.5,"noise_std":0.3,"seed":42,"dt_ms":0.1}

The simulation retains firing rate, spike count, PLV, quality, mean potential
and drive frequency, adding seed, duration, dt, actual steps, model version,
implementation and ``plv_status``. Fewer than two spikes return zero PLV with
``insufficient_spikes``, not a finding about someone's response. Timestamps
describe requests and are outside numerical replay.

Compatibility and recovery
--------------------------

Historical routes, numeric keys and imports from ``fluctara.api.v1.lif``
remain. ``fluctara.lif`` owns the standard-library-only numerical model.
No Rust LIF counterpart or native algorithm selection exists; shared EEG phase
metrics are different calculations. Default seed 0 resets with each simulation,
with reproducibility within the same Python/random implementation and version.
Cross-version Gaussian bit identity is not promised.

Complete final partial intervals, interval-end timestamps and refractory
remainders correct historical numeric results; callers may observe changed
values. ``recommendations`` now contains model descriptions rather than advice
to increase stimulus or exposure. See :doc:`../theory/lif` for the approximation.
There is no persistence, migration or device actuation. A rollback restores
numerical source, routes, tests and documentation together.

Python API
----------

.. automodule:: fluctara.lif
   :members:
