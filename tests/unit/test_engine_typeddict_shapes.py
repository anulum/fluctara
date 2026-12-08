# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every TypedDict the engine stub declares matches what the engine returns
"""Call every engine member the stub types with a ``TypedDict`` and compare the result.

``mypy.stubtest`` checks names, parameters and defaults, but not the keys or value types of
a returned dict. Here every such member is called once with valid input, and its result is
compared with the stub's annotation: each ``TypedDict`` must have exactly the declared keys,
and every value must have a declared type. A key the binding adds, drops or renames fails,
and so does a member typed with a ``TypedDict`` that has no call below.
"""

from __future__ import annotations

import ast
import math
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import fluctara_engine
import pytest

from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler
from fluctara.scpn.kuramoto_v2_compiler import KuramotoV2Compiler

STUB = (
    Path(__file__).resolve().parents[2] / "fluctara-rs/crates/fluctara-python/fluctara_engine.pyi"
)
"""The stub shipped in the engine wheel, read from the repository."""


def _stub() -> tuple[dict[str, dict[str, ast.expr]], dict[str, ast.expr]]:
    """Return the stub's TypedDict fields and the return annotation of every member using one."""
    tree = ast.parse(STUB.read_text(encoding="utf-8"))
    typeddicts = {
        node.name: {
            field.target.id: field.annotation
            for field in node.body
            if isinstance(field, ast.AnnAssign) and isinstance(field.target, ast.Name)
        }
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and any(isinstance(base, ast.Name) and base.id == "TypedDict" for base in node.bases)
    }

    def uses_typeddict(annotation: ast.expr | None) -> bool:
        return annotation is not None and any(
            isinstance(name, ast.Name) and name.id in typeddicts for name in ast.walk(annotation)
        )

    members: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and uses_typeddict(node.returns):
            assert node.returns is not None
            members[node.name] = node.returns
        if isinstance(node, ast.ClassDef) and node.name not in typeddicts:
            for method in node.body:
                if isinstance(method, ast.FunctionDef) and uses_typeddict(method.returns):
                    assert method.returns is not None
                    members[f"{node.name}.{method.name}"] = method.returns
    return typeddicts, members


TYPEDDICTS, MEMBERS = _stub()


def _returned_typeddicts() -> set[str]:
    """Return every TypedDict a member's result can contain, nested ones included.

    A TypedDict used only for keyword parameters, such as the loopback report options, is
    not returned by any member and so is not in this set.
    """
    pending = [annotation for annotation in MEMBERS.values()]
    found: set[str] = set()
    while pending:
        for node in ast.walk(pending.pop()):
            if isinstance(node, ast.Name) and node.id in TYPEDDICTS and node.id not in found:
                found.add(node.id)
                pending.extend(TYPEDDICTS[node.id].values())
    return found


def _union_branches(annotation: ast.expr) -> list[ast.expr]:
    """Return the members of a ``X | Y | ...`` annotation."""
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _union_branches(annotation.left) + _union_branches(annotation.right)
    return [annotation]


def _mismatches(value: object, annotation: ast.expr, path: str, seen: Counter[str]) -> list[str]:
    """Return every place where ``value`` does not have the type ``annotation`` declares.

    ``seen`` counts each TypedDict that was checked against an actual dict.
    """
    if isinstance(annotation, ast.Constant) and annotation.value is None:
        return [] if value is None else [f"{path}: {value!r} is not None"]
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        branches = _union_branches(annotation)
        candidates = [
            branch
            for branch in branches
            if (value is None) == (isinstance(branch, ast.Constant) and branch.value is None)
        ]
        for branch in candidates:
            if not _mismatches(value, branch, path, Counter()):
                return _mismatches(value, branch, path, seen)
        if len(candidates) == 1:
            return _mismatches(value, candidates[0], path, seen)
        return [f"{path}: {value!r} is none of {ast.unparse(annotation)}"]
    if isinstance(annotation, ast.Subscript) and isinstance(annotation.value, ast.Name):
        container = annotation.value.id
        arguments = (
            annotation.slice.elts if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
        )
        if container == "list":
            if not isinstance(value, list):
                return [f"{path}: {type(value).__name__} is not a list"]
            return [
                error
                for index, item in enumerate(value)
                for error in _mismatches(item, arguments[0], f"{path}[{index}]", seen)
            ]
        if container == "tuple":
            if not isinstance(value, tuple) or len(value) != len(arguments):
                return [f"{path}: {value!r} is not a tuple of {len(arguments)}"]
            return [
                error
                for index, (item, item_type) in enumerate(zip(value, arguments, strict=True))
                for error in _mismatches(item, item_type, f"{path}[{index}]", seen)
            ]
        if container == "dict":
            if not isinstance(value, dict):
                return [f"{path}: {type(value).__name__} is not a dict"]
            return [
                error
                for key, item in value.items()
                for error in (
                    _mismatches(key, arguments[0], f"{path} key", seen)
                    + _mismatches(item, arguments[1], f"{path}[{key!r}]", seen)
                )
            ]
    if isinstance(annotation, ast.Name):
        name = annotation.id
        if name in TYPEDDICTS:
            if not isinstance(value, dict):
                return [f"{path}: {type(value).__name__} is not the dict {name}"]
            fields = TYPEDDICTS[name]
            errors = [
                f"{path}: key {key!r} is not in {name}" for key in sorted(set(value) - set(fields))
            ]
            errors += [
                f"{path}: {name} key {key!r} is missing" for key in sorted(set(fields) - set(value))
            ]
            for key in sorted(set(fields) & set(value)):
                errors += _mismatches(value[key], fields[key], f"{path}[{key!r}]", seen)
            seen[name] += 1
            return errors
        checks: dict[str, Callable[[object], bool]] = {
            "bool": lambda item: isinstance(item, bool),
            "int": lambda item: isinstance(item, int) and not isinstance(item, bool),
            "float": lambda item: (
                isinstance(item, float) or (isinstance(item, int) and not isinstance(item, bool))
            ),
            "str": lambda item: isinstance(item, str),
            "bytes": lambda item: isinstance(item, bytes),
        }
        if name in checks:
            return [] if checks[name](value) else [f"{path}: {value!r} is not {name}"]
    raise AssertionError(
        f"{path}: the check does not read the annotation {ast.unparse(annotation)}"
    )


def _sine(samples: int, hz: float, rate: float, amplitude: float = 0.3) -> list[float]:
    """Return a deterministic sine of ``samples`` samples."""
    return [amplitude * math.sin(math.tau * hz * index / rate) for index in range(samples)]


def _ring_theta(nodes: int = 16) -> list[float]:
    """Return evenly spread phases for ``nodes`` oscillators."""
    return [math.tau * index / nodes for index in range(nodes)]


def _loop_cloud(points: int = 40) -> list[list[float]]:
    """Return a noisy circle, whose persistence diagram has one long H1 bar."""
    return [
        [
            math.cos(math.tau * index / points) + 0.02 * math.sin(7 * index),
            math.sin(math.tau * index / points) + 0.02 * math.cos(5 * index),
            0.05 * math.sin(3 * index),
        ]
        for index in range(points)
    ]


def _frame_json(stream_id: str, phases: tuple[float, ...]) -> str:
    """Return a valid 250 Hz EEG frame, one channel per phase, as the engine reads it."""
    frame = SignalFrameFactory(
        stream_id=stream_id,
        source_id=f"source-{stream_id}",
        source_kind="sensor.generic",
        channels=[SignalChannel(f"c{index}", "eeg.alpha", "uV") for index in range(len(phases))],
        sample_rate_hz=250,
        epoch_id="ep-1",
        simulated=True,
    ).build(
        [
            [25.0 * math.cos(math.tau * 10.0 * sample / 250.0 + phase) for sample in range(250)]
            for phase in phases
        ],
        ticks=100_000_000,
        sequence=1,
    )
    return frame.model_dump_json(by_alias=True)


def _calls() -> dict[str, Callable[[], object]]:
    """Return one call with valid input for every member whose result uses a TypedDict."""
    calls: dict[str, Callable[[], object]] = {}

    scorer = fluctara_engine.RustCoherenceScorer()
    calls["CoherenceScore.to_dict"] = lambda: scorer.review("Is water wet?", "Yes, it is.")[
        1
    ].to_dict()

    left, right = _sine(9_600, 440.0, 48_000.0), _sine(9_600, 660.0, 48_000.0)
    dose = fluctara_engine.RustAcousticDoseTracker()
    calls["RustAcousticDoseTracker.ingest_stereo"] = lambda: dose.ingest_stereo(left, right)
    calls["RustAcousticDoseTracker.snapshot"] = dose.snapshot

    adaptation = fluctara_engine.RustAdaptationRuleEvaluator()
    calls["RustAdaptationRuleEvaluator.evaluate"] = lambda: adaptation.evaluate([0.9] * 32, 30.0)

    pipeline = fluctara_engine.RustArtifactPipeline(256.0, 8, imu_axes=3)
    eeg = [_sine(256, 10.0 + channel, 256.0, 20.0) for channel in range(8)]
    imu = [_sine(256, 1.0, 256.0, 0.01) for _ in range(3)]
    calls["RustArtifactPipeline.process_block"] = lambda: pipeline.process_block(eeg, imu)

    program = KuramotoProtocolCompiler.compile().to_json()
    kuramoto = fluctara_engine.RustCompiledKuramoto(program)
    calls["RustCompiledKuramoto.step"] = lambda: kuramoto.step(2)
    calls["RustCompiledKuramoto.snapshot"] = kuramoto.snapshot

    compiler = KuramotoV2Compiler()
    kuramoto_v2 = fluctara_engine.RustCompiledKuramotoV2(
        compiler.to_json(compiler.compile_four_organ_20node())
    )
    calls["RustCompiledKuramotoV2.step"] = lambda: kuramoto_v2.step(2)
    calls["RustCompiledKuramotoV2.snapshot"] = kuramoto_v2.snapshot

    eeg_processor = fluctara_engine.RustEEGProcessor(256.0, 256)
    calls["RustEEGProcessor.band_powers"] = lambda: eeg_processor.band_powers(
        _sine(256, 10.0, 256.0, 20.0)
    )

    evs = fluctara_engine.RustEVSScorer(update_interval_ms=1)
    evs.set_target(10.0)
    evs.start_baseline()
    for voltage in _sine(2_560, 9.0, 256.0, 20.0):
        evs.add_baseline_sample(voltage)
    calls["RustEVSScorer.finalize_baseline"] = evs.finalize_baseline
    calls["RustEVSScorer.last_baseline_report"] = evs.last_baseline_report
    session = _sine(2_560, 10.0, 256.0, 20.0)
    calls["RustEVSScorer.add_samples"] = lambda: evs.add_samples(session)
    calls["RustEVSScorer.add_sample"] = lambda: evs.add_sample(session[0])
    calls["RustEVSScorer.latest_snapshot"] = evs.latest_snapshot
    calls["RustEVSScorer.history"] = lambda: evs.history(5)
    calls["RustEVSScorer.session_summary"] = lambda: evs.session_summary(10.0)

    hrv = fluctara_engine.RustHRVAnalyzer(300)
    for index in range(60):
        hrv.add_rr_interval(820.0 + 40.0 * math.sin(index / 3.0))
    calls["RustHRVAnalyzer.analyze"] = hrv.analyze

    healing = fluctara_engine.RustHealingKuramoto(42)
    calls["RustHealingKuramoto.step"] = lambda: healing.step(0.01, 0.5)

    l16 = fluctara_engine.RustL16Controller()
    calls["RustL16Controller.step"] = lambda: l16.step(
        _ring_theta(), 0.5, 0.6, 0.1, 0.1, 0.1, 0.5, 0.2, 0.01
    )

    pgbo = fluctara_engine.RustPGBOEngine()
    calls["RustPGBOEngine.compute"] = lambda: pgbo.compute(_ring_theta(), 0.01)

    runner = fluctara_engine.RustProtocolRunner(fluctara_engine.py_list_protocols()[0]["id"])
    runner.start()
    calls["RustProtocolRunner.current_target"] = runner.current_target
    calls["RustProtocolRunner.snapshot"] = runner.snapshot

    sec = fluctara_engine.RustSECFunctional()
    calls["RustSECFunctional.evaluate"] = lambda: sec.evaluate(_ring_theta(), _ring_theta(), 0.01)

    ssgf = fluctara_engine.RustSSGFEngine(n=16, n_micro=10, seed=42)
    calls["RustSSGFEngine.run"] = lambda: ssgf.run(2)
    calls["RustSSGFEngine.outer_step"] = ssgf.outer_step
    calls["RustSSGFEngine.active_cost_weights"] = ssgf.active_cost_weights
    calls["RustSSGFEngine.audio_mapping"] = ssgf.audio_mapping

    projector = fluctara_engine.RustSensorProjector()
    projector.configure_channel("eeg.pair", 0, kuramoto_obs_idx=0)
    projector.configure_channel("eeg.pair", 1, kuramoto_obs_idx=1)
    pair_frame = _frame_json("eeg.pair", (0.8, 0.3))
    calls["RustSensorProjector.ingest_frame_json"] = lambda: projector.ingest_frame_json(pair_frame)
    calls["RustSensorProjector.empirical_shrinkage_pairs"] = projector.empirical_shrinkage_pairs

    gate = fluctara_engine.RustSleepCueGate()
    calls["RustSleepCueGate.update_sample"] = lambda: gate.update_sample(10.0, 0.0)
    calls["RustSleepCueGate.update_block"] = lambda: gate.update_block(_sine(256, 1.0, 256.0, 40.0))
    calls["RustSleepCueGate.observe_imu_motion"] = lambda: gate.observe_imu_motion(0.01)
    calls["RustSleepCueGate.snapshot"] = gate.snapshot

    somatic = fluctara_engine.RustSomaticEngine(44_100)
    calls["RustSomaticEngine.map_to_nodes"] = lambda: somatic.map_to_nodes([7.83, 10.0, 40.0])

    sspe = fluctara_engine.RustSspeForecaster(256.0, 10.0)
    calls["RustSspeForecaster.update"] = lambda: sspe.update(1.0)
    calls["RustSspeForecaster.update_batch"] = lambda: sspe.update_batch(_sine(128, 10.0, 256.0))
    calls["RustSspeForecaster.predict_horizon"] = lambda: sspe.predict_horizon(0.1)

    tcbo = fluctara_engine.RustTCBOObserver()
    for step in range(60):
        tcbo.push([phase + 0.1 * step for phase in _ring_theta()])
    calls["RustTCBOObserver.topology_summary"] = tcbo.topology_summary

    tonnetz = fluctara_engine.RustTonnetzHarmonyEngine(48_000, 6.0, 42)
    calls["RustTonnetzHarmonyEngine.snapshot"] = tonnetz.snapshot
    calls["RustTonnetzHarmonyEngine.apply_transform"] = lambda: tonnetz.apply_transform("P")
    calls["RustTonnetzHarmonyEngine.step_procedural"] = tonnetz.step_procedural
    calls["RustTonnetzHarmonyEngine.render_mastered_stereo"] = lambda: (
        tonnetz.render_mastered_stereo(4_800)
    )

    upde = fluctara_engine.RustUPDEStepper(0.01, 0.1, 0.05)
    calls["RustUPDEStepper.create_state"] = lambda: upde.create_state(_ring_theta())
    calls["RustUPDEStepper.random_state"] = upde.random_state
    calls["RustUPDEStepper.run"] = lambda: upde.run(_ring_theta(), 5)

    calls["compute_topological_summary"] = lambda: fluctara_engine.compute_topological_summary(
        _loop_cloud()
    )
    plan = fluctara_engine.py_build_loopback_probe(48_000, "golay_pair_2048", 0.1, 3)
    recorded = plan["samples"] + [0.0] * (plan["total_capture_samples"] - len(plan["samples"]))
    calls["py_build_loopback_probe"] = lambda: fluctara_engine.py_build_loopback_probe(
        48_000, "golay_pair_2048", 0.1, 3
    )
    calls["py_analyze_loopback_capture"] = lambda: fluctara_engine.py_analyze_loopback_capture(
        recorded, 48_000, "golay_pair_2048", 0.1, 3
    )
    calls["py_brainwave_bands"] = fluctara_engine.py_brainwave_bands
    calls["py_list_protocols"] = fluctara_engine.py_list_protocols
    calls["py_map_metatron_xr"] = lambda: fluctara_engine.py_map_metatron_xr(1.0)
    calls["py_visual_sync"] = lambda: fluctara_engine.py_visual_sync(10.0, 0.5)
    impulse = [1.0] + [0.0] * 63
    calls["py_convolve_stereo_loudness_compensated"] = lambda: (
        fluctara_engine.py_convolve_stereo_loudness_compensated(left, right, impulse, impulse)
    )
    calls["py_normalise_lufs_dbtp"] = lambda: fluctara_engine.py_normalise_lufs_dbtp(left, right)
    return calls


def test_every_member_typed_with_a_typeddict_has_a_call() -> None:
    """A member the stub types with a TypedDict cannot go unchecked."""
    assert sorted(_calls()) == sorted(MEMBERS)


def test_every_engine_dict_matches_its_typeddict_exactly() -> None:
    """Each result has exactly the declared keys, and every value a declared type.

    Every TypedDict a result can contain must also be seen with an actual dict at least once,
    so a call that only ever returned ``None`` or an empty list cannot hide a stale one.
    """
    seen: Counter[str] = Counter()
    errors = [
        error
        for member, call in _calls().items()
        for error in _mismatches(call(), MEMBERS[member], member, seen)
    ]
    assert errors == []
    assert sorted(name for name in _returned_typeddicts() if not seen[name]) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("renamed", "key 'band_powers_renamed' is not in _EEGBandPowers"),
        ("dropped", "_EEGBandPowers key 'alpha' is missing"),
        ("retyped", "is not float"),
    ],
)
def test_a_renamed_dropped_or_retyped_key_is_reported(change: str, expected: str) -> None:
    """The comparison names a key the engine renamed, dropped or retyped."""
    value = dict(
        fluctara_engine.RustEEGProcessor(256.0, 256).band_powers(_sine(256, 10.0, 256.0, 20.0))
    )
    if change == "renamed":
        value["band_powers_renamed"] = value.pop("alpha")
    elif change == "dropped":
        del value["alpha"]
    else:
        value["alpha"] = "loud"
    errors = _mismatches(value, ast.Name(id="_EEGBandPowers"), "band_powers", Counter())
    assert any(expected in error for error in errors), errors
