.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — overview documentation

Overview — What Fluctara Is and Who It's For
============================================

Most audio-entrainment tools play a fixed frequency from a look-up table and
assume the brain follows. Fluctara takes the opposite approach: it **computes**
the stimulus from a dynamical model, **measures** whether the brain responded,
and **adapts** the protocol to the individual in real time.

The core idea
-------------

Three principles distinguish Fluctara from a frequency-table player:

**Physics-first, not frequency tables.**
   Protocols come from a 16-layer coupled-oscillator model — the
   Self-Consistent Phenomenological Network (SCPN) — integrated with a
   stochastic (Euler–Maruyama) solver, not from hard-coded
   "10 Hz = relaxation" mappings. See :doc:`../theory/scpn`.

**Measured, not assumed.**
   The Entrainment Verification Score (EVS) engine compares how much of the
   recorded EEG spectrum sits at and around the target frequency with a resting
   baseline, so entrainment depth is a number you can track over time. A score
   on its own is not evidence that entrainment occurred or that a session had
   any effect. See :doc:`../theory/evs`.

**Closed-loop, not open-loop.**
   Real-time EEG and heart-rate feedback drives a PID controller that adjusts
   frequency, intensity, and modality — the session responds to the person,
   not a fixed timer. A separate comfort and signal supervisor stops the output
   when heart rate leaves its range, heart-rate variability falls below its
   floor or the sensor signal fails; it makes no medical diagnosis. See
   :doc:`../tutorials/closed-loop`.

How the pieces fit
------------------

.. list-table::
   :widths: 25 75
   :header-rows: 1

   * - Layer
     - Role
   * - **Rust engine** (|metric:rust_crates| crates)
     - All numerically heavy work: audio synthesis, SCPN physics, DSP, EVS
       scoring, closed-loop control, stochastic computing. See
       :doc:`../architecture/rust-crates`.
   * - **Python orchestration**
     - Session management, ORM-backed persistence, device adapters, the
       clinical stack, and the intelligence layer — deferring all maths to
       Rust. See :doc:`../architecture/python-packages`.
   * - **API surface**
     - A versioned FastAPI server: |metric:rest_routers| REST routers
       (|metric:rest_operations| operations) and |metric:ws_routers| WebSocket
       routers (|metric:ws_endpoints| endpoints). See
       :doc:`../api/authentication`.
   * - **Embeddable SDK**
     - ``fluctara.embed`` runs the closed loop in-process — no server, database,
       or hardware required.

You can consume Fluctara three ways: as a **library** (generate audio
in-process), as an **embeddable SDK** (run the regulation loop with no server),
or as a **service** (the full REST/WebSocket backend).

Who it's for
------------

- **Neurotech and digital-health product teams** who need a physics-grounded
  entrainment backend instead of building oscillator maths, DSP, and device
  plumbing from scratch.
- **Researchers** in sleep, attention, autonomic (HRV) regulation, and
  consciousness science who want reproducible, parameterised protocols with
  per-session outcome data and FHIR-ready clinical instruments (PHQ-9, GAD-7,
  ISI).
- **Device and wearable makers** who want a ready adapter layer
  (|metric:device_types| catalogued device types across EEG, HR, fNIRS, and
  metabolic sensors; |metric:device_adapters_unqualified| with an unqualified
  local adapter and none hardware-qualified yet) feeding a closed-loop engine.
- **Application developers** building sleep, focus, meditation, or biofeedback
  products on a documented API rather than a black-box audio file.

What you can build
------------------

.. list-table::
   :widths: 30 70
   :header-rows: 1

   * - Use case
     - How Fluctara supports it
   * - Sleep & circadian apps
     - Delta-band slow-wave induction with closed-loop depth tracking; circadian
       phase alignment; sleep-debt and chronotype models.
   * - Focus & performance
     - Beta/gamma protocols with EVS measuring target-band power in input EEG;
       individualised-alpha-frequency (IAF) relative targeting.
   * - Clinical & translational research
     - Parameterised protocols plus PHQ-9 / GAD-7 / ISI outcome tracking,
       adverse-event capture, FHIR R4 export, dose-response and washout
       modelling.
   * - Closed-loop neurofeedback
     - Live EEG / HRV / fNIRS to PID adaptation of the stimulus, with EVS as the
       feedback signal.
   * - Meditation & wellbeing
     - Theta/alpha protocols with progressive depth curves and
       session-over-session personalisation.
   * - Group & social sessions
     - Multi-participant WebSocket rooms with shared state and cross-worker
       fan-out.

Where it fits
-------------

Fluctara is a **research-grade engine and API**, not a cleared medical device.
Clinical outcome-tracking features (PHQ-9, GAD-7, ISI) are for research data
collection only. It sits in the neurotech / digital-therapeutics /
wellness-audio space as the computational and physiological-feedback layer that
other products build on. Always consult qualified healthcare professionals for
medical decisions.

Next steps
----------

- :doc:`installation` — install the package and (optionally) build the Rust
  extension.
- :doc:`quickstart` — generate your first protocol in a few lines.
- :doc:`first-session` — run an end-to-end session with EVS scoring.

.. |metric:rust_crates| replace:: 20
.. |metric:rest_routers| replace:: 200+
.. |metric:rest_operations| replace:: 2,300+
.. |metric:ws_routers| replace:: 14
.. |metric:ws_endpoints| replace:: 24
.. |metric:device_types| replace:: 39
.. |metric:device_adapters_unqualified| replace:: 17
