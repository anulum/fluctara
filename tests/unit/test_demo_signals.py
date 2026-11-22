# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Synthetic demonstration signals match the app's former browser generators
"""The server's demonstration generators reproduce the app's browser formulas.

The golden values were printed by the app's own ``simulateRrInterval`` (``src/lib/closedloop.ts``)
and ``evsSamples`` (``src/lib/evs-signal.ts``) under Node 26 at app commit ``c162ae9``, and by its
``pacSignal`` (``src/lib/pac-signal.ts``) at ``6a3a201`` and its ``simulateEegFrame``
(``src/lib/closedloop.ts``) at ``e98b7ae``. The R-R
formula multiplies a sine by 43 758.5453 before taking its fraction, so the last bits of two
``sin`` implementations differ by up to about 1e-9 ms; the bound below allows that and no more.
"""

from __future__ import annotations

import pytest

from fluctara.biometrics.demo_signals import (
    EEG_BACKGROUND,
    coupled_theta_gamma,
    simulated_rr_interval,
    synthetic_eeg,
    synthetic_eeg_frame,
)

APP_RR: tuple[tuple[float, float, float], ...] = (
    (0, 1, 920.9364851019927),
    (0, 2, 1060.0214164878707),
    (0, 7, 1083.570998752839),
    (0, 33, 972.0021610104595),
    (0, 500, 941.2786975502968),
    (0.25, 1, 958.3359213952688),
    (0.25, 2, 1073.5477578547577),
    (0.25, 7, 1034.1465535757748),
    (0.25, 33, 1007.5333162466993),
    (0.25, 500, 955.9590231627227),
    (0.5, 1, 995.7353576885448),
    (0.5, 2, 1087.0740992216445),
    (0.5, 7, 984.7221083987102),
    (0.5, 33, 1043.064471482939),
    (0.5, 500, 970.6393487751485),
    (1, 1, 1070.534230275097),
    (1, 2, 1114.1267819554184),
    (1, 7, 885.8732180445816),
    (1, 33, 1114.1267819554184),
    (1, 500, 1000.0000000000002),
)
APP_EEG_10HZ_FROM_1000 = [
    16.373009352788312,
    17.44397051382593,
    19.128730391127892,
    22.04781551778135,
    25.27974982893543,
    27.153377219894743,
    26.61035816037928,
    24.011906405599827,
]
APP_EEG_6_5HZ_FROM_0 = [
    3.3967146580786842,
    7.971417594865134,
    10.436947425791212,
    11.283457109641867,
]


@pytest.mark.parametrize(("coherence", "t", "expected"), APP_RR)
def test_rr_interval_matches_the_app(coherence: float, t: float, expected: float) -> None:
    """Every sampled coherence and step gives the app's interval."""
    assert simulated_rr_interval(coherence, t) == pytest.approx(expected, abs=1e-6)


def test_coherence_is_clamped_to_its_range() -> None:
    """Coherence below 0 acts as 0 and above 1 as 1."""
    assert simulated_rr_interval(-0.5, 7) == simulated_rr_interval(0.0, 7)
    assert simulated_rr_interval(1.5, 7) == simulated_rr_interval(1.0, 7)


def test_full_coherence_is_the_pure_paced_oscillation() -> None:
    """At coherence 1 the jitter vanishes and the interval stays within 1000 ± 120 ms."""
    values = [simulated_rr_interval(1.0, t) for t in range(1, 101)]
    assert all(880.0 - 1e-9 <= v <= 1120.0 + 1e-9 for v in values)
    assert simulated_rr_interval(1.0, 5) == pytest.approx(1000.0, abs=1e-9)


def test_eeg_matches_the_app() -> None:
    """The EEG trace equals the app's samples for two rhythms and offsets."""
    assert synthetic_eeg(10.0, 256.0, 8, 1000) == pytest.approx(APP_EEG_10HZ_FROM_1000, abs=1e-12)
    assert synthetic_eeg(6.5, 256.0, 4, 0) == pytest.approx(APP_EEG_6_5HZ_FROM_0, abs=1e-12)


def test_eeg_windows_continue_one_waveform() -> None:
    """Two consecutive windows equal one window of twice the length."""
    whole = synthetic_eeg(11.0, 256.0, 16, 40)
    assert synthetic_eeg(11.0, 256.0, 8, 40) + synthetic_eeg(11.0, 256.0, 8, 48) == whole


def test_eeg_amplitude_and_background_scale_their_parts() -> None:
    """Without background the trace is the plain sine; without the rhythm only the background."""
    pure = synthetic_eeg(8.0, 256.0, 32, 0, background_level=0.0)
    assert max(abs(v) for v in pure) <= 25.0 + 1e-9
    floor = synthetic_eeg(8.0, 256.0, 32, 0, amplitude=0.0)
    bound = 8.0 * sum(weight for _hz, weight in EEG_BACKGROUND)
    assert max(abs(v) for v in floor) <= bound + 1e-9
    assert synthetic_eeg(8.0, 256.0, 0, 0) == []


APP_PAC_6_40_C07 = [
    0,
    0.7126370486308533,
    0.9399750912075675,
    0.5689643482408562,
    0.028774046416462973,
    -0.07704555122742263,
]
APP_PAC_5_5_30_C14 = [0, 0.6417961987594283, 1.0479430884079612, 1.0475204095166188]
APP_PAC_7_45_C0 = [0, 0.6175740393580589, 0.7384936191325425, 0.40741724784963335]


def test_coupled_theta_gamma_matches_the_app() -> None:
    """The coupled signal equals the app's samples, including a clamped coupling of 1.4."""
    assert coupled_theta_gamma(6.0, 40.0, 0.7, 256.0, 6) == pytest.approx(
        APP_PAC_6_40_C07, abs=1e-12
    )
    assert coupled_theta_gamma(5.5, 30.0, 1.4, 256.0, 4) == pytest.approx(
        APP_PAC_5_5_30_C14, abs=1e-12
    )
    assert coupled_theta_gamma(7.0, 45.0, 0.0, 256.0, 4) == pytest.approx(
        APP_PAC_7_45_C0, abs=1e-12
    )


def test_coupling_is_clamped_and_zero_coupling_keeps_the_envelope_flat() -> None:
    """Coupling outside 0–1 acts as its nearest bound; at zero the gamma amplitude stays 0.5."""
    assert coupled_theta_gamma(6.0, 40.0, -1.0, 256.0, 32) == coupled_theta_gamma(
        6.0, 40.0, 0.0, 256.0, 32
    )
    assert coupled_theta_gamma(6.0, 40.0, 2.0, 256.0, 32) == coupled_theta_gamma(
        6.0, 40.0, 1.0, 256.0, 32
    )
    assert coupled_theta_gamma(6.0, 40.0, 0.5, 256.0, 0) == []


APP_EEG_FRAME_1_FIRST = [
    0.2878184531047269,
    0.28246526038081415,
    0.2770929490313466,
    0.2717047090621755,
    0.2663037303252945,
    0.26089319953179374,
]
APP_EEG_FRAME_7_LAST = [
    -0.07412283864105967,
    -0.06835351759083748,
    -0.06253181641605476,
    -0.05666054778756887,
    -0.05074257206902258,
    -0.04478079470095724,
]
APP_EEG_FRAME_3_OF_5 = [
    0.09219210613230344,
    0.098075847286142,
    0.10390968089204669,
    0.10969076012863509,
    0.1154162866835059,
]


def test_eeg_frame_matches_the_app() -> None:
    """The closed-loop frame equals the app's samples at its start, its end and a short frame."""
    assert synthetic_eeg_frame(1)[:6] == pytest.approx(APP_EEG_FRAME_1_FIRST, abs=1e-12)
    assert synthetic_eeg_frame(7)[294:] == pytest.approx(APP_EEG_FRAME_7_LAST, abs=1e-12)
    assert synthetic_eeg_frame(3, 5) == pytest.approx(APP_EEG_FRAME_3_OF_5, abs=1e-12)
    assert len(synthetic_eeg_frame(2)) == 300
