# Single-neuron workspace

Open **Create & explore → Neuron model**, or `/neuron-model`, and sign in.
This laboratory runs a synthetic normalised neuron. It does not measure your
brain, play audio, actuate a device or recommend a personal stimulus.

## Configure and replay

Choose drive frequency, duration, peak drive, membrane time constant, synthetic
noise, step interval and replay seed. The exact whole-number seed is preserved
from 0 through 18446744073709551615. The timestep must not exceed the time
constant and the request must fit 100,000 steps. See the [API bounds](../api/lif.md).

**Run simulation** shows actual spike count, firing rate, mean potential,
executed steps, frequency, duration, timestep, model version and exact seed.
PLV is unavailable below two simulated spikes. Weak/moderate/strong describe
illustrative numerical thresholds, without a physiological or efficacy claim.
Each result keeps its actual controls even if you subsequently edit the form.

**Save settings** explicitly commits all single-run and grid controls to your
account. **Reload saved settings** retrieves that document. **Use defaults**
changes only the local form; **Delete saved settings** removes only your saved
document and clears this workspace's local results. No setting is autosaved.
The existing privacy export and erasure include these saved controls.

## Compare fixed inputs

Set ascending frequency endpoints and 5–50 samples, then choose **Compare
frequencies**. The static curve and readable table show actual model points;
the reported maximum is the first maximal point on that grid, not a recommended
frequency. Equal endpoints are supported.

**Compare five inputs** compares delta 2, theta 6, alpha 10, beta 20 and gamma
40 Hz. Both comparison operations use the declared fixed noiseless model:
tau 20 ms, amplitude 0.5, dt 0.1 ms and seed 0. Duration is one second for each
grid point, two seconds for each band. Your editable single-run controls do not
change these operations, and the displayed ranking has no therapeutic meaning.

## Download and interrupted requests

**Download JSON** saves a private `fluctara.lif.export.v1` artifact containing
actual available results and their control snapshots, versions, units,
timestamps and exact decimal string seeds. It does not publish your file or
upload your project. For API replay, convert only the validated decimal seed
text to raw integer JSON; do not round it through a JavaScript Number.

Requests can be cancelled and failed requests show a retryable state while
retaining the displayed controls. Cancellation cannot undo a save or deletion
that already reached the server; reload settings to confirm the stored state.
Signing out or changing accounts destroys the previous account's workspace
and cancels pending requests. Interface strings follow the existing English
or Slovak language setting. The curve has no animation or autoplay.

Same input and seed replay within the same Python/random runtime; Gaussian
bit identity across Python versions is not promised. See the [numerical
contract](../theory/lif.md) and its source references for the approximation.
Local functionality does not establish production availability.
