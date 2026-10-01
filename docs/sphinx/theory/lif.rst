Normalised LIF numerical model
==============================

The model follows the integration, threshold and reset structure in
`Neuronal Dynamics, section 1.3 <https://neuronaldynamics.epfl.ch/online/Ch1.S3.html>`_.
FLUCTARA's normalisation, bounds and sinusoidal drive are product choices,
not a calibrated circuit or biological prediction.

Units and clock
---------------

The drift is ``dV/dt = (Vrest - V)/tau + I``. Potential has arbitrary model
units, drive has model units/ms, tau/dt/refractory hold are in ms, frequency
is Hz and requested duration is seconds. Input at each interval start t is
``amplitude*(1+sin(2*pi*frequency*t/1000))/2``. Zero Python frequency gives
constant amplitude/2; HTTP retains a 0.1 Hz minimum. Zero amplitude is actual
zero drive, although configured diffusion can still create noise events.

Forward Euler advances the active part h:
``Vnext = V + ((Vrest-V)/tau + I(t))*h``; diffusion adds
``noise_std*sqrt(h)*Z`` with a standard normal draw Z. Threshold detection
occurs at interval end, followed by reset and refractory hold. A partial hold
consumes only its remaining time and integrates the active remainder. At most
one crossing is detected per interval; an exact within-step crossing and
further events after it are not resolved.

The final interval ends at the requested duration. Spike times use interval
ends, and mean potential averages post-update/post-reset samples without an
extra initial sample. ``steps`` counts positive executed intervals. Constant
drive 0.2, tau 10 ms and intervals 1, 1, 0.5 ms yield 0.2, 0.38 and 0.461
model units in a subthreshold trajectory.

Bounds, replay and interpretation
---------------------------------

Python configuration bounds rest/threshold to −32…32, threshold above rest,
tau 0.1…1000 ms, noise 0…1, refractory 0…1000 ms and an unsigned 64-bit seed.
Direct current is −32…32. Booleans, strings and nonfinite real controls refuse.
Simulation accepts frequency 0…100 Hz, positive duration <=10 s, amplitude
0…1 and positive dt <= min(tau,100 ms) with at most 100000 intervals.
Invalid step/simulation input preserves existing model state.
HTTP uses the narrower :doc:`../api/lif` controls.

Reset restores potential, hold and seed. A private per-neuron Random generator
replays within the same runtime; cross-version Gaussian identity is not promised.
See `Python Random reproducibility <https://docs.python.org/3.12/library/random.html#notes-on-reproducibility>`_.
Synthetic diffusion does not qualify physical noise and is not cryptographic.

For at least two simulated spike times tj in seconds,
``PLV=abs(mean(exp(2*pi*i*frequency*tj)))``. Fewer events yield zero with
insufficient-spikes status. Existing heuristic tiers are PLV >0.7 strong,
>0.4 moderate, otherwise weak. They contain no confidence interval, measured
physiology or health effect. Rankings compare this fixed model and cannot
choose an effective treatment or personal stimulus.

Changing dt changes trajectories, noise draws and event quantisation. dt <= tau
bounds the leak multiplier, not numerical accuracy or convergence. The step
budget is a resource limit, not real-time assurance. Optional Rust extension
presence does not change the standard-library Python calculation.

``LIFNeuronEntrainment.plan_entrainment`` normalises and admits frequency,
duration, amplitude and timestep and computes the bounded interval count
without resetting or advancing state. Simulation and stored-setting validation
share this owner. Additive ``seed_decimal`` metadata preserves the same uint64
seed through JavaScript; it does not change the trajectory or model version.
The clock and Gaussian replay retain the runtime limitations stated above.
