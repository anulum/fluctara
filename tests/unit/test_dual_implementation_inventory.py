# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every compiled-engine path names the test that proves it
"""Every module with a compiled-engine path names the test that proves its behaviour.

A module that defines ``_HAS_RUST`` either chooses between the compiled engine and a
Python floor, which must give the same results, or refuses to run without the engine. This
inventory lists, for every such module in the tracked tree, the tests that prove one or
the other; a new module with an engine path and no named proof fails here, as does a named
test that no longer exists or no longer imports its module.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

#: Modules whose Python floor and engine must agree, with tests that compare them.
PARITY: dict[str, tuple[str, ...]] = {
    "fluctara.analytics.session_analytics": (
        "tests/unit/test_analytics.py::test_the_python_floor_and_the_engine_agree",
    ),
    "fluctara.api.v1.eeg_compat": (
        "tests/integration/test_eeg_engine_parity.py::test_both_generators_give_the_same_session_readings",
    ),
    "fluctara.api.v1.healthanalyticscompat": (
        "tests/integration/test_healthanalytics_compat_routes.py::TestEngineParity::"
        "test_both_implementations_assess_the_same_risk",
    ),
    "fluctara.api.v1.wellnessaicompat.state": (
        "tests/integration/test_wellnessai_engine_parity.py::"
        "test_python_and_the_engine_score_every_type_alike",
    ),
    "fluctara.audio.stateful_dsp": (
        "tests/unit/test_stateful_dsp.py::test_python_floor_equals_the_installed_engine",
    ),
    "fluctara.audio.synthesizer": (
        "tests/integration/test_audio_quality_oracle.py::"
        "test_rust_and_numpy_binaural_paths_share_quality_semantics",
    ),
    "fluctara.causal.native": (
        "tests/unit/test_causal_native.py::"
        "test_backend_selection_proves_python_rust_parity_or_explicit_absence",
    ),
    "fluctara.coherencehealing.simulator": (
        "tests/unit/test_coherencehealing_simulator.py::TestModelIdentityAndRustParity::"
        "test_pure_python_lcg_determinism_and_rust_500_step_parity",
    ),
    "fluctara.cymatics.generator": (
        "tests/unit/test_cymatics_generator_engine_parity.py::"
        "test_both_implementations_generate_the_same_pattern",
    ),
    "fluctara.devices.wearables_compat_bridges.apple_watch": (
        "tests/unit/test_wearables_compat_service_helpers.py::TestModuleLevelHelpers::"
        "test_mean_python_fallback",
        "tests/unit/test_wearables_compat_service_helpers.py::TestModuleLevelHelpers::"
        "test_mean_compiled_engine",
    ),
    "fluctara.dp": ("tests/unit/test_dp.py::test_the_python_floor_and_the_engine_agree",),
    "fluctara.federated.aggregation": (
        "tests/unit/test_federated_aggregation_engine_parity.py::"
        "test_negligible_noise_releases_the_same_clipped_mean",
        "tests/unit/test_federated_aggregation_engine_parity.py::"
        "test_both_implementations_refuse_the_same_privacy_parameters",
    ),
    "fluctara.intelligence.adaptive": (
        "tests/unit/test_bayesian_optimizer_engine_parity.py::"
        "test_both_implementations_suggest_the_same_parameters",
    ),
    "fluctara.intelligence.adaptive_compat": (
        "tests/unit/test_adaptive_compat.py::test_python_scores_equal_the_compiled_engine",
    ),
    "fluctara.intelligence.adaptive_session_compat": (
        "tests/unit/test_adaptive_session_compat_engine.py::test_the_python_mean_and_the_engine_agree",
    ),
    "fluctara.intelligence.correlation": (
        "tests/unit/test_correlation_engine_parity.py::"
        "test_both_implementations_report_the_same_correlations",
    ),
    "fluctara.intelligence.discovery": (
        "tests/unit/test_wave3_discovery.py::test_the_python_floor_and_the_engine_agree",
    ),
    "fluctara.intelligence.dose_response": (
        "tests/unit/test_rust_parity.py::TestDoseResponseParity::test_parity_with_python",
    ),
    "fluctara.intelligence.effectiveness": (
        "tests/unit/test_effectiveness.py::test_the_python_floor_and_the_engine_agree",
    ),
    "fluctara.intelligence.monitor": (
        "tests/unit/test_monitor_engine_parity.py::"
        "test_both_implementations_report_the_same_trends",
    ),
    "fluctara.intelligence.optimizer": (
        "tests/unit/test_optimizer_ucb_parity.py::test_equal_rewards_choose_the_same_arms",
        "tests/unit/test_optimizer_ucb_parity.py::test_strongly_negative_rewards_choose_the_same_arms",
    ),
    "fluctara.intelligence.sensor_fusion": (
        "tests/unit/test_sensor_fusion.py::TestRustPythonParity::test_fused_value_parity",
    ),
    "fluctara.intelligence.session_predictor": (
        "tests/unit/test_session_predictor_engine_parity.py::"
        "test_both_implementations_predict_and_learn_alike",
    ),
    "fluctara.intelligence.washout": (
        "tests/unit/test_rust_parity_wired.py::TestWashoutParity::test_parity_with_python_fallback",
    ),
    "fluctara.middleware.input_validator": (
        "tests/unit/test_rust_parity.py::TestInputValidationParity::"
        "test_rust_and_python_scanners_agree",
    ),
    "fluctara.protocols.breath_pacer": (
        "tests/unit/test_breath_pacer.py::TestCoherenceComputation::test_rust_and_python_agree",
    ),
    "fluctara.protocols.breath_pacer_compat": (
        "tests/unit/test_breath_pacer_compat_phases.py::"
        "test_both_implementations_agree_on_every_catalogue_pattern",
    ),
    "fluctara.protocols.cross_modal": (
        "tests/unit/test_cross_modal_engine_parity.py::"
        "test_the_phase_lock_loop_applies_the_same_corrections",
        "tests/unit/test_cross_modal_engine_parity.py::test_the_phase_locking_value_is_the_same",
    ),
    "fluctara.protocols.generator": (
        "tests/unit/test_protocols_generator.py::TestNumpyFallbackPath::"
        "test_rust_and_numpy_share_structure",
    ),
    "fluctara.protocols.iaf": (
        "tests/unit/test_iaf.py::TestNumpyDetectFallback::test_rust_numpy_peak_parity",
    ),
    "fluctara.protocols.theta_gamma": (
        "tests/unit/test_theta_gamma_engine_parity.py::"
        "test_both_implementations_measure_the_same_coupling",
    ),
    "fluctara.sacredgeometry.visualizer": (
        "tests/unit/test_sacredgeometry_visualizer.py::"
        "test_python_geometry_fallbacks_match_rust_shapes",
    ),
    "fluctara.scpn.bridge": (
        "tests/integration/test_scpn_bridge_runtime.py::"
        "test_compiled_kuramoto_bridge_runtime_and_fallback_parity",
    ),
    "fluctara.stats": (
        "tests/unit/test_stats_engine_parity.py::test_both_implementations_give_the_same_value",
    ),
    "fluctara.temporal.analyzer": (
        "tests/unit/test_temporal_analyzer.py::TestRustPythonParity::"
        "test_detect_cycles_shared_fields_parity",
    ),
    "fluctara.voice.commands": (
        "tests/unit/test_voice.py::test_the_python_matcher_and_the_engine_agree",
    ),
    "fluctara.voiceai.suite": (
        "tests/unit/test_voiceai_suite.py::TestNumpyFallbackPath::"
        "test_soundscape_rust_numpy_key_parity",
    ),
    "fluctara.wellnessai.suite": (
        "tests/unit/test_wellnessai_suite.py::TestRiskAssessor::"
        "test_quick_risk_score_rust_python_parity",
    ),
}

#: Modules that refuse to run without the engine, with tests that prove the refusal.
ENGINE_REQUIRED: dict[str, tuple[str, ...]] = {
    "fluctara.biometrics.processing": (
        "tests/unit/test_biometric_engine_installation.py::TestRequireRustGuard::"
        "test_require_rust_raises_when_unavailable",
    ),
    "fluctara.entrainment.runner": (
        "tests/unit/test_protocol_runner_requires_rust.py::TestProtocolRunnerRequiresRust::"
        "test_require_rust_raises_with_named_message",
    ),
    "fluctara.evs.scorer": (
        "tests/unit/test_evs_scorer_requires_rust.py::TestEVSScorerRequiresRust::"
        "test_require_rust_raises_with_named_message",
    ),
    "fluctara.scpn.ssgf": (
        "tests/integration/test_ssgf_without_rust.py::"
        "test_constructor_fails_closed_when_the_compiled_engine_is_absent",
    ),
}


def _tracked(prefix: str) -> list[str]:
    """Return the tracked Python files under ``prefix``; the scan never reads untracked files."""
    listed = subprocess.run(
        ["git", "ls-files", prefix], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [path for path in listed if path.endswith(".py")]


def _defines_engine_flag(source: str) -> bool:
    """Say whether ``source`` assigns ``_HAS_RUST`` at module level, also inside ``try``/``if``."""
    pending = list(ast.parse(source).body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Try):
            pending += node.body + node.orelse + node.finalbody
            pending += [statement for handler in node.handlers for statement in handler.body]
        elif isinstance(node, ast.If):
            pending += node.body + node.orelse
        elif isinstance(node, ast.Assign):
            if any(
                isinstance(target, ast.Name) and target.id == "_HAS_RUST" for target in node.targets
            ):
                return True
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "_HAS_RUST"
        ):
            return True
    return False


def _module_name(path: str) -> str:
    """Return the dotted module name of a tracked ``src/`` path."""
    dotted = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
    return dotted.removesuffix(".__init__")


def _dual_modules() -> set[str]:
    """Return every tracked package module that defines ``_HAS_RUST``."""
    return {
        _module_name(path)
        for path in _tracked("src/fluctara")
        if _defines_engine_flag((ROOT / path).read_text(encoding="utf-8"))
    }


def _test_nodes(source: str) -> set[str]:
    """Return the test node names a test module defines: ``name`` or ``Class::name``."""
    nodes: set[str] = set()
    pending: list[tuple[str, ast.stmt]] = [("", statement) for statement in ast.parse(source).body]
    while pending:
        owner, node = pending.pop()
        if isinstance(node, ast.If):
            pending += [(owner, statement) for statement in node.body + node.orelse]
        elif isinstance(node, ast.ClassDef) and not owner:
            pending += [(node.name, statement) for statement in node.body]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
            "test_"
        ):
            nodes.add(f"{owner}::{node.name}" if owner else node.name)
    return nodes


def _imports_module(source: str, module: str) -> bool:
    """Say whether ``source`` imports ``module`` itself or names from it, at any depth."""
    package, _, name = module.rpartition(".")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import) and any(alias.name == module for alias in node.names):
            return True
        if isinstance(node, ast.ImportFrom):
            if node.module == module:
                return True
            if node.module == package and any(alias.name == name for alias in node.names):
                return True
    return False


def test_the_scan_reads_flags_where_modules_set_them() -> None:
    """Module-level, ``try`` and ``if`` assignments count; nested or attribute ones do not."""
    assert _defines_engine_flag("_HAS_RUST = True\n")
    assert _defines_engine_flag(
        "try:\n    import x\n    _HAS_RUST = True\nexcept ImportError:\n    pass\n"
    )
    assert _defines_engine_flag("if True:\n    _HAS_RUST: bool = False\n")
    assert not _defines_engine_flag("def f():\n    _HAS_RUST = True\n")
    assert not _defines_engine_flag("class C:\n    _HAS_RUST = True\n")
    assert not _defines_engine_flag("module._HAS_RUST = True\n")


def test_every_module_with_an_engine_path_names_its_proof() -> None:
    """The inventory lists exactly the tracked modules that define ``_HAS_RUST``."""
    discovered = _dual_modules()
    assert len(discovered) >= 40, "the scan found too few modules; it is not reading the tree"
    assert not PARITY.keys() & ENGINE_REQUIRED.keys()
    listed = PARITY.keys() | ENGINE_REQUIRED.keys()
    assert sorted(discovered - listed) == [], "add the test that proves each new module"
    assert sorted(listed - discovered) == [], "remove modules that no longer have an engine path"


def test_every_named_proof_exists_and_imports_its_module() -> None:
    """Each named test is defined in its tracked file, and that file imports the module."""
    tracked = set(_tracked("tests"))
    problems = []
    for module, nodes in {**PARITY, **ENGINE_REQUIRED}.items():
        assert nodes, module
        for node in nodes:
            path, _, name = node.partition("::")
            if path not in tracked:
                problems.append(f"{node}: file is not tracked")
                continue
            source = (ROOT / path).read_text(encoding="utf-8")
            if name not in _test_nodes(source):
                problems.append(f"{node}: no such test")
            if not _imports_module(source, module):
                problems.append(f"{node}: does not import {module}")
    assert problems == []
