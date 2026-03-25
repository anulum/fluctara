Audio Generation
================

**Module:** ``src/fluctara/api/v1/audio.py``
**Prefix:** ``/api/v1/audio``

The audio API generates binaural beats, isochronic tones, noise layers,
and mixed audio. These endpoints are rate-limited (30 requests per 60 s)
because they are the most compute-intensive in the system.

For the underlying synthesis theory, see :doc:`../theory/audio-synthesis`.

Endpoints
---------

.. list-table::
   :header-rows: 1
   :widths: 10 25 20 45

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/binaural``
     - ``BinauralRequest``
     - Generate a binaural beat audio file. Returns WAV data
       (44.1 kHz stereo). Left channel at carrier frequency, right
       channel at carrier + beat frequency.
   * - POST
     - ``/isochronic``
     - ``IsochronicRequest``
     - Generate an isochronic tone with pulsed amplitude modulation.
       Mono output with raised-cosine edge smoothing.
   * - POST
     - ``/noise``
     - ``NoiseRequest``
     - Generate a noise audio file. Supports white, pink, brown, blue,
       and violet spectra.
   * - POST
     - ``/mix``
     - ``MixRequest``
     - Generate mixed audio combining carrier tone + noise + spatial
       positioning. Returns a single WAV file.

Request Models
--------------

**BinauralRequest:**

.. code-block:: json

   {
     "carrier_hz": 400.0,
     "beat_hz": 10.0,
     "duration_s": 60.0,
     "amplitude": 0.8
   }

**IsochronicRequest:**

.. code-block:: json

   {
     "carrier_hz": 340.0,
     "pulse_hz": 10.0,
     "duty_cycle": 0.5,
     "duration_s": 60.0,
     "amplitude": 0.8
   }

**NoiseRequest:**

.. code-block:: json

   {
     "noise_type": "pink",
     "duration_s": 60.0,
     "amplitude": 0.15
   }

Supported ``noise_type`` values: ``white``, ``pink``, ``brown``,
``blue``, ``violet``.

**MixRequest:**

.. code-block:: json

   {
     "carrier_hz": 400.0,
     "beat_hz": 10.0,
     "noise_type": "pink",
     "noise_amp": 0.15,
     "duration_s": 300.0,
     "amplitude": 0.8
   }
