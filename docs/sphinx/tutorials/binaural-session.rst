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

The ``/audio/mix`` endpoint combines carrier, noise, and spatial
positioning in one request:

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/audio/mix \
     -H "Content-Type: application/json" \
     -d '{
       "carrier_hz": 300.0,
       "beat_hz": 6.0,
       "noise_type": "brown",
       "noise_amp": 0.2,
       "duration_s": 1800,
       "amplitude": 0.7
     }' --output deep_meditation.wav

This produces a 30-minute theta session (6 Hz) with brown noise — ideal
for deep meditation.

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
