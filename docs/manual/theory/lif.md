# Normalised LIF numerical model

FLUCTARA's illustrative model follows the integration, threshold and reset
structure described in [Neuronal Dynamics, section 1.3](https://neuronaldynamics.epfl.ch/online/Ch1.S3.html).
Its parameter normalisation, product bounds and sinusoidal input are FLUCTARA
choices. They are not a calibrated membrane circuit or a biological prediction.

## Units and clock

The drift is `dV/dt = (Vrest - V)/tau + I`. Potential uses arbitrary model
units; drive uses model units per millisecond. Tau, timestep and refractory
hold use milliseconds. Frequency uses Hz, requested duration seconds.

For each interval starting at t, input is
`I(t) = amplitude * (1 + sin(2*pi*frequency*t/1000)) / 2`.
At zero frequency in the Python API, this is constant amplitude/2.
The public HTTP frequency minimum remains 0.1 Hz. Zero amplitude is zero
drive; configured diffusion can still create synthetic noise events.

Forward Euler integrates only the active part h of an interval:
`Vnext = V + ((Vrest - V)/tau + I(t))*h`.
Synthetic Gaussian diffusion adds `noise_std * sqrt(h) * Z`, where Z is a
standard normal draw. Threshold detection occurs at the interval end, then
potential resets to Vrest and the refractory hold starts. An interval shorter
than the remaining hold only consumes hold time; a longer interval integrates
its remainder. This discrete model detects at most one event per interval.
It does not locate an exact within-step crossing or integrate further events
after an unobserved crossing.

The final interval ends at the requested duration even when dt does not divide
it. Spike times use interval ends; mean potential averages post-update,
post-reset samples without a separate initial sample. `steps` counts executed
positive intervals. For a subthreshold constant 0.2 drive, tau 10 ms and three
intervals of 1, 1 and 0.5 ms, potentials are 0.2, 0.38 and 0.461 model units.

## Bounds, replay and interpretation

Python configuration admits rest and threshold in −32…32, threshold above
rest, tau 0.1…1000 ms, noise scale 0…1, refractory hold 0…1000 ms and an unsigned
64-bit integer seed. Direct current is bounded to −32…32. All real controls
reject booleans, strings and nonfinite numbers. Simulation accepts frequency
0…100 Hz, positive duration up to 10 s, amplitude 0…1, and positive
dt <= min(tau, 100 ms) within 100000 intervals. Invalid direct simulation or
step input refuses before changing existing model state. HTTP has the narrower
[historical controls](../api/lif.md).

Reset restores potential, hold and seed. Seeded Gaussian replay is limited to
the same runtime, as explained by [Python Random reproducibility](https://docs.python.org/3.12/library/random.html#notes-on-reproducibility).
This uses a private per-neuron Random generator and cannot qualify physical
noise. It is not a cryptographic generator.

For at least two simulated spike times tj in seconds,
`PLV = abs(mean(exp(2*pi*i*frequency*tj)))`. Fewer events retain zero with
explicit insufficient-spikes status. Existing quality thresholds are
PLV > 0.7 strong, > 0.4 moderate, otherwise weak. These are illustrative model
categories, with no confidence interval, human measurement or health effect.
Frequency and brainwave-band rankings only compare this fixed discrete model.
They cannot select an effective treatment or stimulus for a person.

Reducing dt changes discrete trajectories, noise draws and spike quantisation.
The dt <= tau admission bounds Euler's leak multiplier; it is not an accuracy
or convergence certificate. The step budget is a product resource limit,
not a real-time guarantee. The model runs on the same standard-library Python
path whether the optional Rust extension is installed or absent.

`LIFNeuronEntrainment.plan_entrainment` admits and normalises frequency,
duration, amplitude and timestep and computes the bounded interval count
without resetting or advancing the model. Simulation and saved-setting
validation share this admission owner. The additive `seed_decimal` result
metadata preserves the same uint64 seed through JavaScript; it changes no
trajectory or model version. The numerical clock and Gaussian replay remain
subject to the same runtime limitations described above.
