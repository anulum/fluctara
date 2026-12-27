# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native bindings release the interpreter lock during size-scaled work
"""Prove that heavy native bindings let other Python threads run while they compute.

A binding that holds the GIL through its Rust work stops every other Python thread for
the whole call, which freezes the event loop of a server that runs the binding in a
worker thread. Here the main thread spins and records the longest pause between two of
its iterations while a worker thread runs one binding call. With the lock released the
pause stays near the interpreter switch interval; with it held the pause spans the call.

A busy computer also stops the main thread, and that says nothing about the binding. A
pause therefore counts only as the processor time that the worker used meanwhile, and only
as far as the main thread was blocked instead of waiting for a free processor.

Each case first doubles its input until one call uses at least ``MIN_CALL_S`` of processor
time on this machine, so the comparison means the same on fast and slow hosts.
"""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from array import array
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import cast

import fluctara_engine
import numpy as np
import pytest

MIN_CALL_S = 0.15
"""Processor time a measured call must use for its longest pause to mean anything."""

MAX_PAUSE_SHARE = 0.25
"""The longest main-thread pause may be at most this share of the measured call."""

CALIBRATION_RUNS = 3
"""Timings per calibration size; their minimum is used."""

Call = Callable[[], object]


def _loop_cloud(points: int) -> list[list[float]]:
    """Return a deterministic noisy circle carrying one H1 loop.

    ``compute_topological_summary`` caps ``subsample_max`` at 100 points, so once
    ``points`` exceeds 100 we hold the point count at 100 and scale coordinate
    dimension proportionally. That grows O(N^2 * D) pairwise distance work inside
    Rust much faster than O(N * D) Python-to-Rust extraction, keeping GIL-release
    calibration reachable even when persistent cohomology finishes 100 3D points
    in a few milliseconds.
    """
    pts = min(points, 100)
    extra_dims = max(0, (points // 100) * 64) if points > 100 else 0
    cloud = []
    for index in range(pts):
        angle = 2 * math.pi * index / pts
        row = [
            math.cos(angle) + 0.05 * math.sin(7 * index),
            math.sin(angle) + 0.05 * math.cos(5 * index),
            0.1 * math.sin(3 * index),
        ]
        if extra_dims:
            motif = [0.01 * math.sin((index + 1) * (k + 1) * 0.13) for k in range(64)]
            row.extend(motif * (extra_dims // 64))
        cloud.append(row)
    return cloud


def _voiced(samples: int) -> list[float]:
    """Return a 180 Hz voiced tone at 44.1 kHz with a slow amplitude wobble."""
    return [
        math.sin(2 * math.pi * 180 * index / 44_100) * (1 + 0.01 * math.sin(index / 300))
        for index in range(samples)
    ]


def _cyclic(samples: int) -> list[float]:
    """Return a unit-rate series with cycles at 0.05 and 0.31 per sample."""
    return [
        math.sin(2 * math.pi * 0.05 * index) + 0.1 * math.sin(2 * math.pi * 0.31 * index)
        for index in range(samples)
    ]


def _topology(points: int) -> Call:
    """Build a Vietoris-Rips barcode call over ``points`` workload units without a time cut."""
    cloud = _loop_cloud(points)
    return lambda: fluctara_engine.compute_topological_summary(
        cloud, subsample_max=len(cloud), budget_ms=600_000.0
    )


def _yin(samples: int) -> Call:
    """Build a YIN pitch and voice-quality call over ``samples`` samples."""
    voice = _voiced(samples)
    return lambda: fluctara_engine.py_analyze_voice(voice, 44_100.0)


def _lomb_scargle(samples: int) -> Call:
    """Build a periodogram cycle-detection call over ``samples`` samples."""
    series = _cyclic(samples)
    return lambda: fluctara_engine.py_detect_cycles(series, 1.0, 0.001, 0.5)


def _upde(steps: int) -> Call:
    """Build a 16-layer UPDE integration call of ``steps`` steps."""
    stepper = fluctara_engine.RustUPDEStepper(0.01, 0.1, 0.05)
    theta = [0.1 * layer for layer in range(16)]
    return lambda: stepper.run(theta, steps)


def _ssgf(outer: int) -> Call:
    """Build an SSGF geometry call of ``outer`` outer cycles."""
    engine = fluctara_engine.RustSSGFEngine(n=16, n_micro=10, seed=42)
    return lambda: engine.run(outer)


def _fastest(call: Call) -> float:
    """Return the least processor time of ``CALIBRATION_RUNS`` calls on this thread."""
    timings = []
    for _ in range(CALIBRATION_RUNS):
        began = time.thread_time()
        call()
        timings.append(time.thread_time() - began)
    return min(timings)


def _calibrated(build: Callable[[int], Call], start: int, limit: int) -> tuple[Call, int]:
    """Double the input from ``start`` until a call uses ``MIN_CALL_S``; stop at ``limit``."""
    size = start
    while True:
        call = build(size)
        elapsed = _fastest(call)
        if elapsed >= MIN_CALL_S:
            return call, size
        if size >= limit:
            raise AssertionError(
                f"a call at size {size} used {elapsed:.3f} s, under {MIN_CALL_S} s: raise the limit"
            )
        size *= 2


def _longest_pause(call: Call) -> tuple[float, float]:
    """Run ``call`` in a worker; return the main thread's longest pause and the call's span.

    Both are processor time of the worker. The kernel's account of this thread tells how long
    it was ready to run and got no processor; that part of a pause is the computer's and is
    left out. The clocks start before the worker is submitted. A binding that holds the GIL
    then stops this loop for its whole call, which shows up as one pause about as long as the
    span.
    """
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="native-binding") as pool:
        worker = time.pthread_getcpuclockid(pool.submit(threading.get_ident).result(timeout=120))
        account = os.open("/proc/thread-self/schedstat", os.O_RDONLY)

        def queued() -> int:
            """Return the nanoseconds this thread has waited for a processor so far."""
            return int(os.pread(account, 128, 0).split()[1])

        def reading() -> tuple[float, float]:
            """Return the worker's processor time and this thread's time apart from queueing.

            A thread that loses its processor between the account and the clocks would count
            the wait as a pause. The account then differs afterwards, and all are read again.
            """
            before = queued()
            while True:
                used, now = time.clock_gettime(worker), time.perf_counter()
                after = queued()
                if after == before:
                    return used, now - after / 1e9
                before = after

        try:
            began = last = reading()
            future = pool.submit(call)
            longest, finished = 0.0, False
            while not finished:
                finished = future.done()
                now = reading()
                longest = max(longest, min(now[0] - last[0], now[1] - last[1]))
                last = now
            span = last[0] - began[0]
        finally:
            os.close(account)
        future.result()
    return longest, span


def test_a_call_that_holds_the_interpreter_is_one_long_pause() -> None:
    """The measurement sees a held interpreter: building a list from an array never lets go."""
    block = array("d", bytes(8 * LONG_SAMPLES))
    longest, span = _longest_pause(block.tolist)
    assert longest >= 0.5 * span > 0.0


@pytest.mark.parametrize(
    ("build", "start", "limit"),
    [
        (_topology, 16, 262_144),
        (_yin, 4_096, 4_194_304),
        (_lomb_scargle, 1_024, 8_388_608),
        (_upde, 1_000, 256_000_000),
        (_ssgf, 1, 65_536),
    ],
    ids=["vietoris-rips", "yin-voice", "lomb-scargle-cycles", "upde-run", "ssgf-run"],
)
def test_size_scaled_binding_lets_other_python_threads_run(
    build: Callable[[int], Call], start: int, limit: int
) -> None:
    """The main thread keeps running while a worker thread spends a long call inside Rust."""
    call, size = _calibrated(build, start, limit)
    longest, span = _longest_pause(call)
    assert span >= MIN_CALL_S / 2, f"the measured call at size {size} used only {span:.3f} s"
    assert longest <= MAX_PAUSE_SHARE * span, (
        f"the main thread paused {longest:.3f} s during a {span:.3f} s call at size {size}: "
        "the binding holds the GIL while it computes"
    )


CONVERSION_PAUSE_SHARE = 0.08
"""The cycle detector reads a list in chunks, so its longest pause is a small share of the call."""


def _lomb_scargle_array(samples: int) -> Call:
    """Build the periodogram call over ``samples`` samples held in a float64 ``array``."""
    series = array("d", _cyclic(samples))
    return lambda: fluctara_engine.py_detect_cycles(series, 1.0, 0.001, 0.5)


@pytest.mark.parametrize("build", [_lomb_scargle, _lomb_scargle_array], ids=["list", "array"])
def test_the_cycle_detector_releases_the_gil_while_it_reads_its_input(
    build: Callable[[int], Call],
) -> None:
    """Reading a long sample container into Rust does not stop other threads for its length.

    The conversion used to hold the GIL, a pause that grew with the input to about 15 % of
    the call. The samples are now read in bounded chunks, and the GIL is left free between
    chunks long enough for a waiting thread to take it.
    """
    call, size = _calibrated(build, 1_024, 8_388_608)
    longest, span = _longest_pause(call)
    assert span >= MIN_CALL_S / 2, f"the measured call at size {size} used only {span:.3f} s"
    assert longest <= CONVERSION_PAUSE_SHARE * span, (
        f"the main thread paused {longest:.3f} s during a {span:.3f} s call at size {size}: "
        "the binding holds the GIL while it reads its input"
    )


LONG_SAMPLES = 1 << 22
"""Samples read by each long-input case: copying them in one hold takes many switch intervals."""

GRAIN_RESULT_SAMPLES = 48_000
"""Length of the grain case's result: short, so the case measures how its long input is read."""

SWITCH_INTERVALS_PER_PAUSE = 4
"""The longest main-thread pause may last at most this many interpreter switch intervals."""


def _float32(values: list[float]) -> np.ndarray:
    """Return ``values`` as a contiguous float32 array, as the synthesizer passes them."""
    return np.asarray(values, dtype=np.float32)


def _voice_list() -> Call:
    """Analyse a long voiced tone given as a list."""
    voice = _voiced(LONG_SAMPLES)
    return lambda: fluctara_engine.py_analyze_voice_with_dispersion(voice, 44_100.0)


def _voice_float32() -> Call:
    """Analyse a long voiced tone given as a float32 array, as the voice upload path does."""
    voice = _float32(_voiced(LONG_SAMPLES))
    return lambda: fluctara_engine.py_analyze_voice_with_dispersion(voice, 44_100.0)


def _voice_float64() -> Call:
    """Run the plain voice analysis over a long float64 array."""
    voice = np.asarray(_voiced(LONG_SAMPLES), dtype=np.float64)
    return lambda: fluctara_engine.py_analyze_voice(voice, 44_100.0)


def _cross_correlation_lists() -> Call:
    """Cross-correlate two long lists at one lag, so reading them is most of the call."""
    series = _cyclic(LONG_SAMPLES)
    return lambda: fluctara_engine.py_cross_correlate(series, series, 1)


def _grains_float32() -> Call:
    """Render a short granular result from long float32 material."""
    generator = np.random.default_rng(20261205)
    material = (0.3 * generator.standard_normal(LONG_SAMPLES)).astype(np.float32)
    half = LONG_SAMPLES // 2
    clips = [(0, half), (half, LONG_SAMPLES - half)]
    return lambda: fluctara_engine.py_render_grains(
        material, clips, (4_800, 2), 20_260_907, 0, GRAIN_RESULT_SAMPLES
    )


@pytest.mark.parametrize(
    "build",
    [
        _voice_list,
        _voice_float32,
        _voice_float64,
        _cross_correlation_lists,
        _grains_float32,
    ],
    ids=[
        "voice-dispersion-list",
        "voice-dispersion-float32",
        "voice-float64",
        "cross-correlation-lists",
        "grains-float32",
    ],
)
def test_long_sample_bindings_never_hold_the_gil_for_their_whole_input(
    build: Callable[[], Call],
) -> None:
    """Copying a long input in does not stop other threads for its length.

    Each binding copies its samples in steps. Once a hold has lasted a quarter more than the
    interpreter's switch interval, the GIL is handed to the waiting thread. Each input here
    takes many switch intervals to copy in one hold, so a binding that held the GIL
    throughout would pause the main thread far longer than the bound, in every call. A busy
    computer makes single steps slower, so the quietest of several calls is judged.

    These short-result cases bound input copying for lists, float32 arrays and float64
    arrays. The long PCM return paths have separate measured output checks.
    """
    bound = SWITCH_INTERVALS_PER_PAUSE * sys.getswitchinterval()
    longest, span = _quietest_pause(build(), enough=bound)
    assert longest <= bound, (
        f"the main thread paused {longest:.3f} s during a {span:.3f} s call: the binding "
        "holds the GIL while it copies its samples"
    )


GENERATOR_SAMPLES = 1 << 21
"""Block length of the generator pause cases: about 44 s of audio at 48 kHz.

Measured on the workstation with the bound at 20 ms: the owned arrays pause the main thread
for 11 to 13 ms at this length, and the earlier list returns paused it for 27 to 64 ms. At
half this length the list returns of two of the three generators stay under the bound, so a
shorter block would not tell the two apart.
"""

LIST_HANDOVER_SHARE = 0.5
"""Where memory is slower, a pause may last this share of the pause for a list of the block.

Handing over the owned array copies the block once. On an older server that copy alone paused the
main thread for 25 to 38 ms, in the quietest of 16 calls, and a list of the same block for
114 to 126 ms. On the workstation the figures were 11 to 18 ms and 55 to 62 ms.
"""


def _as_lists(call: Call) -> Call:
    """Return a call that builds a list of every sample in the finished block of ``call``."""
    block = call()
    channels = (
        [block] if isinstance(block, array) else list(cast("tuple[array[float], ...]", block))
    )
    return lambda: [channel.tolist() for channel in channels]


def _noise_block() -> Call:
    """Render a long block of pink noise."""
    generator = fluctara_engine.RustNoiseGenerator(20_261_214, 48_000)
    return lambda: generator.generate("pink", 0.5, GENERATOR_SAMPLES)


def _binaural_block() -> Call:
    """Render a long stereo binaural block."""
    generator = fluctara_engine.RustBinauralGenerator(48_000)
    return lambda: generator.generate(200.0, 10.0, 0.5, 0.0, GENERATOR_SAMPLES)


def _isochronic_block() -> Call:
    """Render a long isochronic block."""
    generator = fluctara_engine.RustIsochronicGenerator(48_000)
    return lambda: generator.generate(200.0, 10.0, 0.5, 0.5, 64, GENERATOR_SAMPLES)


@pytest.mark.parametrize(
    "build",
    [_noise_block, _binaural_block, _isochronic_block],
    ids=["noise", "binaural", "isochronic"],
)
def test_output_generators_never_hold_the_gil_for_their_whole_result(
    build: Callable[[], Call],
) -> None:
    """Handing a long rendered block to Python does not stop other threads for its length.

    The generators render and widen their samples with the interpreter released and give
    Python one owned ``array('d')``. Building a list of the same length item by item held
    the interpreter for the whole block, which paused the main thread well past this bound.
    """
    call = build()
    as_lists, _ = _quietest_pause(_as_lists(call))
    bound = max(
        SWITCH_INTERVALS_PER_PAUSE * sys.getswitchinterval(), LIST_HANDOVER_SHARE * as_lists
    )
    longest, span = _quietest_pause(call, enough=bound)
    assert longest <= bound, (
        f"the main thread paused {longest:.3f} s during a {span:.3f} s call, more than "
        f"{bound:.3f} s: the generator holds the GIL while it hands over its samples"
    )


PAUSE_RUNS = 12
"""A call is measured at most this often; the quietest measurement is judged."""


def _quietest_pause(call: Call, enough: float = 0.0) -> tuple[float, float]:
    """Return the smallest longest pause, with its span, over :data:`PAUSE_RUNS` calls.

    The measuring stops at the first pause of at most ``enough`` seconds. The owned-array
    handover pauses the main thread for one copy of the block, and other jobs on the host
    can lengthen a single measurement well past that. A binding that holds the GIL for its
    work or builds a list pauses every call beyond the bound, so no number of calls hides it.
    """
    quietest = _longest_pause(call)
    for _ in range(PAUSE_RUNS - 1):
        if quietest[0] <= enough:
            break
        quietest = min(quietest, _longest_pause(call), key=lambda pause: pause[0])
    return quietest


SHARED_THREADS = 4
"""Threads that share one engine in the concurrency regressions below."""


def _hammer(work: Callable[[], object], rounds: int) -> list[BaseException]:
    """Run ``work`` ``rounds`` times on each of ``SHARED_THREADS`` threads; return any errors."""
    errors: list[BaseException] = []
    guard = threading.Lock()

    def loop() -> None:
        """Repeat the shared call, keeping the first failure of this thread."""
        try:
            for _ in range(rounds):
                work()
        except Exception as error:
            with guard:
                errors.append(error)

    threads = [threading.Thread(target=loop) for _ in range(SHARED_THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return errors


def test_a_shared_healing_simulator_takes_concurrent_updates() -> None:
    """The Lazarus routes share one simulator; concurrent updates must not race on its engine."""
    from fluctara.coherencehealing.simulator import CoherenceHealingSimulator

    simulator = CoherenceHealingSimulator()
    simulator.create_session("stress_reduction", owner="shared-owner")
    errors = _hammer(lambda: simulator.update(0.01, 0.5, owner="shared-owner"), 2_000)
    assert errors == []


def test_a_shared_evs_scorer_serialises_concurrent_batches() -> None:
    """One account's EVS scorer serves several request threads; batches must not race."""
    from fluctara.evs.scorer import EVSScorer

    scorer = EVSScorer()
    scorer.set_target(10.0)
    batch = [30.0 * math.sin(2 * math.pi * 10.0 * index / 256.0) for index in range(1_280)]
    errors = _hammer(lambda: scorer.add_samples(batch), 40)
    assert errors == []
