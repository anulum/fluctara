# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Direct compiled Studio type boundary
"""Exercise raw maintained PyO3 interfaces, independently of Python validation wrappers."""

import importlib
import subprocess
import sys
from collections.abc import Callable
from typing import Protocol, cast

import pytest


class RawStudioStream(Protocol):
    """Actual raw native block interface, including intentional hostile input probes."""

    def generate(self, frames: object) -> object:
        """Emit one native block or refuse before advancing the stream state."""
        ...

    def reset(self) -> None:
        """Restore the original native oscillator or random/filter state."""
        ...


class RawTonalStream(RawStudioStream, Protocol):
    """Native tonal interface with observable wrapped phase custody."""

    def phase(self) -> tuple[float, float, float]:
        """Read the actual current left, right and pulse phase in radians."""
        ...

    def ramp_frames(self) -> int:
        """Read the configured parameter ramp length in frames."""
        ...

    def set_frequencies_and_amplitude(
        self, left_hz: object, right_hz: object, pulse_hz: object, amplitude: object
    ) -> None:
        """Retune rates and amplitude smoothly or refuse hostile input."""
        ...


class RawNoiseStream(RawStudioStream, Protocol):
    """Native noise interface with smoothed live amplitude retuning."""

    def ramp_frames(self) -> int:
        """Read the configured amplitude ramp length in frames."""
        ...

    def sample_rate(self) -> int:
        """Read the configured filter sample rate in hertz."""
        ...

    def set_amplitude(self, amplitude: object) -> None:
        """Glide amplitude smoothly or refuse hostile input."""
        ...


def constructor(name: str) -> Callable[..., RawStudioStream]:
    """Resolve the actual extension class; absence fails rather than substituting a mock."""
    return cast(
        Callable[..., RawStudioStream], getattr(importlib.import_module("fluctara_engine"), name)
    )


@pytest.mark.parametrize("seed", [True, 1.5, "42", -1, 2**32])
def test_noise_rejects_ambiguous_or_out_of_range_seed(seed: object) -> None:
    """Direct native calls apply the same integer seed boundary as the public Python model."""
    with pytest.raises(ValueError):
        constructor("RustStudioNoiseStream")(seed, "white", 0.25)


@pytest.mark.parametrize("amplitude", [True, "0.25", -0.1, 1.1, float("nan"), 10**1000])
def test_noise_rejects_unrepresentable_or_non_real_amplitude(amplitude: object) -> None:
    """Boolean/string coercion and unrepresentable or nonfinite full-scale input refuse."""
    with pytest.raises(ValueError):
        constructor("RustStudioNoiseStream")(42, "white", amplitude)


@pytest.mark.parametrize("sample_rate", [True, 48000.0, "48000", 0, 7999, 192001])
def test_noise_rejects_invalid_sample_rate(sample_rate: object) -> None:
    """Optional sample_rate enforces strict integer bounds matching Studio tonal rates."""
    with pytest.raises(ValueError):
        constructor("RustStudioNoiseStream")(42, "pink", 0.25, sample_rate)


def test_noise_accepts_explicit_sample_rate_and_scales_pink_poles() -> None:
    """Explicit 4th sample_rate arg defaults to 44100 and scales pink poles at 192 kHz."""
    factory = constructor("RustStudioNoiseStream")
    default_stream = cast(RawNoiseStream, factory(42, "pink", 0.25))
    explicit_44 = cast(RawNoiseStream, factory(42, "pink", 0.25, 44100))
    explicit_192 = cast(RawNoiseStream, factory(42, "pink", 0.25, 192000))
    assert default_stream.sample_rate() == 44100
    assert explicit_192.sample_rate() == 192000
    assert default_stream.generate(256) == explicit_44.generate(256)
    assert default_stream.generate(256) != explicit_192.generate(256)


@pytest.mark.parametrize("kind", ["RustStudioTonalStream", "RustStudioNoiseStream"])
def test_refused_native_block_does_not_advance_phase_or_random_state(kind: str) -> None:
    """After hostile direct block sizes, the next actual block still matches a pristine stream."""
    factory = constructor(kind)
    arguments = (
        (44100, (220.0, 230.0, 10.0), 0.25, (False, 0.5, 220), (0.0, 0.0, 0.0))
        if kind == "RustStudioTonalStream"
        else (42, "pink", 0.25)
    )
    actual, pristine = factory(*arguments), factory(*arguments)
    generate = actual.generate
    for frames in (True, 1.5, "1", -1, 65537, 2**32):
        with pytest.raises(ValueError):
            generate(frames)
    expected = pristine.generate
    assert generate(256) == expected(256)


@pytest.mark.parametrize("field", ["rate", "rates", "amplitude", "duty", "edge", "phase"])
def test_tonal_rejects_boolean_in_each_numeric_configuration_field(field: str) -> None:
    """Every raw numeric constructor field refuses Python bool before freezing native state."""
    arguments: list[object] = [
        44100,
        (220.0, 230.0, 10.0),
        0.25,
        (False, 0.5, 220),
        (0.0, 0.0, 0.0),
    ]
    if field == "rate":
        arguments[0] = True
    elif field == "rates":
        arguments[1] = (220.0, 230.0, True)
    elif field == "amplitude":
        arguments[2] = True
    elif field == "duty":
        arguments[3] = (True, True, 220)
    elif field == "edge":
        arguments[3] = (False, 0.5, True)
    else:
        arguments[4] = (0.0, True, 0.0)
    with pytest.raises(ValueError):
        constructor("RustStudioTonalStream")(*arguments)


@pytest.mark.parametrize("kind", ["RustStudioTonalStream", "RustStudioNoiseStream"])
def test_raw_phase_and_reset_replay_original_native_samples(kind: str) -> None:
    """Observe actual native state changes and exact reset through maintained raw methods.

    Parameters
    ----------
    kind : str
        Actual compiled tonal or noise constructor.
    """
    factory = constructor(kind)
    initial = (0.5, 1.0, 2.0)
    arguments = (
        (44100, (220.0, 230.0, 10.0), 0.25, (True, 0.5, 220), initial)
        if kind == "RustStudioTonalStream"
        else (42, "pink", 0.25)
    )
    actual, pristine = factory(*arguments), factory(*arguments)
    expected = pristine.generate(256)
    if kind == "RustStudioTonalStream":
        assert cast(RawTonalStream, actual).phase() == initial
    actual.generate(1024)
    if kind == "RustStudioTonalStream":
        assert cast(RawTonalStream, actual).phase() != initial
    actual.reset()
    if kind == "RustStudioTonalStream":
        assert cast(RawTonalStream, actual).phase() == initial
    assert actual.generate(256) == expected


@pytest.mark.parametrize(
    "field", ["left", "right", "phase-left", "phase-pulse", "rate-range", "amplitude-range"]
)
def test_each_raw_tonal_refusal_propagates_without_constructing_partial_state(field: str) -> None:
    """Real constructor failures propagate through every remaining numeric extraction path.

    Parameters
    ----------
    field : str
        Selected scalar extraction or genuine native configuration refusal.
    """
    arguments: list[object] = [
        44100,
        (220.0, 230.0, 10.0),
        0.25,
        (False, 0.5, 220),
        (0.0, 0.0, 0.0),
    ]
    if field == "left":
        arguments[1] = (True, 230.0, 10.0)
    elif field == "right":
        arguments[1] = (220.0, True, 10.0)
    elif field == "phase-left":
        arguments[4] = (True, 0.0, 0.0)
    elif field == "phase-pulse":
        arguments[4] = (0.0, 0.0, True)
    elif field == "rate-range":
        arguments[0] = 0
    else:
        arguments[2] = 2.0
    with pytest.raises(ValueError):
        constructor("RustStudioTonalStream")(*arguments)


def test_raw_unknown_noise_colour_refuses_without_a_white_noise_fallback() -> None:
    """The actual compiled constructor rejects an unsupported colour rather than replacing it."""
    with pytest.raises(ValueError, match="Unsupported Studio noise colour"):
        constructor("RustStudioNoiseStream")(42, "unqualified", 0.25)


def test_raw_retune_methods_refuse_hostile_inputs_and_preserve_state() -> None:
    """Direct PyO3 set_frequencies_and_amplitude and set_amplitude enforce strict numeric checks."""
    tonal_factory = constructor("RustStudioTonalStream")
    tonal = cast(
        RawTonalStream,
        tonal_factory(48000, (200.0, 210.0, 10.0), 0.25, (False, 0.5, 220), (0.0, 0.0, 0.0)),
    )
    pristine_tonal = tonal_factory(
        48000, (200.0, 210.0, 10.0), 0.25, (False, 0.5, 220), (0.0, 0.0, 0.0)
    )
    assert tonal.ramp_frames() == 576
    for bad in (
        (True, 210.0, 10.0, 0.25),
        (200.0, True, 10.0, 0.25),
        (200.0, 210.0, True, 0.25),
        (200.0, 210.0, 10.0, True),
        (0.0, 210.0, 10.0, 0.25),
        (200.0, 210.0, 10.0, 1.5),
    ):
        with pytest.raises(ValueError):
            tonal.set_frequencies_and_amplitude(*bad)
    assert tonal.generate(128) == pristine_tonal.generate(128)

    noise_factory = constructor("RustStudioNoiseStream")
    noise = cast(RawNoiseStream, noise_factory(42, "pink", 0.25))
    pristine_noise = noise_factory(42, "pink", 0.25)
    assert noise.ramp_frames() == 576
    for bad_amp in (True, "0.5", -0.1, 1.1, float("nan")):
        with pytest.raises(ValueError):
            noise.set_amplitude(bad_amp)
    assert noise.generate(128) == pristine_noise.generate(128)


_REFUSED_MODULE = """
import _imp,importlib,sys,types
target=sys.argv[1];intercepted=[]
class RefusingModule(types.ModuleType):
    def __setattr__(self,name,value):
        if name==target:raise RuntimeError('Injected Studio namespace refusal')
        super().__setattr__(name,value)
def observe(frame,event,arg):
    if event=='c_call' and arg is _imp.exec_dynamic:
        module=sys.modules.get('fluctara_engine.fluctara_engine')
        if isinstance(module,types.ModuleType) and not intercepted:
            module.__class__=RefusingModule;intercepted.append(True)
sys.setprofile(observe)
try:
    importlib.import_module('fluctara_engine')
except RuntimeError as failure:
    assert str(failure)=='Injected Studio namespace refusal' and intercepted
else:
    raise AssertionError('Actual compiled registration silently accepted namespace failure')
finally:
    sys.setprofile(None)
assert 'fluctara_engine' not in sys.modules
assert 'fluctara_engine.fluctara_engine' not in sys.modules
"""


@pytest.mark.parametrize("target", ["RustStudioTonalStream", "RustStudioNoiseStream"])
def test_real_extension_registration_failure_cannot_publish_a_partial_namespace(
    target: str,
) -> None:
    """Refuse actual class insertion during real CPython extension initialization.

    Parameters
    ----------
    target : str
        One actual maintained class whose module attribute insertion fails.

    Notes
    -----
    Standard Python profiling observes the real extension-exec boundary. A
    module subclass injects only a negative attribute-write failure; no class,
    native import or successful DSP is replaced. CPython removes failed modules.
    """
    result = subprocess.run(
        [sys.executable, "-B", "-c", _REFUSED_MODULE, target],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
