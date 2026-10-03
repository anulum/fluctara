.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Native entrainment contracts

Native entrainment contracts
============================

Build the reference
-------------------

The standard-library-only fluctara-entrainment crate owns nominal frequency labels, six catalogue protocols and caller-driven phase progression. It enforces deny(missing_docs) for its entire public library. It has no runtime dependency on fluctara-types, fluctara-signal, EVS or an audio renderer. Rustdoc describes each public field, variant and method. Build and exercise this crate from fluctara-rs with the following commands.

.. code-block:: sh

   cargo doc -p fluctara-entrainment --no-deps
   cargo test -p fluctara-entrainment
   cargo clippy -p fluctara-entrainment --all-targets -- -D warnings

Targets and classification
--------------------------

FrequencyTarget stores a declared band, exact_hz and carrier_hz verbatim. The label is independent of numeric classification; constructors perform no range, finiteness or band-agreement validation. from_band uses the nominal midpoint and a 200 Hz carrier. range_hz returns descriptive endpoints; classification uses the separate intervals below. Out-of-range inputs, NaN and either infinity return None. The nominal 12–15 Hz SMR range overlaps alpha, but alpha wins below 13 Hz.

.. list-table::
   :header-rows: 1

   * - Band
     - Nominal range (Hz)
     - Classified interval (Hz)
   * - Delta
     - 0.5–4
     - [0.5,4)
   * - Theta
     - 4–8
     - [4,8)
   * - Alpha
     - 8–13
     - [8,13)
   * - SMR
     - 12–15
     - [13,15)
   * - Beta
     - 15–30
     - [15,30)
   * - Gamma
     - 30–100
     - [30,100]


Phase transitions
-----------------

ProtocolPhase::new stores the caller's segment data, volume 0.7 and Linear. PhaseKind labels do not change runner behaviour. Each protocol supplies one transition_time_s in seconds. At nonpositive transition time, or elapsed time at/after that duration, transition_factor returns one before evaluating any curve. Otherwise elapsed/time is clamped to [0,1]. Instant returns one; Linear returns the fraction; Stepped rounds down to equally spaced steps and treats zero steps as one. Sigmoid returns 1/(1+exp(-steepness*(t-0.5))). It is not endpoint-normalised: the start is not forced to zero and the final forced factor can jump. Zero steepness stays at 0.5 before the endpoint; negative steepness reverses the interior curve. No finite-value validation is performed. Only beat/carrier frequency is interpolated; volume switches directly to the selected phase's value.

Catalogue
---------

all_protocols allocates fresh protocol vectors in the order shown. Frequencies are beat targets in Hz; each preset keeps a constant carrier. All segments use volume 0.7 and Linear except morning_energy's final gamma segment, which uses volume 0.5 and four steps. creative_flow declares the 8 Hz segment Theta, while from_frequency classifies exactly 8 Hz as Alpha. ProtocolCategory::Healing is a reserved descriptive label with no shipped preset. Catalogue names describe intent and do not establish efficacy, observed physiological state or clinical qualification.

.. list-table::
   :header-rows: 1

   * - ID
     - Phases
     - Total (s)
     - Transition (s)
     - Beat targets (Hz)
     - Carrier (Hz)
   * - deep_sleep
     - 4
     - 1680
     - 15
     - 10 → 6 → 2 → 1
     - 136.1
   * - deep_focus
     - 4
     - 1530
     - 10
     - 6 → 14 → 18 → 10
     - 200
   * - zen_meditation
     - 4
     - 1200
     - 20
     - 10 → 7 → 5.5 → 10
     - 136.1
   * - instant_calm
     - 3
     - 600
     - 10
     - 10 → 8.5 → 11
     - 174
   * - morning_energy
     - 4
     - 840
     - 8
     - 7 → 12 → 20 → 40
     - 200
   * - creative_flow
     - 4
     - 1080
     - 12
     - 10 → 8 → 6 → 10
     - 200


State and caller obligations
----------------------------

ProtocolRunner owns a Protocol, state, phase index and timers. It reads no clock and renders no audio. Supply at least one phase, finite positive phase durations, finite targets/transition values and gain appropriate for the downstream renderer. These preconditions are not checked by constructors or public fields. total_duration_s performs ordinary floating-point summation; empty is zero, and invalid/nonfinite durations are not rejected.

Only Running accepts tick(dt_s). The caller must supply a finite nonnegative delta; zero is accepted. A negative delta moves timers backward. A large tick can consume multiple phases, including the whole sequence. session_elapsed_s retains the full accepted delta, and phase_elapsed_s retains residual overshoot after completion. progress_fraction is elapsed/total clamped to [0,1], or zero for a nonpositive total; it does not validate nonfinite inputs.

start acts only from Idle, pause only from Running, and resume only from Paused. stop always resets to Idle with zero timers/index and retains the protocol. start does not restart Completed or resume Paused. Idle snapshots, names and targets return None. For a nonempty sequence, Completed selects the last phase for these lookups, while current_phase_index returns the raw cursor equal to phase count. An empty sequence can be constructed, but snapshot/current_phase_name/current_target panic outside Idle.

Completed snapshots
-------------------

A snapshot contains phase_index, beat_hz, carrier_hz, volume, phase_elapsed_s, phase_remaining_s and session_elapsed_s. Frequencies interpolate from the previous target; the first phase uses its own target. current_target returns the declared un-interpolated target instead.

Completed snapshots clamp index to the last phase but use residual phase time. At exactly 600 seconds for instant_calm, the raw cursor is 3, snapshot index is 2, phase_elapsed_s is zero, phase_remaining_s is 120 and beat_hz is 8.5; current_target is the final 11 Hz target. Thus a completed snapshot is not a final rendered frame or a device-delivery receipt. Check RunnerState for completion; do not infer completion from the snapshot's remaining time or frequency.

Python and HTTP boundaries
--------------------------

The PyO3 RustProtocolRunner selects an existing catalogue ID and rejects unknown IDs. The Python facade requires that compiled extension and has no alternative numerical implementation. It delegates tick and state methods to Rust without adding low-level input validation.

The HTTP API adds its own request bounds and authenticated per-account session namespace. Tick requests require dt_s > 0 and <= 3600; classify requests allow 0–200 Hz but native classification can still return null outside 0.5–100 Hz. These request bounds are not the Rust constructor contract. Starting the same session/protocol reuses its runner; start remains a no-op in Paused or Completed. Changing protocol creates a new runner. HTTP stop removes the session, whereas Rust stop retains its protocol. Pause changes catalogue state, without establishing what an external audio device does.

See :doc:`../api/entrainment` and :doc:`audio-contracts` for their separate boundaries.
