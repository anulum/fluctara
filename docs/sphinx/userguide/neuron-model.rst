Single-neuron workspace
=======================

Open **Create & explore → Neuron model**, or ``/neuron-model``, and sign in.
This laboratory runs a synthetic normalised neuron. It measures no brain
signal, plays no audio, actuates no device and recommends no personal stimulus.

Configure and replay
--------------------

Choose frequency, duration, peak drive, time constant, synthetic noise,
timestep and replay seed. Exact whole-number seeds from 0 through 18446744073709551615
are preserved. dt must not exceed tau, and at most 100000 steps are admitted;
see :doc:`../api/lif`. **Run simulation** shows spike count, firing rate,
mean potential, steps, clock, version and exact seed. PLV is unavailable below
two spikes. Quality categories are illustrative model thresholds. Each result
retains its actual controls despite later form edits.

**Save settings** commits all single-run/grid controls to this account;
**Reload saved settings** retrieves them. **Use defaults** changes only the
local form. **Delete saved settings** removes the saved document and clears
local results. No autosave occurs. Existing privacy export/erasure include
the saved controls.

Compare fixed inputs
--------------------

Choose ascending endpoints and 5–50 samples, then **Compare frequencies**.
A static curve and table show actual points and the first maximum on that
grid, never a personal recommended frequency. Equal endpoints are supported.
**Compare five inputs** uses delta 2, theta 6, alpha 10, beta 20 and gamma 40 Hz. Both use
the fixed noiseless model: tau 20 ms, amplitude 0.5, dt 0.1 ms, seed 0; duration 1 s per
grid point and 2 s per band. Editable single-run controls do not alter these
comparisons. Their ranking has no therapeutic meaning.

Download and interrupted requests
---------------------------------

**Download JSON** saves a private ``fluctara.lif.export.v1`` artifact with
actual available results and their control snapshots, versions, units,
timestamps and exact decimal string seeds. It publishes nothing. API replay
encodes admitted seed digits as raw integer JSON, never a rounded JavaScript
Number or numeric string.

Cancel and retry states retain displayed controls. Cancelling cannot undo a
save/delete already accepted by the server; reload to confirm stored state.
Signing out/account changes destroy the previous workspace and cancel its
requests. Strings follow the existing English/Slovak interface language; the
curve has no animation/autoplay. Same-runtime seeded replay and numerical
limitations are in :doc:`../theory/lif`. Local functionality does not establish
production availability.
