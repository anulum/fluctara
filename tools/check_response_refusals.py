# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API refusal checks
"""Reject exception diagnostics in HTTP responses, including shared error translators."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "fluctara" / "api"

# Only reviewed domain errors can publish their own text. A matching suffix,
# a third-party exception or a mixed catch is insufficient.
REVIEWED = frozenset(
    [
        "fluctara.advancedai.suite.NumericHintRefusal",
        "fluctara.api.v1.audio_render_queue.RenderRequestRefused",
        "fluctara.api.v1.optical.OpticalRouteRefusal",
        "fluctara.api.v1.research_bids.BidsExportRouteRefusal",
        "fluctara.audio.chaos.ChaosDivergence",
        "fluctara.audio.quality.AudioQualityViolation",
        "fluctara.audio.soundscape_library.SoundscapeSourceNotFoundError",
        "fluctara.billing.grant_authority_store.GrantConflict",
        "fluctara.billing.listening_store.ListeningDenied",
        "fluctara.billing.resource_execution.ResourcePending",
        "fluctara.billing.resource_ledger.ResourceCapacityExceeded",
        "fluctara.billing.resource_ledger.ResourceConflict",
        "fluctara.claims.policy.ClaimPolicyViolation",
        "fluctara.claims.store.ClaimIdempotencyConflict",
        "fluctara.claims.store.ClaimRevisionConflict",
        "fluctara.clinicalvalidation.research_export_compat.ResearchExportRefusal",
        "fluctara.clinicalvalidation.statistics_inputs.StatisticsInputError",
        "fluctara.coherencehealing.simulator.UnknownHealingTargetError",
        "fluctara.collab.orm_workspace.CollabForbidden",
        "fluctara.collab.orm_workspace.CollabRefused",
        "fluctara.commerce.delivery.DeliveryConflictError",
        "fluctara.commerce.delivery.DeliveryGoneError",
        "fluctara.commerce.delivery.DeliveryNotFoundError",
        "fluctara.commerce.delivery.DeliveryRangeError",
        "fluctara.commerce.purchase_access.PurchaseAccessConflict",
        "fluctara.commerce.purchase_access.PurchaseAccessError",
        "fluctara.commerce.purchase_access.PurchaseAccessGone",
        "fluctara.commerce.purchase_access.PurchaseAccessNotFound",
        "fluctara.commerce.purchase_access.PurchaseAccessRangeError",
        "fluctara.commerce.store.CommerceConflictError",
        "fluctara.commerce.store.CommerceNotFoundError",
        "fluctara.commerce.store.CommerceTransitionError",
        "fluctara.context.store.ContextConflictError",
        "fluctara.context.store.ContextNotFoundError",
        "fluctara.context.store.ContextPolicyError",
        "fluctara.cosmic.lab_store.LabConflictError",
        "fluctara.cosmic.lab_store.LabNotFoundError",
        "fluctara.cosmic.lab_store.LabPolicyError",
        "fluctara.cymatics.cards.PrivateDataLeakError",
        "fluctara.cymatics.cards.ResonanceCardParameterRefusal",
        "fluctara.devices.capability.CapabilityConflictError",
        "fluctara.devices.capability.CapabilityNotFoundError",
        "fluctara.devices.capability.CapabilityUnavailableError",
        "fluctara.devices.compatibility_feedback.ConsumerOutputConflictError",
        "fluctara.devices.compatibility_feedback.ConsumerOutputNotFoundError",
        "fluctara.devices.errors.DeviceNotIntegratedError",
        "fluctara.devices.errors.LocalHardwareRuntimeRequiredError",
        "fluctara.devices.visual_dose.VisualCalibrationConflictError",
        "fluctara.devices.visual_dose.VisualCalibrationNotFoundError",
        "fluctara.devices.wearables_compat_bridges.terra.WebhookConfigurationError",
        "fluctara.entrainment.runner.UnknownProtocolError",
        "fluctara.evidence.delivery.IdempotencyConflict",
        "fluctara.evidence.delivery.UnknownDeliveryChannel",
        "fluctara.evidence.graph.EvidenceIdempotencyConflict",
        "fluctara.evidence.graph.EvidenceRevisionConflict",
        "fluctara.evidence_findings.service.FindingSourceNotFoundError",
        "fluctara.evidence_findings.store.FindingConflictError",
        "fluctara.evidence_findings.store.FindingLimitError",
        "fluctara.evidence_findings.store.FindingNotFoundError",
        "fluctara.experiments.persistence.StudyConflictError",
        "fluctara.experiments.persistence.StudyNotFoundError",
        "fluctara.federated.refusals.FederatedRefusal",
        "fluctara.federated.refusals.FederatedUpdateShapeError",
        "fluctara.health_data.consent.ConsentRefused",
        "fluctara.health_data.observations.ObservationRefused",
        "fluctara.history.store.HistoryConflictError",
        "fluctara.history.store.HistoryNotFoundError",
        "fluctara.history.store.HistoryPolicyError",
        "fluctara.intelligence.adaptive_session_compat.AdaptiveSessionNotFoundError",
        "fluctara.intelligence.adaptive_session_compat.AdaptiveSessionRefusal",
        "fluctara.intelligence.continuous_monitor_compat.MonitorLimitError",
        "fluctara.intelligence.continuous_monitor_compat.SessionNotFoundError",
        "fluctara.lif.LIFSimulationRefused",
        "fluctara.marketplace.developer_terms.UnknownDeveloperTierError",
        "fluctara.notifications.channel_policy.NotificationChannelPolicyViolation",
        "fluctara.ops.observability.OperationalConflict",
        "fluctara.ops.observability.OperationalNotFound",
        "fluctara.outcomes.registry.OutcomeRegistryConflictError",
        "fluctara.outcomes.registry.OutcomeRegistryNotFoundError",
        "fluctara.personalization.calibration_passport.CalibrationPassportConflictError",
        "fluctara.personalization.calibration_passport.CalibrationReferenceNotFoundError",
        "fluctara.personalization.constraint_candidate_store.ConstraintCandidateBindingError",
        "fluctara.personalization.constraint_candidate_store.ConstraintCandidateConflictError",
        "fluctara.personalization.constraint_candidate_store.ConstraintCandidateNotFoundError",
        "fluctara.personalization.constraint_compiler.PersonalConstraintCompilationError",
        "fluctara.platform.passkey_aaguid.PasskeyAttestationPolicyError",
        "fluctara.profiles.store.ProfileConflictError",
        "fluctara.profiles.store.ProfileNotFoundError",
        "fluctara.profiles.store.ProfilePolicyError",
        "fluctara.programmes.store.ProgrammeConflictError",
        "fluctara.programmes.store.ProgrammeNotFoundError",
        "fluctara.programmes.store.ProgrammeTransitionError",
        "fluctara.protocol_compiler.ProtocolCompilationError",
        "fluctara.protocolgen.blueprints.InvalidDuration",
        "fluctara.qualification.measure_pipeline.MeasureQualificationConflictError",
        "fluctara.qualification.measure_pipeline.MeasureQualificationNotFoundError",
        "fluctara.qualification.measure_pipeline.MeasureQualificationTransitionError",
        "fluctara.qualification.registry.QualificationConflictError",
        "fluctara.qualification.registry.QualificationNotFoundError",
        "fluctara.qualification.registry.QualificationTransitionError",
        "fluctara.rewards.listening.RestDayLimitError",
        "fluctara.scpn.kuramoto_compiler.CompiledKuramotoRefusalError",
        "fluctara.scpn.refusals.SCPNParameterRefusal",
        "fluctara.sessions.orchestrator.SessionStateConflict",
        "fluctara.sleep.observations.SleepRecordConflict",
        "fluctara.sleep.tmr.ArousalCooldownActiveError",
        "fluctara.temporal.segments.TemporalChannelLimitError",
        "fluctara.temporal.segments.TemporalStreamRetiredError",
        "fluctara.visualization.vocabulary.VocabularyError",
        "fluctara.wellness.fixed_weight_rules.UnknownScoreTypeError",
        "fluctara.wellness.questionnaires.scoring.QuestionnaireUnavailableError",
        "fluctara.wellness.questionnaires.scoring.ResponseError",
    ]
)


def _types(node: ast.expr | None, names: dict[str, set[str]]) -> set[str]:
    """Resolve a catch tuple or union without importing runtime dependencies."""
    if isinstance(node, ast.Name):
        return names.get(node.id, {node.id})
    if isinstance(node, ast.Tuple):
        return {name for item in node.elts for name in _types(item, names)}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _types(node.left, names) | _types(node.right, names)
    return {"unknown"}


def _bindings(tree: ast.Module, module: str) -> dict[str, set[str]]:
    """Index imports, local exception classes and module-level type aliases."""
    names: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.setdefault(alias.asname or alias.name, set()).add(
                    f"{node.module}.{alias.name}"
                )
        elif isinstance(node, ast.ClassDef):
            names[node.name] = {f"{module}.{node.name}"}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and isinstance(
            statement.value, (ast.BinOp, ast.Tuple)
        ):
            for target in statement.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = _types(statement.value, names)
    return names


def _guard(node: ast.expr, name: str) -> ast.expr | None:
    """Return the type checked by a positive isinstance condition."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "isinstance"
        and len(node.args) == 2
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == name
    ):
        return node.args[1]
    return None


def _rendered(node: ast.AST) -> str | None:
    """Find the object rendered by str, repr, format or an interpolated field."""
    if isinstance(node, ast.FormattedValue):
        value = node.value
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"str", "repr", "format"}
        and node.args
    ):
        value = node.args[0]
    else:
        return None
    return value.id if isinstance(value, ast.Name) else None


class _Audit(ast.NodeVisitor):
    """Track exception bindings within their own handlers and narrowed branches."""

    def __init__(self, tree: ast.Module, module: str) -> None:
        self.names = _bindings(tree, module)
        self.errors: dict[str, set[str]] = {}
        self.findings: list[str] = []

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Include error translators as well as handlers inside routes."""
        previous = self.errors
        self.errors = {}
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            types = _types(arg.annotation, self.names)
            if arg.arg in {"exc", "exception", "error", "err", "failure"} or any(
                t.endswith(("Error", "Exception")) for t in types
            ):
                self.errors[arg.arg] = types
        for statement in node.body:
            self.visit(statement)
        self.errors = previous

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        """Restrict a caught name to its handler."""
        previous = self.errors.copy()
        if node.name:
            self.errors[node.name] = _types(node.type, self.names)
        for statement in node.body:
            self.visit(statement)
        self.errors = previous

    def visit_If(self, node: ast.If) -> None:
        """Handle positive type checks and branches that return or raise."""
        previous = self.errors.copy()
        self.visit(node.test)
        remaining = previous.copy()
        for name, types in previous.items():
            guard = _guard(node.test, name)
            if guard:
                narrowed = _types(guard, self.names)
                self.errors[name] = narrowed
                remaining[name] = types - narrowed
        for statement in node.body:
            self.visit(statement)
        self.errors = remaining
        for statement in node.orelse:
            self.visit(statement)
        if not isinstance(node.body[-1], (ast.Return, ast.Raise)):
            self.errors = previous

    def visit_Assign(self, node: ast.Assign) -> None:
        """Follow exception aliases before a later conversion."""
        self.generic_visit(node)
        if isinstance(node.value, ast.Name) and node.value.id in self.errors:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.errors[target.id] = self.errors[node.value.id]

    def visit_Call(self, node: ast.Call) -> None:
        """Leave logging arguments local and inspect other conversions."""
        if isinstance(node.func, ast.Attribute) and node.func.attr in {
            "warning",
            "debug",
            "info",
            "exception",
            "error",
            "critical",
        }:
            return
        self._check(node)
        self.generic_visit(node)

    def visit_FormattedValue(self, node: ast.FormattedValue) -> None:
        """Check f-strings even when the message is assembled before the response."""
        self._check(node)
        self.generic_visit(node)

    def _check(self, node: ast.Call | ast.FormattedValue) -> None:
        """Report each unreviewed member of the caught type."""
        name = _rendered(node)
        if name and (unsafe := self.errors.get(name, set()) - REVIEWED):
            self.findings.append(f"{node.lineno}: {name} renders {', '.join(sorted(unsafe))}")


def check(root: Path) -> list[str]:
    """Inspect API source without executing any route."""
    files = sorted(root.rglob("*.py"))
    if not files:
        return [f"No API sources found in {root}"]
    findings: list[str] = []
    for path in files:
        relative = path.relative_to(root)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        audit = _Audit(tree, "fluctara.api." + ".".join(relative.with_suffix("").parts))
        audit.visit(tree)
        findings.extend(f"{relative}:{item}" for item in audit.findings)
    return findings


if __name__ == "__main__":
    problems = check(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT)
    for problem in problems:
        print(problem)
    raise SystemExit(bool(problems))
