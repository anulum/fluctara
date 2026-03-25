CLI Reference
=============

Fluctara provides a command-line interface for server management, audio
generation, and device calibration. The entry point is the ``fluctara``
command (installed via ``pip install -e .``).

Global Options
--------------

.. code-block:: text

   fluctara --version    Print version and exit
   fluctara --help       Show help message

Commands
--------

serve
^^^^^

Start the FastAPI server with uvicorn:

.. code-block:: bash

   fluctara serve

The server binds to ``0.0.0.0:8000`` by default. Configuration options
are set via environment variables or ``src/fluctara/config.py``.

generate
^^^^^^^^

Generate an audio session and write it to a WAV file:

.. code-block:: bash

   fluctara generate -o SESSION.wav [options]

.. list-table::
   :header-rows: 1
   :widths: 25 15 60

   * - Flag
     - Default
     - Description
   * - ``-o, --output``
     - (required)
     - Output WAV file path
   * - ``-d, --duration``
     - 60
     - Duration in seconds
   * - ``--carrier``
     - 400
     - Carrier frequency in Hz
   * - ``--beat``
     - 10
     - Binaural beat frequency in Hz
   * - ``--noise``
     - (none)
     - Noise type: ``white``, ``pink``, ``brown``, ``blue``, ``violet``
   * - ``--noise-amp``
     - 0.15
     - Noise amplitude (0–1)

**Examples:**

.. code-block:: bash

   # 10 Hz alpha session, 5 minutes
   fluctara generate -o alpha.wav --carrier 400 --beat 10 -d 300

   # 40 Hz gamma with pink noise, 1 hour
   fluctara generate -o gamma.wav --carrier 250 --beat 40 \
     --noise pink --noise-amp 0.1 -d 3600

   # 2 Hz delta for sleep, brown noise, 30 minutes
   fluctara generate -o sleep.wav --carrier 250 --beat 2 \
     --noise brown --noise-amp 0.25 -d 1800

calibrate
^^^^^^^^^

Run EEG baseline calibration:

.. code-block:: bash

   fluctara calibrate [options]

.. list-table::
   :header-rows: 1
   :widths: 25 15 60

   * - Flag
     - Default
     - Description
   * - ``--duration``
     - 10
     - Calibration duration in seconds
   * - ``--sample-rate``
     - 256
     - EEG sample rate in Hz

The calibration records resting-state EEG and computes per-band power
baselines used by the EVS scoring engine.
