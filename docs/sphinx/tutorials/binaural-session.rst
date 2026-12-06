Tutorial: Binaural Beat Session
=================================

This tutorial covers every aspect of generating and customising binaural
beat audio, from basic generation through noise layering and spatial
positioning.

What You'll Learn
------------------

- How binaural beats work (carrier + offset)
- Choosing frequencies for different brainwave bands
- Adding noise layers for comfort
- Mixing a complete session audio file
- Using the CLI and API interchangeably

Brainwave Band Quick Reference
---------------------------------

.. list-table::
   :header-rows: 1

   * - Band
     - Frequency
     - Typical use
   * - Delta
     - 0.5–4 Hz
     - Deep sleep, healing
   * - Theta
     - 4–8 Hz
     - Meditation, creativity
   * - Alpha
     - 8–13 Hz
     - Relaxation, calm focus
   * - Beta
     - 13–30 Hz
     - Active thinking, concentration
   * - Gamma
     - 30–100 Hz
     - Peak cognition, 40 Hz clinical

Part 1 — Basic Binaural Beat
------------------------------

**CLI:**

.. code-block:: bash

   fluctara generate -o alpha_session.wav \
     --carrier 400 --beat 10 --duration 300

This creates a 5-minute alpha session. The left ear hears 400 Hz, the
right ear hears 410 Hz. The brain perceives a 10 Hz beat in the alpha
range.

**API equivalent:**

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/audio/binaural \
     -H "Content-Type: application/json" \
     -d '{
       "carrier_hz": 400.0,
       "beat_hz": 10.0,
       "duration_s": 300.0,
       "amplitude": 0.8
     }' --output alpha_session.wav

**Choosing the carrier frequency:**

- 200–500 Hz: comfortable for most listeners
- Below 200 Hz: the binaural effect weakens because the ear less
  effectively separates low frequencies
- Above 1000 Hz: uncomfortable for extended sessions

Part 2 — Adding Noise
-----------------------

Pure tones are fatiguing. Add a pink noise layer:

.. code-block:: bash

   fluctara generate -o focus_with_noise.wav \
     --carrier 400 --beat 14 \
     --noise pink --noise-amp 0.15 \
     --duration 1200

This creates a 20-minute beta session (14 Hz) with gentle pink noise.
The noise masks environmental sounds and reduces auditory fatigue.

**Noise colour guide:**

.. list-table::
   :header-rows: 1

   * - Colour
     - Character
     - Best for
   * - White
     - Bright, even
     - Tinnitus masking, focus
   * - Pink
     - Warm, natural
     - Relaxation, sleep, default choice
   * - Brown
     - Deep, bassy
     - Deep relaxation, anxiety
   * - Blue
     - Bright, energising
     - Concentration, counteracts drowsiness
   * - Violet
     - Thin, high
     - High-frequency tinnitus masking

Part 3 — Mixed Audio via API
------------------------------

The ``/audio/mix`` endpoint combines up to 32 binaural and isochronic carriers
in one request (unknown fields are refused with HTTP 422). Like every ``POST``
audio generator, it requires a bearer token from your sign-in session
(``Authorization: Bearer ...``, otherwise HTTP 401) and a stable
``Idempotency-Key`` header of 1–128 letters, digits, dots, underscores, colons
or hyphens (otherwise HTTP 428; reusing the same key for changed parameters
returns HTTP 409). Keep tokens outside scripts and version control:

.. code-block:: bash

   export FLUCTARA_TOKEN="<your-api-bearer-token>"
   export MIX_KEY="deep-meditation-theta-001"

   STATUS=$(curl -sS -D mix_headers.txt -o mix_response.bin -w "%{http_code}" \
     -X POST http://localhost:8000/api/v1/audio/mix \
     -H "Authorization: Bearer ${FLUCTARA_TOKEN}" \
     -H "Idempotency-Key: ${MIX_KEY}" \
     -H "Content-Type: application/json" \
     -d '{
       "carriers": [
         {"type": "binaural", "carrier_hz": 300.0, "beat_hz": 6.0, "amplitude": 0.7},
         {"type": "isochronic", "carrier_hz": 180.0, "beat_hz": 6.0, "amplitude": 0.35, "edge_ms": 5.0}
       ],
       "master_amplitude": 0.85,
       "normalisation_mode": "peak_safe",
       "duration_s": 1800
     }')

   if [ "$STATUS" = "200" ]; then
     mv mix_response.bin deep_meditation.wav
   elif [ "$STATUS" = "202" ]; then
     # Queued render: mix_response.bin is a JSON receipt (not WAV audio).
     cat mix_response.bin
   fi

This requests a 30-minute theta mix (6 Hz) combining a binaural carrier and a
soft-edged isochronic pulse with peak-safe headroom.

- **HTTP 200 OK:** the render completed within the wait window
  (``FLUCTARA_AUDIO_RENDER_WAIT_SECONDS``, default 20 s) and
  ``mix_response.bin`` holds the WAV bytes (with ``X-Fluctara-Operation-ID``
  in ``mix_headers.txt``).
- **HTTP 202 Accepted:** longer renders return a JSON operation receipt
  (``operation_id``, ``status``, ``state``, ``queued_ahead``) together with
  ``Location``, ``Retry-After`` and ``X-Fluctara-Operation-ID`` — do not
  rename a ``202`` JSON receipt to ``.wav``. Poll
  ``GET /api/v1/audio/operations/{operation_id}?wait=20`` with the same
  ``Authorization: Bearer ${FLUCTARA_TOKEN}`` header until ``state`` is
  ``completed``, then download the WAV from
  ``GET /api/v1/audio/operations/{operation_id}/result`` (or retry the
  ``POST`` with the same ``Idempotency-Key``, which reconnects without
  consuming another generation unit). See :doc:`../api/audio`.

Part 4 — Isochronic Alternative
---------------------------------

Isochronic tones do not require headphones (the pulsing is monaural):

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/audio/isochronic \
     -H "Content-Type: application/json" \
     -d '{
       "carrier_hz": 340.0,
       "pulse_hz": 40.0,
       "duty_cycle": 0.5,
       "duration_s": 3600,
       "amplitude": 0.8
     }' --output gamma_isochronic.wav

This produces a 1-hour 40 Hz gamma isochronic tone — the same frequency
used in the MIT Alzheimer's research protocol.

Part 5 — Session Design Patterns
----------------------------------

**Relaxation session (20 min):**

.. code-block:: json

   {
     "carrier_hz": 350,
     "beat_hz": 10,
     "noise_type": "pink",
     "noise_amp": 0.15,
     "duration_s": 1200
   }

**Deep focus session (45 min):**

.. code-block:: json

   {
     "carrier_hz": 400,
     "beat_hz": 16,
     "noise_type": "blue",
     "noise_amp": 0.1,
     "duration_s": 2700
   }

**Sleep session (60 min):**

.. code-block:: json

   {
     "carrier_hz": 250,
     "beat_hz": 2,
     "noise_type": "brown",
     "noise_amp": 0.25,
     "duration_s": 3600
   }

**Clinical 40 Hz (60 min, MIT protocol):**

.. code-block:: json

   {
     "carrier_hz": 250,
     "beat_hz": 40,
     "noise_type": "pink",
     "noise_amp": 0.1,
     "duration_s": 3600
   }

Next Steps
-----------

- :doc:`closed-loop` — add real-time biometric feedback
- :doc:`clinical-protocol` — run clinically referenced protocols
- :doc:`../theory/audio-synthesis` — deep dive into synthesis math
