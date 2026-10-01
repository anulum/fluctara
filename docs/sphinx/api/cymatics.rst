Cymatics studies
================

The authenticated ``/api/v1/cymatics`` routes return deterministic mathematical and artistic studies under ``model_version: fluctara.cymatics.v2``. They do not measure a plate, solve fluid dispersion, establish health effects, or qualify a display or exported stimulus. Field-pair rendering and delivery eligibility have separate contracts.

Requests and limits
-------------------

+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| Operation                                                 | Input                                                                                                                                                               | Result                                                                                |
+===========================================================+=====================================================================================================================================================================+=======================================================================================+
| ``POST /chladni``                                         | JSON ``m``, ``n`` (1–20), ``frequency`` (0–20000), ``resolution`` (8–256, default 64).                                                                              | Signed square ``data``, modes, annotation, ``nodal_fraction``.                        |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /faraday``                                         | Query ``frequency`` (0–20000, default 80), ``amplitude`` (0–1, default 0.8), ``viscosity`` (0–100, default 0.1), ``resolution`` (8–256, default 128).               | Signed polar ``data`` with actual amplitude and damping.                              |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /lissajous``                                       | JSON positive ``freq_x``, ``freq_y`` ≤20000; ``phase`` in radians within ±1000000; ``n_points`` 2–4096 (default 1000). ``phase_offset`` is an accepted input alias. | Inclusive-turn ``x``/``y`` point arrays; phase applied to x.                          |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /oscilloscope``                                    | JSON ``frequencies``: 1–32 tones; optional equally sized ``amplitudes`` in −1…1; ``duration_ms`` >0 and ≤1000; integer ``sample_rate`` 2–192000.                    | Actual generated samples, sample rate/count, peak and RMS.                            |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /spectrum``                                        | JSON exactly one ``signal`` (2–192000 samples in −32…32) or ``frequencies`` (1–32 tones); integer ``sample_rate`` 2–192000.                                         | Finite relative dB bins up to 20000 Hz, actual peak or null silence, explicit source. |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``GET /scpn/{layer}``                                     | Known layer 1–16; finite bounded ``phase`` annotation.                                                                                                              | Existing static mode mapping; ``phase_applied: false``.                               |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``GET /types``                                            | No generation input.                                                                                                                                                | Existing five pattern identifiers.                                                    |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+

All real values must be finite. Integer body fields reject booleans, strings and fractional values. Unknown JSON fields refuse. Generated tone frequencies must be nonnegative, ≤20000 Hz and strictly below Nyquist (``sample_rate / 2``). The trace must contain at least two samples. Missing spectrum input, mismatched weights and out-of-budget requests return the application’s sanitised HTTP 422 validation response. These limits precede computation and grid allocation.

Numerical meaning
-----------------

Chladni uses inclusive unit x/y axes, rows y and columns x: ``cos(m*pi*x)*cos(n*pi*y) - cos(n*pi*x)*cos(m*pi*y)``. A nonzero field is normalised by its maximum absolute value. Equal modes remain exactly zero, with ``nodal_fraction: 1``. Frequency is retained annotation, not a material resonance.

The Faraday-named artistic study uses inclusive theta rows 0…2π and radius columns 0…1: ``amplitude * J0(2*pi*frequency*10*r/343) * cos(3*theta) * exp(-viscosity*r)``. Viscosity is dimensionless damping. Amplitude is not normalised away; zero amplitude returns an exactly zero field. The fixed radial scale is a model choice, not measured water-wave dispersion.

Lissajous samples t=0…2π inclusively with ``x=sin(freq_x*t+phase)`` and ``y=sin(freq_y*t)``. Frequencies are cycles per parameter turn. A 1:1 ratio with a quarter-turn phase produces a circle; zero phase produces a line.

Trace samples use exact ``t=i/sample_rate``, excluding the duration endpoint; count is ``floor(sample_rate*duration_ms/1000)``. Default tone weights are equal. Generated spectrum examples contain exactly one second of those sample times. Spectra are relative to the maximum magnitude, with a −240 dB floor. Explicit silence has every bin at −240 dB, ``peak_frequency: null`` and ``peak_magnitude_db: -240``; it never acquires an invented tone or noise floor. Sources are ``generated_tones`` or ``supplied_signal``.

Geometry reports ``implementation: rust`` only when the compiled extension advertises the same model version; otherwise it reports ``python-reference``. Trace and spectrum always report ``python-numpy``. Raw geometric output does not change consent, rendering qualification or delivery rights.

WebSocket
---------

``/ws/cymatics`` accepts text JSON objects up to 8 MiB after shared access-cookie or query-token authentication. Actions are ``configure`` and the five generation names above. Configuration defaults to resolution 128 and stays local to the connection. Grid actions may override resolution for one request; this does not change subsequent configuration. A missing oscilloscope frequency list is a declared 10 Hz generated example. Spectrum always requires an explicit source.

.. code:: json

   {"action": "configure", "resolution": 32}

.. code:: json

   {"action": "lissajous", "freq_x": 1.0, "freq_y": 1.0, "phase": 1.5707963267948966, "n_points": 5}

.. code:: json

   {"action": "spectrum", "signal": [0.0, 0.0], "sample_rate": 16}

Malformed/invalid requests return ``{"type":"error","msg":"Invalid cymatics request"}``; unknown actions return ``{"type":"error","msg":"Unknown cymatics action"}``. Refusals preserve the last valid configuration and usable connection. Unexpected kernel faults return the fixed ``Cymatics generation failed`` message and are logged internally. Access expiry closes with 1008 before work and before output; the existing epoch guard independently closes revoked account sessions. CPU work runs off the event loop and native kernels release the GIL.

Compatibility and recovery
--------------------------

Version 2 replaces the historically different native geometry, applies the previously ignored damping/amplitude, puts phase on x, corrects sample times and refuses formerly fabricated/random defaults. Existing route names and response keys remain; provenance and explicit silent-peak semantics are added. Consumers must accept the silent null peak and input refusals. The separate v3 compatibility image family is not implemented or retired by this model correction.

For a source rollback, restore Python contracts/reference/generator, Rust kernels, bindings and transport schemas together, then rebuild the matching native extension. A mismatched version is ineligible for the native path. No database migration is required for these stateless calculations.

Python API
----------

.. autoclass:: fluctara.cymatics.generator.CymaticsGenerator
   :members:

.. automodule:: fluctara.cymatics.contracts
   :members:

.. automodule:: fluctara.cymatics.reference
   :members:

.. automodule:: fluctara.cymatics.signals
   :members:
