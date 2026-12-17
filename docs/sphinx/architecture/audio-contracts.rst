..
   SPDX-License-Identifier: AGPL-3.0-or-later
   Commercial license available
   © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
   © Code 2020–2026 Miroslav Šotek. All rights reserved.
   ORCID: 0009-0009-3560-0851
   Contact: www.anulum.li | protoscience@anulum.li
   Fluctara — Native audio contracts

Native audio contracts
======================

``fluctara-audio`` owns deterministic synthesis, ambient rendering,
signal-quality observations and decorative mappings. Rustdoc describes every
public field, variant and function, including units, caller obligations and
failure behaviour. The entire crate enforces ``deny(missing_docs)``.

Build the reference and exercise the API
----------------------------------------

From the backend checkout:

.. code:: sh

   cd fluctara-rs
   cargo doc -p fluctara-audio --no-deps
   cargo test -p fluctara-audio
   cargo test -p fluctara-audio --no-default-features

Open ``target/doc/fluctara_audio/index.html``. The default ``native`` feature
enables ONNX-backed ``generative`` and parallel ``cymatics``. Both modules are
absent without that feature; the remaining audio API is available. The
WebAssembly bridge selects ``default-features = false`` and exposes a subset of
the generators. Reference generation does not publish the output.

Select the surface and retain its limits
----------------------------------------

+---------------------------------------+---------------------------------------+
| Modules                               | Responsibility and caller boundary    |
+=======================================+=======================================+
| ``binaural``, ``isochronic``, ``lib`` | Fixed-clock sine generators, chirps,  |
|                                       | pulse envelopes and interpolation     |
|                                       | table; low-level frequency and        |
|                                       | amplitude ranges require caller       |
|                                       | validation.                           |
+---------------------------------------+---------------------------------------+
| ``chaos``                             | Fixed-step RK4 attractors with        |
|                                       | symmetry-breaking in-basin defaults,  |
|                                       | per-attractor ``dt`` stability        |
|                                       | ceilings (fail-closed refusal above   |
|                                       | ceiling) and a ``1e6`` runtime        |
|                                       | finite/bound backstop; integration    |
|                                       | time is dimensionless and state       |
|                                       | persists.                             |
+---------------------------------------+---------------------------------------+
| ``noise``                             | Seeded streams with persistent        |
|                                       | random/filter state, rate-scaled Paul |
|                                       | Kellet pink poles and a 16 Hz leaky   |
|                                       | high-pass brown integrator; pink      |
|                                       | noise has no strict peak cap.         |
+---------------------------------------+---------------------------------------+
| ``mixer``                             | Stereo session mixing and separately  |
|                                       | labelled carrier stems; master        |
|                                       | amplitude is a multiplier, not a peak |
|                                       | limiter.                              |
+---------------------------------------+---------------------------------------+
| ``spatial``                           | Analytic azimuth gains and integer    |
|                                       | delays; elevation is retained but     |
|                                       | unused.                               |
+---------------------------------------+---------------------------------------+
| ``soundscape``,                       | Procedural ambience, versioned        |
| ``soundscape_library``                | assets, environmental routing and     |
|                                       | integrity observations; declarations  |
|                                       | and admitted output remain distinct.  |
+---------------------------------------+---------------------------------------+
| ``grain_library``, ``granular``       | Parsed, hash-checked recorded         |
|                                       | material and rendering on an absolute |
|                                       | grain lattice; expected incoherent    |
|                                       | power is not a peak guarantee.        |
+---------------------------------------+---------------------------------------+
| ``quality``, ``ebu``, ``fingerprint`` | Objective observations, gain-only     |
|                                       | plans, bounded loudness measurement   |
|                                       | and perceptual signatures;            |
|                                       | observations do not confer release    |
|                                       | approval.                             |
+---------------------------------------+---------------------------------------+
| ``sonification``                      | Bounded phase-continuous sinusoidal   |
|                                       | representation of declared control    |
|                                       | points.                               |
+---------------------------------------+---------------------------------------+
| ``generative``, ``cymatics``          | Native-only ONNX adapter and          |
|                                       | mathematical visual studies; model    |
|                                       | inference and decorative fields do    |
|                                       | not measure biological effects.       |
+---------------------------------------+---------------------------------------+
| ``somatic``, ``sacred_geometry``,     | Sample-domain patterns, geometry and  |
| ``webxr``                             | node descriptions; they do not drive  |
|                                       | or qualify physical devices.          |
+---------------------------------------+---------------------------------------+
| ``tactile_profiles``                  | Primary-source vibroacoustic          |
|                                       | transducer calibration profiles, ISO  |
|                                       | 2631-1 (``W_k``/``W_d``) and ISO      |
|                                       | 5349-1 (``W_h``) vibration-dose       |
|                                       | tracking with monotonic tapering, and |
|                                       | Shokz air+bone phase routing strictly |
|                                       | inside ``[25, 80] Hz`` and            |
|                                       | ``<= -12 dBFS`` before a single       |
|                                       | physiological-safety scale point;     |
|                                       | unpublished vendor figures remain     |
|                                       | explicitly ``Unknown`` and            |
|                                       | uncalibrated dose readouts carry a    |
|                                       | digital-proxy authority label. The    |
|                                       | worklet engine runs the same tracker  |
|                                       | as the tactile stem's sample-accurate |
|                                       | dose limiter (``tactile_dose_*``): it |
|                                       | counts each sample before the taper   |
|                                       | and silences output at the exposure   |
|                                       | limit value.                          |
+---------------------------------------+---------------------------------------+

Buffers, clocks and continuation
--------------------------------

Native PCM is planar: one ``Vec<f32>`` per channel, with equal frame counts
where the enclosing API requires them. A frame advances every channel once.
Sample rates count frames per second, frequencies are hertz, phase offsets are
radians and sample amplitudes are dimensionless linear multipliers.

``BinauralGenerator::generate_into`` **adds** to left and right slices. Clear
both before a fresh render. ``IsochronicGenerator::generate_into`` **replaces**
its mono slice; ``generate_add_into`` accumulates instead. Debug assertions and
release behaviour differ for malformed buffers, so callers must satisfy the
documented length obligations. The allocating ``generate`` methods create fresh
buffers.

Oscillator calls do not maintain a session clock.
``MultiCarrierMixer::generate_range`` uses absolute half-open frame intervals
within the complete session, preserving whole-session fades and phase. Arbitrary
adjacent ranges reproduce that session. Chaos continuation additionally requires
the retained engine state already to correspond to the requested start. Each
attractor starts inside its chaotic basin from a symmetry-breaking default
(``lorenz``/``rossler``/``chen``: ``(1, 1, 1)``, ``sprott``:
``(0.63, 0.47, -0.54)``, ``chua``: ``(0.7, 0, 0)``, ``halvorsen``:
``(-1.48, -1.51, 2.04)``, ``thomas``: ``(1.1, 1.1, -0.01)``, ``aizawa``:
``(0.1, 0, 0)``) and enforces a documented maximum stable RK4 step
(``lorenz``: ``0.05``, ``rossler``: ``0.10``, ``chen``: ``0.025``,
``sprott``: ``0.20``, ``chua``: ``0.25``, ``halvorsen``: ``0.08``,
``thomas``: ``0.25``, ``aizawa``: ``0.25``) plus a ``1e6`` runtime finite/bound
backstop shared across the Rust kernel and Python floor. Steps above the ceiling
or diverging trajectories are refused fail-closed (``ChaosDivergence`` / HTTP
422), and ``generate_modulation`` guards non-finite trajectories to finite zeros.
Normalising an attractor separately per block can change its scale; combine raw
projections before one normalisation.

Noise retains its RNG and colour-specific filters between calls; resetting
replays construction. The spatial processor retains no convolution history. Its
delays insert leading zeros and discard the corresponding tail, while a delay at
least as long as the input is omitted. It uses analytic cues rather than a
measured HRTF dataset.

The PyO3 bridge exposes native generators to Python. ``AudioSynthesizer``
returns separate left/right NumPy arrays. The WASM binaural wrapper explicitly
interleaves them as ``L, R, L, R, ...`` in a ``Float32Array``; its isochronic
wrapper returns mono, and both retain their oscillator and pulse phases across
consecutive block calls until ``reset()``. Browser scheduling and device clocks
belong to the host.

Gain, validation and admitted output
------------------------------------

Stereo mixing applies carrier-count scaling (``MixNormalisationMode::Rms``,
default ``1/√N`` for byte-identical compatibility — which can exceed full scale
``±1.0`` when ``N > 1`` carriers align coherently — or opt-in
``MixNormalisationMode::PeakSafe``, scaling by
``1 / max(Σ(|amplitude_i| × gain_i), 1.0)`` so ``|sample| <= master_amplitude``),
optional fixed-table relative loudness gains and whole-session ramps. The
relative gains are at most unity, and under default ``Rms`` mode changed
cancellation can change the summed peak; neither mode is a listener/device
calibration. Isochronic raised-cosine edges accept raw ``edge_samples``
(default ``220``, ~5.0 ms at 44.1 kHz) or opt-in sample-rate-scaled ``edge_ms``
(``0–100 ms`` via ``IsochronicGenerator::edge_samples_from_ms`` /
``CarrierConfig::with_edge_ms``). Multichannel stems omit stereo mixing gains
and ramps. Node labels do not establish channel routing to hardware.

Some low-level APIs return raw samples and have no allocation cap. Supply finite
parameters, sensible durations and valid frequencies before calling them.
``SomaticEngine::map_to_nodes`` requires a non-empty frequency list.
Recorded-grain extent arithmetic also assumes representable clip lengths;
parsing, payload verification and rendering are distinct responsibilities.

Bounded environmental mixing checks a carrier-first route table, exact planar
shape, source identities, frame budget and explicit integrity probes. Invalid
requests return an error. A well-formed request can return a receipt with
``receipt.passed == false``; rejected mixed PCM and source stems are withheld.
Inspect the receipt before using its output. Interval observations require
previously validated probe/capture metadata and are not a substitute for mix
admission.

A procedural asset build binds an active catalogue source/version, seed, clock,
frame count, provenance and observations. A withdrawn catalogue version is
refused. The environmental generator’s ``PROCEDURAL_SOURCE_VERSION`` is a
separate algorithm identifier and is not the catalogue’s ``1.0.0`` asset
version. Codec labels describe intended format; these constructors do not encode
files.

Observations, absence and integrity
-----------------------------------

Quality analysis can successfully return a report whose thresholds failed. Check
``passed`` as well as ``Result``. Optional observations remain absent when
unavailable: exact codec equality produces no finite SNR value, short/silent
material may have no gated loudness, and unsupported implicit loudness layouts
cannot become a valid observation. The EBU meter accepts 44.1 kHz and 48 kHz
with four-times oversampled true peak and bilinearly pre-warped K-weighting;
official EBU Loudness Test Set v5.0 reference vectors apply at 48 kHz, and other
rate-profile metadata does not extend that vector evidence.

A gain-only mastering plan chooses the smaller of loudness and true-peak
headroom. Applying a plan multiplies samples by its linear gain and rejects
non-finite or over-full-scale results; it does not verify plan metadata, report
identity or provenance. Empty and ragged inputs retain their shape. The caller
must connect and approve that decision explicitly.

Keep digest domains distinct:

+---------------------------------------+---------------------------------------+
| Identity                              | Bytes or canonical representation     |
+=======================================+=======================================+
| Quality PCM / sonification PCM        | Frame-major channel-interleaved       |
|                                       | little-endian ``f32`` bytes.          |
+---------------------------------------+---------------------------------------+
| Procedural source PCM                 | Frame-count prefix followed by mono   |
|                                       | little-endian ``f32`` bit patterns.   |
+---------------------------------------+---------------------------------------+
| Environmental multichannel stems      | Channel-count and per-channel         |
|                                       | frame-count prefixes, followed by     |
|                                       | channel-major little-endian ``f32``   |
|                                       | bit patterns.                         |
+---------------------------------------+---------------------------------------+
| Quality receipt                       | Canonical report representation with  |
|                                       | floating values rounded to nine       |
|                                       | decimal places.                       |
+---------------------------------------+---------------------------------------+
| Perceptual fingerprint                | 32 anchor pairs of dominant-band      |
|                                       | indexes, encoded as 128 lowercase     |
|                                       | hexadecimal characters.               |
+---------------------------------------+---------------------------------------+

Receipt verification checks canonical self-consistency rather than issuer trust
or possession of the original PCM. Rounded report identities can coincide for
small numeric changes, and a caller can recompute an unsigned digest. A
perceptual fingerprint is a similarity descriptor rather than an authenticity
hash. Retain the exact backend, algorithm version, frame shape and relevant
source bytes for comparisons.

Geometry, haptic patterns, visual frequency caps, node names and signal metrics
carry their documented mathematical or declarative meaning. None establishes
physical delivery, exposure limits, clinical effects or a qualified device.

See :doc:`../theory/audio-synthesis`, :doc:`../api/cosmic-sonification`, :doc:`rust-crates` and :doc:`native-documentation`.
