# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Honest Coherence Audit Harness
"""Exercise the coherence-audit harness with an injected auditor — no external extra.

The scpn-phase-orchestrator adapter is covered separately (importorskip) in
``test_replay_coherence_spo.py``; here a fake auditor drives every windowing,
surrogate-generation, aggregation and error path deterministically.
"""

from __future__ import annotations

import math
import sys
import types
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from fluctara.replay import coherence
from fluctara.replay.annotations import Annotation
from fluctara.replay.coherence import validate_coherence
from fluctara.replay.edf import EdfReader
from tests.unit._edf_fixture import write_edf

_FS = 100
_EPOCH_S = 0.5
_WINDOW_S = 2.0


class _FakeAuditor:
    """Records calls and returns scripted coherence R / p so branches are exercised."""

    def __init__(self, *, r_value: float = 0.8, p_value: float = 0.01) -> None:
        self.r_value = r_value
        self.p_value = p_value
        self.kuramoto_calls = 0
        self.pvalue_calls = 0
        self.last_weights: np.ndarray | None = None

    def kuramoto_r(
        self,
        phases: np.ndarray,
        weights: np.ndarray,
        *,
        epoch_seconds: float,
        fs: float,
    ) -> np.ndarray:
        """Record the call and return the scripted per-epoch order parameter."""
        self.kuramoto_calls += 1
        self.last_weights = weights
        return np.full(weights.shape[1], self.r_value, dtype=np.float64)

    def surrogate_pvalue(self, observed: float, surrogates: Sequence[float]) -> float:
        """Record the call and return the scripted surrogate rank p-value."""
        self.pvalue_calls += 1
        return self.p_value


def _edf(path: Path, n_channels: int = 2, *, samples_per_record: list[int] | None = None) -> Path:
    """Write a synthetic multi-channel sinusoidal EDF recording at ``path``."""
    n_records = 4
    spr = samples_per_record or [_FS] * n_channels
    time = np.arange(spr[0] * n_records) / _FS
    channels = [
        30.0 * np.sin(2 * np.pi * 10.0 * time[: spr[c] * n_records] + 0.3 * c)
        for c in range(n_channels)
    ]
    return write_edf(path, channels, spr, n_records)


def test_report_shape_and_above_chance(tmp_path: Path) -> None:
    """Coherence validation populates window metrics, counts, and above-chance flags."""
    path = _edf(tmp_path / "eeg.edf")
    auditor = _FakeAuditor(r_value=0.8, p_value=0.01)
    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=4,
            auditor=auditor,
        )
    assert report.n_channels == 2
    assert math.isclose(report.epoch_seconds, _EPOCH_S)
    assert report.n_surrogates == 4
    assert len(report.windows) == 1
    window = report.windows[0]
    assert window.label == "W"
    assert window.n_epochs == int(_WINDOW_S / _EPOCH_S)
    assert math.isclose(window.coherence_r, 0.8)
    assert window.above_chance is True
    assert report.n_above_chance == 1
    assert report.all_finite is True
    assert report.within_bounds is True
    # one observed + n_surrogates null evaluations
    assert auditor.kuramoto_calls == 5
    assert auditor.pvalue_calls == 1


def test_at_chance_when_p_exceeds_alpha(tmp_path: Path) -> None:
    """Windows whose surrogate p-value exceeds ``alpha`` are marked not above chance."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "N2")],
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=3,
            alpha=0.05,
            auditor=_FakeAuditor(r_value=0.4, p_value=0.5),
        )
    assert report.windows[0].above_chance is False
    assert report.n_above_chance == 0


def test_channel_weights_broadcast_to_auditor(tmp_path: Path) -> None:
    """Per-channel weights broadcast across every epoch column passed to the auditor."""
    path = _edf(tmp_path / "eeg.edf")
    auditor = _FakeAuditor()
    with EdfReader(path) as reader:
        validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=1,
            channel_weights=(0.9, 0.1),
            auditor=auditor,
        )
    assert auditor.last_weights is not None
    # Per-channel weights broadcast across every epoch column.
    n_epochs = int(_WINDOW_S / _EPOCH_S)
    assert auditor.last_weights.shape == (2, n_epochs)
    assert np.allclose(auditor.last_weights[:, 0], [0.9, 0.1])
    assert np.allclose(auditor.last_weights[0, :], 0.9)


def test_channel_weights_length_must_match(tmp_path: Path) -> None:
    """Mismatched ``channel_weights`` length raises ``ValueError``."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader, pytest.raises(ValueError, match="one weight per channel"):
        validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            channel_weights=(1.0,),
            auditor=_FakeAuditor(),
        )


def test_default_channels_take_first_two(tmp_path: Path) -> None:
    """Omitting ``channels`` selects the first two signals of the recording."""
    path = _edf(tmp_path / "eeg3.edf", n_channels=3)
    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=2,
            auditor=_FakeAuditor(),
        )
    assert report.n_channels == 2


def test_requires_two_channels(tmp_path: Path) -> None:
    """Selecting fewer than two channels fails with ``ValueError``."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader, pytest.raises(ValueError, match="at least two channels"):
        validate_coherence(reader, [Annotation(0.0, _WINDOW_S, "W")], channels=(0,))


def test_channels_must_share_sample_rate(tmp_path: Path) -> None:
    """Channels sampled at differing rates fail with ``ValueError``."""
    path = _edf(tmp_path / "mixed.edf", samples_per_record=[_FS, _FS // 2])
    with EdfReader(path) as reader, pytest.raises(ValueError, match="share one sample rate"):
        validate_coherence(
            reader, [Annotation(0.0, _WINDOW_S, "W")], channels=(0, 1), auditor=_FakeAuditor()
        )


def test_epoch_shorter_than_a_sample(tmp_path: Path) -> None:
    """An epoch shorter than one sample period fails with ``ValueError``."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader, pytest.raises(ValueError, match="shorter than one sample"):
        validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            epoch_seconds=0.0,
            auditor=_FakeAuditor(),
        )


def test_no_window_long_enough(tmp_path: Path) -> None:
    """When no annotation spans at least one epoch, validation raises ``ValueError``."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader, pytest.raises(ValueError, match="no window long enough"):
        validate_coherence(
            reader,
            [Annotation(0.0, 0.2, "W")],  # 0.2 s < one 0.5 s epoch
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            auditor=_FakeAuditor(),
        )


def test_short_window_skipped_but_others_scored(tmp_path: Path) -> None:
    """Sub-epoch annotations are skipped while longer windows remain scored."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, 0.2, "too-short"), Annotation(1.0, _WINDOW_S, "W")],
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=2,
            auditor=_FakeAuditor(),
        )
    assert [w.label for w in report.windows] == ["W"]


def test_requires_extra_when_no_auditor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing validation extra fails closed, and present extra wires the default adapter."""
    monkeypatch.setattr(coherence, "_HAS_SPO", False)
    path = _edf(tmp_path / "eeg.edf")
    with (
        EdfReader(path) as reader,
        pytest.raises(RuntimeError, match="scpn-phase-orchestrator validation extra"),
    ):
        validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            epoch_seconds=_EPOCH_S,
        )

    spo_pkg = types.ModuleType("scpn_phase_orchestrator")
    monitor_mod = types.ModuleType("scpn_phase_orchestrator.monitor")
    eval_mod = types.ModuleType("scpn_phase_orchestrator.evaluation")

    def _compute_weighted_kuramoto_r(
        phases: np.ndarray,
        weights: np.ndarray,
        *,
        epoch_seconds: float,
        fs: float,
    ) -> list[float]:
        assert phases.flags["C_CONTIGUOUS"]
        assert weights.flags["C_CONTIGUOUS"]
        assert epoch_seconds > 0.0 and fs > 0.0
        epochs = np.split(phases, weights.shape[1], axis=1)
        return [
            float(
                np.abs(np.sum(weights[:, idx] * np.exp(1j * np.mean(epoch, axis=1))))
                / np.sum(weights[:, idx])
            )
            for idx, epoch in enumerate(epochs)
        ]

    def _surrogate_rank_pvalue(observed: float, surrogates: list[float]) -> float:
        exceeding = sum(1 for sample in surrogates if sample >= observed)
        return (1.0 + exceeding) / (len(surrogates) + 1.0)

    monkeypatch.setattr(
        monitor_mod, "compute_weighted_kuramoto_r", _compute_weighted_kuramoto_r, raising=False
    )
    monkeypatch.setattr(eval_mod, "surrogate_rank_pvalue", _surrogate_rank_pvalue, raising=False)
    monkeypatch.setattr(spo_pkg, "monitor", monitor_mod, raising=False)
    monkeypatch.setattr(spo_pkg, "evaluation", eval_mod, raising=False)
    monkeypatch.setitem(sys.modules, "scpn_phase_orchestrator", spo_pkg)
    monkeypatch.setitem(sys.modules, "scpn_phase_orchestrator.monitor", monitor_mod)
    monkeypatch.setitem(sys.modules, "scpn_phase_orchestrator.evaluation", eval_mod)
    monkeypatch.setattr(coherence, "_HAS_SPO", True)

    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=4,
        )
    assert report.all_finite is True
    assert report.within_bounds is True
    assert 0.0 < report.windows[0].coherence_r <= 1.0
    assert 0.0 < report.windows[0].surrogate_p <= 1.0


def test_out_of_bounds_r_flags_within_bounds_false(tmp_path: Path) -> None:
    """Order parameters outside ``[0, 1]`` set ``within_bounds`` to ``False``."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=2,
            auditor=_FakeAuditor(r_value=2.0, p_value=0.01),  # R > 1
        )
    assert report.all_finite is True
    assert report.within_bounds is False


def test_non_finite_r_flags_all_finite_false(tmp_path: Path) -> None:
    """Non-finite order parameters set both ``all_finite`` and ``within_bounds`` to ``False``."""
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, _WINDOW_S, "W")],
            channels=(0, 1),
            window_seconds=_WINDOW_S,
            epoch_seconds=_EPOCH_S,
            n_surrogates=2,
            auditor=_FakeAuditor(r_value=math.nan, p_value=0.01),
        )
    assert report.all_finite is False
    assert report.within_bounds is False
