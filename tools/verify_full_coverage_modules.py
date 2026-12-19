#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enforce the 100 % coverage floor on graduated module groups
"""Check that every graduated module group reaches 100.00% combined coverage.

This tool replaces the historical inline shell block in
``.github/workflows/ci-coverage-evidence.yml``. It loads the combined
``.coverage`` database once and evaluates every graduated module group against
the 100.00% statement-and-branch floor, reporting every failing or unmatched
group in a single pass.
"""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

import coverage
from coverage.exceptions import CoverageException
from coverage.results import should_fail_under

#: Decimal precision matching ``[tool.coverage.report]`` in ``pyproject.toml``.
PRECISION: Final[int] = 2

#: Exact coverage floor required for every graduated module group.
REQUIRED_FLOOR: Final[float] = 100.0

#: Default combined coverage database assembled by ``coverage combine``.
DEFAULT_DATA_FILE: Final[Path] = Path(".coverage")

#: Ordered graduated module groups held at 100.00% statement and branch coverage.
FULL_COVERAGE_GROUPS: Final[tuple[tuple[str, ...], ...]] = (
    (
        "src/fluctara/contracts/studio_export.py",
        "src/fluctara/api/v1/studio_exports.py",
        "src/fluctara/privacy/processing_retirement.py",
        "src/fluctara/studio/export_*.py",
    ),
    ("benchmarks/benchmark_ssgf.py",),
    ("src/fluctara/api/v1/advancedaicompat/state.py",),
    ("src/fluctara/api/v1/braincoach.py",),
    ("src/fluctara/api/v1/biometrics.py",),
    ("src/fluctara/ws/notifications.py",),
    ("src/fluctara/api/v1/body_profiles.py",),
    ("src/fluctara/api/v1/bodyatlas.py",),
    ("src/fluctara/api/v1/discovery.py",),
    (
        "src/fluctara/ops/user_statistics.py",
        "src/fluctara/api/v1/public_statistics.py",
        "src/fluctara/db/orm/user_statistics.py",
    ),
    ("src/fluctara/api/v1/legacy_api_policy.py",),
    ("src/fluctara/api/v1/surface_ledger.py",),
    ("src/fluctara/api/v1/surface_ledger_*.py",),
    ("src/fluctara/api/v1/eeg.py",),
    ("src/fluctara/api/v1/entrainment.py",),
    ("src/fluctara/api/v1/progress.py",),
    ("src/fluctara/platform/capability_policy.py",),
    ("src/fluctara/api/v1/rewards.py",),
    ("src/fluctara/api/v1/hrvextras.py",),
    (
        "src/fluctara/spaceweather/*.py",
        "src/fluctara/api/v1/spaceweather.py",
        "src/fluctara/api/v1/spaceweatheralerts.py",
        "src/fluctara/api/v1/orchestrator.py",
        "src/fluctara/sessions/orchestrator.py",
    ),
    ("src/fluctara/api/v1/lif.py",),
    ("src/fluctara/api/v1/predictor.py",),
    ("src/fluctara/audio/chaos.py",),
    ("src/fluctara/biometrics/processing.py",),
    ("src/fluctara/collab/orm_workspace.py",),
    ("src/fluctara/api/v1/context_profiles.py",),
    ("src/fluctara/context/contracts.py",),
    ("src/fluctara/contracts/consumer_output.py",),
    ("src/fluctara/contracts/edge_sync.py",),
    ("src/fluctara/edge_runtime/*.py",),
    (
        "src/fluctara/contracts/recovery.py",
        "src/fluctara/ops/recovery_bundle.py",
        "src/fluctara/ops/recovery_sources.py",
        "src/fluctara/ops/recovery_restore.py",
        "src/fluctara/ops/recovery_reconciliation.py",
    ),
    ("src/fluctara/content/library.py",),
    ("src/fluctara/db/__init__.py",),
    ("src/fluctara/db/migrations/env.py",),
    ("src/fluctara/db/repository.py",),
    ("src/fluctara/db/migrations/versions/a7b8c9d0e1f2_drop_questionnaire_session_fk.py",),
    ("src/fluctara/devices/neuro/synthetic.py",),
    ("src/fluctara/enterprise/suite.py",),
    ("src/fluctara/entrainment/runner.py",),
    ("src/fluctara/embed/session.py",),
    ("src/fluctara/evs/scorer.py",),
    ("src/fluctara/federated/aggregation.py",),
    ("src/fluctara/rewards/*.py",),
    ("src/fluctara/immersive/compat.py",),
    ("src/fluctara/intelligence/adaptive.py",),
    ("src/fluctara/intelligence/correlation.py",),
    ("src/fluctara/intelligence/dose_persistence.py",),
    ("src/fluctara/intelligence/dose_response.py",),
    ("src/fluctara/intelligence/dose_response_advisor.py",),
    ("src/fluctara/intelligence/exposure_priors.py",),
    ("src/fluctara/intelligence/monitor.py",),
    ("src/fluctara/intelligence/optimizer.py",),
    ("src/fluctara/intelligence/session_context.py",),
    ("src/fluctara/intelligence/session_predictor.py",),
    ("src/fluctara/intelligence/washout.py",),
    ("src/fluctara/middleware/frontend_compat.py",),
    ("src/fluctara/middleware/input_validator.py",),
    ("src/fluctara/middleware/security_headers.py",),
    ("src/fluctara/multitenant/suite.py",),
    ("src/fluctara/personalization/questionnaire.py",),
    ("src/fluctara/personalization/research_params.py",),
    ("src/fluctara/platform/orm_onboarding.py",),
    ("src/fluctara/platform/refresh_store.py",),
    ("src/fluctara/profiles/contracts.py",),
    ("src/fluctara/protocols/theta_gamma.py",),
    ("src/fluctara/research/export.py",),
    ("src/fluctara/sacredgeometry/visualizer.py",),
    ("src/fluctara/scpn/bridge.py",),
    ("src/fluctara/api/v1/programmes.py",),
    ("src/fluctara/programmes/youtube_preview.py",),
    ("src/fluctara/programmes/authenticity.py",),
    ("src/fluctara/programmes/creator_pipeline.py",),
    ("src/fluctara/api/v1/presets.py",),
    ("src/fluctara/api/v1/wellnessai.py",),
    ("src/fluctara/api/v1/ssgf.py",),
    ("src/fluctara/api/v1/ssgf_workspace.py", "src/fluctara/scpn/ssgf_workspace.py"),
    (
        "src/fluctara/scpn/ssgf_contract.py",
        "src/fluctara/scpn/ssgf_types.py",
        "src/fluctara/ws/ssgf.py",
    ),
    ("src/fluctara/scpn/ssgf.py",),
    ("src/fluctara/stats.py",),
    ("src/fluctara/temporal/__init__.py",),
    ("src/fluctara/ws/entrainment.py",),
    ("src/fluctara/ws/breath_pacer.py",),
    ("src/fluctara/ws/cymatics.py",),
    ("src/fluctara/ws/orchestrator.py",),
    ("src/fluctara/ws/vibrana.py",),
    ("src/fluctara/api/v1/order_checkout.py",),
    ("src/fluctara/api/v1/purchase_access.py",),
    ("src/fluctara/commerce/fulfilment.py",),
    ("src/fluctara/commerce/object_storage.py",),
    ("src/fluctara/commerce/checkout_endpoints.py", "src/fluctara/commerce/provider.py"),
    ("src/fluctara/api/v1/billing.py",),
    ("src/fluctara/webhooks/__init__.py", "src/fluctara/webhooks/replay_store.py"),
    ("src/fluctara/api/v1/evs.py", "src/fluctara/platform/account_state.py"),
    ("src/fluctara/billing/stripe_provider.py",),
    (
        "src/fluctara/api/v1/deps.py",
        "src/fluctara/api/v1/advancedaicompat/routes.py",
        "src/fluctara/api/v1/advancedaicompat/models.py",
        "src/fluctara/api/v1/wellnessaicompat/routes.py",
        "src/fluctara/api/v1/wellnessaicompat/models.py",
        "src/fluctara/api/v1/analyticscompat/routes.py",
        "src/fluctara/api/v1/analyticscompat/aliases.py",
    ),
    (
        "src/fluctara/api/v1/coachcompat/models.py",
        "src/fluctara/api/v1/coachcompat/state.py",
        "src/fluctara/api/v1/coachcompat/v2_routes.py",
        "src/fluctara/api/v1/coachcompat/v3_routes.py",
        "src/fluctara/api/v1/predictive.py",
    ),
    (
        "src/fluctara/sessions/models.py",
        "src/fluctara/sessions/orchestrator.py",
        "src/fluctara/api/v1/orchestrator.py",
        "src/fluctara/ws/orchestrator.py",
    ),
    (
        "src/fluctara/predictive/metrics.py",
        "src/fluctara/predictive/trends.py",
        "src/fluctara/predictive/health.py",
        "src/fluctara/predictive/orm_store.py",
    ),
    ("src/fluctara/commerce/purchase_access.py",),
    ("src/fluctara/config.py",),
    ("src/fluctara/contracts/checkout.py",),
    ("src/fluctara/contracts/purchase_access.py",),
    ("src/fluctara/db/migrations/versions/c2d3e4f5a6b7_add_passwordless_purchase_access.py",),
    ("src/fluctara/db/models.py",),
    ("src/fluctara/db/orm/commerce.py",),
    ("src/fluctara/contracts/outcome_registry.py",),
    ("src/fluctara/outcomes/__init__.py",),
    ("src/fluctara/outcomes/registry.py",),
    ("src/fluctara/api/v1/outcome_registry.py",),
    ("src/fluctara/db/orm/research.py",),
    ("src/fluctara/db/migrations/versions/c5d6e7f8a9b0_add_outcome_registry.py",),
    ("src/fluctara/contracts/self_tracking_study.py",),
    ("src/fluctara/contracts/self_tracking_results.py",),
    ("src/fluctara/experiments/assignment.py",),
    ("src/fluctara/experiments/analysis.py",),
    ("src/fluctara/experiments/eligibility.py",),
    ("src/fluctara/experiments/persistence.py",),
    ("src/fluctara/experiments/store.py",),
    ("src/fluctara/api/v1/experiment_studio.py",),
    ("src/fluctara/db/migrations/versions/e7f8a9b0c1d2_add_self_tracking_studies.py",),
    ("src/fluctara/contracts/measure_qualification.py",),
    ("src/fluctara/qualification/registry.py",),
    ("src/fluctara/qualification/policy.py",),
    ("src/fluctara/qualification/persistence.py",),
    ("src/fluctara/qualification/measure_pipeline.py",),
    ("src/fluctara/api/v1/measure_qualification.py",),
    ("src/fluctara/db/orm/measure_qualification.py",),
    ("src/fluctara/db/migrations/versions/d6e7f8a9b0c1_add_measure_qualification.py",),
    ("src/fluctara/contracts/timing_qualification.py",),
    ("src/fluctara/timing/__init__.py",),
    ("src/fluctara/timing/analysis.py",),
    ("src/fluctara/timing/registry.py",),
    ("src/fluctara/causal/__init__.py",),
    ("src/fluctara/causal/adaptation.py",),
    ("src/fluctara/causal/analysis_data.py",),
    ("src/fluctara/causal/assignment.py",),
    ("src/fluctara/causal/calibration.py",),
    ("src/fluctara/causal/contracts.py",),
    ("src/fluctara/causal/estimation.py",),
    ("src/fluctara/causal/integrity.py",),
    ("src/fluctara/causal/native.py",),
    ("src/fluctara/causal/results.py",),
    ("src/fluctara/causal/sensitivity.py",),
    ("src/fluctara/contracts/audio_routing.py",),
    ("src/fluctara/audio/routing_measurement.py",),
    ("src/fluctara/ops/audio_routing_probe.py",),
    ("src/fluctara/mail/bootstrap.py",),
    ("src/fluctara/privacy/rights.py", "src/fluctara/privacy/_rights_*.py"),
    ("src/fluctara/privacy/adapters.py", "src/fluctara/billing/resource_queue.py"),
    ("src/fluctara/devices/catalog.py", "src/fluctara/devices/orchestrator.py"),
    (
        "src/fluctara/devices/wearables_compat.py",
        "src/fluctara/api/v1/wearablescompat/*.py",
        "src/fluctara/devices/wearables_compat_bridges/*.py",
        "src/fluctara/devices/provider_integration.py",
    ),
    (
        "src/fluctara/hardwarev2/wearables.py",
        "src/fluctara/hardwarev2/__init__.py",
        "src/fluctara/api/v1/hardwarev2.py",
        "src/fluctara/api/v1/hardwarev2compat.py",
    ),
    (
        "src/fluctara/api/v1/focuscalmcompat.py",
        "src/fluctara/api/v1/apollocompat.py",
        "src/fluctara/api/v1/devicescompat.py",
    ),
    ("src/fluctara/api/v1/eeg.py", "src/fluctara/api/v1/eeg_compat.py"),
    (
        "src/fluctara/api/v1/cgmreports.py",
        "src/fluctara/api/v1/cgmcompat.py",
        "src/fluctara/api/v1/cgmreportcompat.py",
        "src/fluctara/devices/metabolic/cgm_reports.py",
    ),
    (
        "src/fluctara/api/v1/audio_accounting.py",
        "src/fluctara/api/v1/audio_render_queue.py",
        "src/fluctara/billing/resource_dispatcher.py",
        "src/fluctara/billing/resource_execution.py",
        "src/fluctara/billing/resource_results.py",
    ),
    (
        "src/fluctara/audio/pcm_stream.py",
        "src/fluctara/audio/block_render.py",
        "src/fluctara/audio/carrier_mix.py",
        "src/fluctara/audio/rhythm_delivery.py",
        "src/fluctara/sacredgeometry/vibrana_audio.py",
        "src/fluctara/api/v1/vibrana.py",
        "src/fluctara/protocols/protocol_generator_audio.py",
        "src/fluctara/protocols/clinical_protocol_audio.py",
        "src/fluctara/protocols/clinical_protocols_compat.py",
        "src/fluctara/api/v1/clinicalprotocolscompat.py",
        "src/fluctara/audio/stateful_dsp.py",
        "src/fluctara/voiceai/soundscape_audio.py",
        "src/fluctara/voiceai/compat.py",
        "src/fluctara/api/v1/aivoicecompat.py",
        "src/fluctara/sleep/sleep_audio.py",
        "src/fluctara/sleep/advanced_sleep_compat.py",
        "src/fluctara/api/v1/advancedsleepcompat.py",
        "src/fluctara/expansion/clinical_expansion_audio.py",
        "src/fluctara/expansion/clinical_expansion_compat.py",
        "src/fluctara/api/v1/clinicalexpansioncompat.py",
        "src/fluctara/immersive/immersive_audio.py",
        "src/fluctara/immersive/compat.py",
        "src/fluctara/api/v1/immersivecompat.py",
        "src/fluctara/audio/lut_oscillator.py",
        "src/fluctara/audio/lut_mixer.py",
        "src/fluctara/audio/zip_stream.py",
        "src/fluctara/audio/generator_streams.py",
        "src/fluctara/generation/multi_carrier_audio.py",
        "src/fluctara/generation/multi_channel_audio.py",
        "src/fluctara/api/v1/generationcompat.py",
        "src/fluctara/api/v1/adaptiveprotocolcompat.py",
        "src/fluctara/intelligence/adaptive_persistence.py",
        "src/fluctara/mail/inbound.py",
        "src/fluctara/mail/inbound_store.py",
        "src/fluctara/mail/sqlite_store.py",
        "src/fluctara/intelligence/continuous_monitor_compat.py",
        "src/fluctara/api/v1/monitorcompat.py",
        "src/fluctara/protocols/templates.py",
        "src/fluctara/protocols/stream_cache.py",
        "src/fluctara/api/v1/stream.py",
        "src/fluctara/sacredgeometry/accounts.py",
        "src/fluctara/api/v1/vibranaentrainmentcompat.py",
        "src/fluctara/cosmic/ephemeris.py",
        "src/fluctara/cosmic/ephemeris_data.py",
        "src/fluctara/cosmic/astrology.py",
        "src/fluctara/cosmic/realtime.py",
        "src/fluctara/cosmic/_realtime_weather.py",
        "src/fluctara/cosmic/transits.py",
        "src/fluctara/api/v1/cgp.py",
        "src/fluctara/api/v1/cosmic.py",
        "src/fluctara/cosmic/sky.py",
        "src/fluctara/cosmic/cgp.py",
        "src/fluctara/cosmic/catalogue.py",
        "src/fluctara/cosmic/geometry.py",
        "src/fluctara/api/v1/cosmiccompat.py",
        "src/fluctara/api/v1/cosmic_sky.py",
        "src/fluctara/learn/*.py",
        "src/fluctara/api/v1/learn.py",
    ),
    (
        "src/fluctara/personalization/substitution_atlas.py",
        "src/fluctara/personalization/substitution_contracts.py",
        "src/fluctara/personalization/substitution_selection.py",
    ),
    (
        "src/fluctara/contracts/evidence_findings.py",
        "src/fluctara/evidence_findings/*.py",
        "src/fluctara/api/v1/evidence_findings.py",
        "src/fluctara/api/v1/registry.py",
        "src/fluctara/db/models.py",
        "src/fluctara/db/orm/evidence_findings.py",
        "src/fluctara/db/migrations/versions/f8a9b0c1d2e3_add_evidence_findings.py",
        "src/fluctara/config.py",
    ),
    (
        "src/fluctara/sleep/suite.py",
        "src/fluctara/sleep/orm_store.py",
        "src/fluctara/sleep/observations.py",
        "src/fluctara/sleep/clock_rules.py",
        "src/fluctara/api/v1/sleep.py",
    ),
)


def _check_one_group(reader: coverage.Coverage, group: tuple[str, ...]) -> str | None:
    """Evaluate one module group against the 100.00% coverage floor.

    Parameters
    ----------
    reader : coverage.Coverage
        A loaded coverage instance backed by the combined data file.
    group : tuple[str, ...]
        One or more repository-relative file or glob patterns passed to ``--include``.

    Returns
    -------
    str | None
        A diagnostic containing the missing-lines table or coverage error when the
        group fails, or ``None`` when it reaches 100.00%.
    """
    label = ",".join(group)
    buffer = io.StringIO()
    try:
        total = reader.report(
            include=list(group),
            show_missing=True,
            precision=PRECISION,
            file=buffer,
        )
    except CoverageException as exc:
        return f"{label}: {exc}"
    if should_fail_under(total, REQUIRED_FLOOR, PRECISION):
        return f"{label} fell below 100.00% ({total:.2f}%):\n{buffer.getvalue().rstrip()}"
    return None


def verify_groups(
    data_file: Path = DEFAULT_DATA_FILE,
    groups: Sequence[tuple[str, ...]] = FULL_COVERAGE_GROUPS,
    *,
    config_file: bool | str = True,
) -> list[str]:
    """Verify every configured module group in ``data_file`` reaches 100.00%.

    Parameters
    ----------
    data_file : Path
        Combined ``.coverage`` SQLite database to inspect.
    groups : Sequence[tuple[str, ...]]
        Ordered collection of pattern tuples, each evaluated as one ``--include`` set.
    config_file : bool | str
        Passed directly to :class:`coverage.Coverage`; ``True`` loads ``pyproject.toml``.

    Returns
    -------
    list[str]
        One diagnostic per failing or unmatched group, empty when every group passes.
    """
    if not data_file.is_file():
        return [f"coverage data file is missing: {data_file}"]
    if not groups:
        return ["no full-coverage module groups configured"]
    reader = coverage.Coverage(data_file=str(data_file), config_file=config_file)
    reader.load()
    failures: list[str] = []
    for group in groups:
        failure = _check_one_group(reader, group)
        if failure is not None:
            failures.append(failure)
    return failures


def _build_parser() -> argparse.ArgumentParser:
    """Construct the command-line parser for the full-coverage gate.

    Returns
    -------
    argparse.ArgumentParser
        Configured parser accepting ``--data-file`` and ``--config-file``.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-file",
        type=Path,
        default=DEFAULT_DATA_FILE,
        help="Path to the combined .coverage SQLite file (default: .coverage).",
    )
    parser.add_argument(
        "--config-file",
        type=Path,
        default=None,
        help="Optional explicit coverage configuration file (default: pyproject.toml).",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    groups: Sequence[tuple[str, ...]] = FULL_COVERAGE_GROUPS,
) -> int:
    """Run the 100.00% graduated module coverage check from the command line.

    Parameters
    ----------
    argv : Sequence[str] | None
        Optional command-line arguments; ``sys.argv[1:]`` when ``None``.
    groups : Sequence[tuple[str, ...]]
        Ordered collection of module pattern tuples to verify against 100.00%.

    Returns
    -------
    int
        ``0`` when every configured group reaches 100.00%, ``1`` otherwise.
    """
    args = _build_parser().parse_args(argv)
    config_arg: bool | str = True if args.config_file is None else str(args.config_file)
    failures = verify_groups(args.data_file, groups, config_file=config_arg)
    if failures:
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1
    print(f"Verified {len(groups)} full-coverage module groups at 100.00%.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
