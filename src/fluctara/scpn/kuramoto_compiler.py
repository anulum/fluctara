# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data-Compiled Conduction-Delayed Kuramoto-Sakaguchi-PRC Compiler
"""Compile SHA-256-attested Kuramoto-Sakaguchi-PRC programs from priors and calibration.

This module translates neuro-autonomic structural priors, optional personal
calibration anchors, and empirical connectivity summaries into validated
``fluctara.compiled-kuramoto-program.v1`` artefacts consumed identically by
``fluctara_physics::CompiledKuramotoV1`` (native Rust), ``RustCompiledKuramoto``
(PyO3), ``WasmCompiledKuramoto`` (WebAssembly), and :class:`ReferenceCompiledKuramotoV1`
(pure-Python reference verifier).

All generated programs and simulation trajectories represent mathematical
oscillator hypotheses; they do not measure biological tissue or establish
therapeutic efficacy.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.contracts.calibration_passport import CalibrationPassport
    from fluctara.privacy.rights import RightsJobStore

COMPILED_KURAMOTO_MODEL_NAME: Final = "fluctara.compiled-kuramoto-sakaguchi-prc"
COMPILED_KURAMOTO_MODEL_VERSION: Final = "1.0.0"
COMPILED_KURAMOTO_SCHEMA_V1: Final = "fluctara.compiled-kuramoto-program.v1"
CONNECTOME_PRIOR_SCHEMA_V1: Final = "fluctara.neuro-autonomic-connectome-prior.v1"
CONNECTOME_PRIOR_V1_SHA256: Final = (
    "8c503782f8d0a5d448d7d8ceeef4a70b87cd77dc11a97e8178e1f73f13b89a0f"
)
FREQUENCY_RECIPE_V1: Final = "klimesch-1999-genus-smr-hrv.v1"

MIN_OSCILLATORS: Final = 2
MAX_OSCILLATORS: Final = 64
MAX_STIMULUS_CHANNELS: Final = 16
MAX_OBSERVATION_CHANNELS: Final = 64
MAX_HISTORY_STEPS: Final = 4096
MAX_COUPLING_RAD_S: Final = 50.0
MAX_DELAY_S: Final = 0.250
MAX_NOISE_SIGMA: Final = 20.0
MIN_DT_S: Final = 1.0e-5
MAX_DT_S: Final = 0.050
MAX_OMEGA_RAD_S: Final = 2_000.0
MAX_SHRINKAGE_LAMBDA: Final = 0.85

PrcKindLiteral = Literal["type_i", "type_ii"]
OscillatorRoleLiteral = Literal["slow_oscillation", "theta", "gamma", "respiratory"]
ObjectiveLiteral = Literal["phase_synchronisation", "cluster_desynchronisation"]
EstimatorLiteral = Literal["wpli", "icoh", "psi"]

_VALID_OSCILLATOR_ROLES: Final = frozenset({"slow_oscillation", "theta", "gamma", "respiratory"})
_DEFAULT_CONNECTOME_NODE_ROLES: Final[dict[str, OscillatorRoleLiteral]] = {
    "auditory_belt_assoc": "gamma",
    "hippocampal_theta": "theta",
    "respiratory_pacer": "respiratory",
}

_PRIOR_PATH: Final = (
    Path(__file__).resolve().parent / "data/neuro_autonomic_connectome_prior_v1.json"
)
_SHA256_RE: Final = re.compile(r"^[0-9a-f]{64}$")
_SEED_DECIMAL_RE: Final = re.compile(r"^[0-9]{1,20}$")
_MAX_UINT64: Final = (1 << 64) - 1


class CompiledKuramotoRefusalError(ValueError):
    """Caller-safe validation refusal raised when a compiler input violates bounds."""


def _validate_sha256_hex(value: object, name: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise CompiledKuramotoRefusalError(
            f"{name} must be a 64-character lowercase hexadecimal digest"
        )
    return value


def _validate_record_id(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise CompiledKuramotoRefusalError(f"{name} must be a non-empty identifier")
    return value.strip()


def parse_seed_decimal(value: object) -> int:
    """Parse and validate a canonical unsigned 64-bit decimal seed string.

    Parameters
    ----------
    value : object
        Decimal digit string in ``[0, 18446744073709551615]``.

    Returns
    -------
    int
        Parsed non-negative 64-bit integer seed.

    Raises
    ------
    CompiledKuramotoRefusalError
        If ``value`` is not a digit string or exceeds ``2**64 - 1``.
    """
    if not isinstance(value, str) or not _SEED_DECIMAL_RE.fullmatch(value):
        raise CompiledKuramotoRefusalError(
            "seed_decimal must be an unsigned 64-bit decimal integer string"
        )
    parsed = int(value, 10)
    if parsed > _MAX_UINT64:
        raise CompiledKuramotoRefusalError(
            "seed_decimal must be an unsigned 64-bit decimal integer string"
        )
    return parsed


def resolve_seed_value(
    seed: object,
    seed_decimal: object | None,
    *,
    seed_explicit: bool = False,
) -> int:
    """Resolve ``seed`` and optional ``seed_decimal`` without silent precedence ambiguity.

    Parameters
    ----------
    seed : object
        Integer seed field (defaults to ``42`` when ``seed_explicit`` is ``False``).
    seed_decimal : object | None
        Optional lossless decimal string representation of a 64-bit unsigned seed.
    seed_explicit : bool
        Whether the caller explicitly supplied ``seed`` alongside ``seed_decimal``.

    Returns
    -------
    int
        Validated unsigned 64-bit integer seed.

    Raises
    ------
    CompiledKuramotoRefusalError
        The supplied seed representations conflict or are invalid.
    """
    checked_int = _non_negative_int(seed, "seed", _MAX_UINT64)
    if seed_decimal is None:
        return checked_int
    parsed_dec = parse_seed_decimal(seed_decimal)
    if seed_explicit and parsed_dec != checked_int:
        raise CompiledKuramotoRefusalError("seed and seed_decimal must agree when both are set")
    return parsed_dec


def _finite_number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise CompiledKuramotoRefusalError(f"{name} must be a finite number")
    try:
        out = float(value)
    except OverflowError as exc:
        raise CompiledKuramotoRefusalError(f"{name} must be a finite number") from exc
    if not math.isfinite(out):
        raise CompiledKuramotoRefusalError(f"{name} must be a finite number")
    return out


def _bounded_float(value: object, name: str, lo: float, hi: float) -> float:
    num = _finite_number(value, name)
    if num < lo or num > hi:
        raise CompiledKuramotoRefusalError(f"{name} must be within [{lo}, {hi}]")
    return num


def _non_negative_int(value: object, name: str, upper: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CompiledKuramotoRefusalError(f"{name} must be a non-negative integer")
    if upper is not None and value > upper:
        raise CompiledKuramotoRefusalError(f"{name} must be at most {upper}")
    return value


def _wrap_tau(angle: float) -> float:
    rem = math.fmod(angle, math.tau)
    if rem < 0.0:
        shifted = rem + math.tau
        return 0.0 if shifted >= math.tau else shifted
    return rem


@dataclass(frozen=True)
class ServerCalibrationAttestation:
    """Server-verified measurement provenance from an account's CalibrationPassport.

    Attributes
    ----------
    passport_sha256 : str
        Canonical 64-character lowercase SHA-256 digest of the account's current
        server-owned ``CalibrationPassport`` revision.
    iaf_provenance : str
        Server-stored IAF provenance tag (only ``"measured_eeg"`` qualifies).
    iaf_source_record_id : str
        Server-owned EEG IAF measurement record identifier.
    breath_resonance_provenance : str
        Server-stored breathing resonance provenance tag (only
        ``"measured_hrv_sweep"`` qualifies).
    breath_resonance_source_record_id : str
        Server-owned completed HRV resonance sweep record identifier.
    """

    passport_sha256: str
    iaf_provenance: str
    iaf_source_record_id: str
    breath_resonance_provenance: str
    breath_resonance_source_record_id: str


@dataclass(frozen=True)
class AccountCalibrationSnapshot:
    """Server-owned per-account calibration snapshot resolved at compile time."""

    passport_sha256: str
    iaf_hz: float | None = None
    iaf_provenance: str | None = None
    iaf_source_record_id: str | None = None
    breath_resonance_hz: float | None = None
    breath_resonance_provenance: str | None = None
    breath_resonance_source_record_id: str | None = None
    left_ear_sl_gain: float | None = None
    right_ear_sl_gain: float | None = None
    cluster_focus_hz: float | None = None


@dataclass(frozen=True)
class CalibrationInput:
    """Personal frequency and gain anchors for :class:`KuramotoProtocolCompiler`.

    Attributes
    ----------
    iaf_hz : float | None
        Individual Alpha Frequency in `[6.0, 14.0]` Hz (`None` selects the 10.0 Hz default).
    smr_hz : float | None
        Sensorimotor rhythm centre frequency in `[12.0, 15.0]` Hz (`None` -> 13.5 Hz).
    gamma_hz : float | None
        Gamma sensory entrainment frequency in `[30.0, 80.0]` Hz (`None` -> 40.0 Hz).
    respiratory_resonance_hz : float | None
        Cardiorespiratory resonance rate in `[0.05, 0.25]` Hz (`None` -> 0.10 Hz).
    resting_heart_rate_hz : float | None
        Resting cardiac rate in `[0.5, 3.5]` Hz (`None` -> 1.10 Hz).
    left_ear_sl_gain : float
        Normalised left-ear sensation-level gain scalar in `[0.1, 2.0]`.
    right_ear_sl_gain : float
        Normalised right-ear sensation-level gain scalar in `[0.1, 2.0]`.
    cluster_focus_hz : float | None
        Optional narrowband cluster natural rate in `[1.0, 250.0]` Hz used when
        compiling a `cluster_desynchronisation` objective.
    attestation : ServerCalibrationAttestation | None
        Optional server-owned :class:`ServerCalibrationAttestation`. Client-typed
        numbers carry ``attestation=None`` and never set ``calibrated=True``.
    """

    iaf_hz: float | None = None
    smr_hz: float | None = None
    gamma_hz: float | None = None
    respiratory_resonance_hz: float | None = None
    resting_heart_rate_hz: float | None = None
    left_ear_sl_gain: float = 1.0
    right_ear_sl_gain: float = 1.0
    cluster_focus_hz: float | None = None
    attestation: ServerCalibrationAttestation | None = None


_PassportLoader = Callable[[str], AccountCalibrationSnapshot | None]
_passport_loader: _PassportLoader | None = None


def register_calibration_passport_loader(loader: _PassportLoader | None) -> None:
    """Register or clear an isolated test override for passport snapshot lookup."""
    global _passport_loader
    _passport_loader = loader


def snapshot_from_calibration_passport(
    passport: CalibrationPassport,
) -> AccountCalibrationSnapshot:
    """Project a stored :class:`CalibrationPassport` into compiler anchor fields.

    Parameters
    ----------
    passport : CalibrationPassport
        Server-stored owner-scoped calibration passport revision.

    Returns
    -------
    AccountCalibrationSnapshot
        Compiler-ready snapshot preserving exact measurement provenance and
        symmetric relative per-ear linear gains when bilateral hearing thresholds
        are present.
    """
    comp = passport.components
    left_gain: float | None = None
    right_gain: float | None = None
    if comp.hearing is not None:
        left_vals = [t.threshold_dbfs for t in comp.hearing.thresholds if t.ear == "left"]
        right_vals = [t.threshold_dbfs for t in comp.hearing.thresholds if t.ear == "right"]
        if left_vals and right_vals:
            mean_left = sum(left_vals) / len(left_vals)
            mean_right = sum(right_vals) / len(right_vals)
            half_diff_db = 0.5 * (mean_left - mean_right)
            left_gain = min(2.0, max(0.1, 10.0 ** (half_diff_db / 20.0)))
            right_gain = min(2.0, max(0.1, 10.0 ** (-half_diff_db / 20.0)))

    return AccountCalibrationSnapshot(
        passport_sha256=passport.passport_sha256,
        iaf_hz=comp.iaf.iaf_hz if comp.iaf is not None else None,
        iaf_provenance=comp.iaf.provenance.value if comp.iaf is not None else None,
        iaf_source_record_id=comp.iaf.source_record_id if comp.iaf is not None else None,
        breath_resonance_hz=(
            comp.breath_resonance.frequency_hz if comp.breath_resonance is not None else None
        ),
        breath_resonance_provenance=(
            comp.breath_resonance.provenance.value if comp.breath_resonance is not None else None
        ),
        breath_resonance_source_record_id=(
            comp.breath_resonance.source_record_id if comp.breath_resonance is not None else None
        ),
        left_ear_sl_gain=left_gain,
        right_ear_sl_gain=right_gain,
    )


def load_authorized_calibration_snapshot(
    user_id: str,
    *,
    db: Session | None = None,
    rights_store: RightsJobStore | None = None,
) -> AccountCalibrationSnapshot | None:
    """Load ``user_id``'s passport snapshot only when ``PUR-PERSONALISE`` ``USE`` is allowed.

    Parameters
    ----------
    user_id : str
        Authenticated account identifier.
    db : Session | None
        Optional SQLAlchemy session passed to :class:`CalibrationPassportService`.
    rights_store : RightsJobStore | None
        Optional privacy-rights store (`get_rights_store()` when omitted).

    Returns
    -------
    AccountCalibrationSnapshot | None
        Snapshot when ``PUR-PERSONALISE`` ``USE`` is permitted and a passport
        revision exists; ``None`` otherwise.
    """
    if _passport_loader is not None:
        return _passport_loader(user_id)

    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.personalization.calibration_passport import CalibrationPassportService
    from fluctara.privacy.registry import ProcessingAction, notice_version_for
    from fluctara.privacy.rights import ProcessingGate

    store = get_rights_store() if rights_store is None else rights_store
    decision = ProcessingGate(store).check(
        user_id,
        "PUR-PERSONALISE",
        notice_version_for("PUR-PERSONALISE"),
        ProcessingAction.USE,
        requested_subject_id=user_id,
    )
    if not decision.allowed:
        return None
    passport = CalibrationPassportService(db).current(user_id)
    if passport is None:
        return None
    return snapshot_from_calibration_passport(passport)


def resolve_account_calibration(
    user_id: str,
    *,
    db: Session | None = None,
    rights_store: RightsJobStore | None = None,
    iaf_hz: float | None = None,
    smr_hz: float | None = None,
    gamma_hz: float | None = None,
    respiratory_resonance_hz: float | None = None,
    resting_heart_rate_hz: float | None = None,
    left_ear_sl_gain: float | None = None,
    right_ear_sl_gain: float | None = None,
    cluster_focus_hz: float | None = None,
) -> CalibrationInput:
    """Merge caller-entered anchors with ``PUR-PERSONALISE``-gated passport records.

    Typed ``iaf_hz`` or ``respiratory_resonance_hz`` values act strictly as
    user-entered anchors. ``attestation`` is attached only when ``PUR-PERSONALISE``
    ``USE`` is permitted, the server holds both ``measured_eeg`` IAF and
    ``measured_hrv_sweep`` breathing resonance with non-empty ``source_record_id``s
    for ``user_id``, and neither value was overridden with a differing typed number.
    """
    snap = load_authorized_calibration_snapshot(user_id, db=db, rights_store=rights_store)
    eff_iaf = iaf_hz if iaf_hz is not None else (snap.iaf_hz if snap is not None else None)
    eff_resp = (
        respiratory_resonance_hz
        if respiratory_resonance_hz is not None
        else (snap.breath_resonance_hz if snap is not None else None)
    )
    eff_left = (
        left_ear_sl_gain
        if left_ear_sl_gain is not None
        else (
            snap.left_ear_sl_gain if snap is not None and snap.left_ear_sl_gain is not None else 1.0
        )
    )
    eff_right = (
        right_ear_sl_gain
        if right_ear_sl_gain is not None
        else (
            snap.right_ear_sl_gain
            if snap is not None and snap.right_ear_sl_gain is not None
            else 1.0
        )
    )
    eff_cluster = (
        cluster_focus_hz
        if cluster_focus_hz is not None
        else (snap.cluster_focus_hz if snap is not None else None)
    )

    attestation: ServerCalibrationAttestation | None = None
    if (
        snap is not None
        and snap.iaf_hz is not None
        and snap.iaf_provenance == "measured_eeg"
        and snap.iaf_source_record_id
        and snap.breath_resonance_hz is not None
        and snap.breath_resonance_provenance == "measured_hrv_sweep"
        and snap.breath_resonance_source_record_id
        and (iaf_hz is None or abs(iaf_hz - snap.iaf_hz) <= 1.0e-9)
        and (
            respiratory_resonance_hz is None
            or abs(respiratory_resonance_hz - snap.breath_resonance_hz) <= 1.0e-9
        )
    ):
        attestation = ServerCalibrationAttestation(
            passport_sha256=snap.passport_sha256,
            iaf_provenance=snap.iaf_provenance,
            iaf_source_record_id=snap.iaf_source_record_id,
            breath_resonance_provenance=snap.breath_resonance_provenance,
            breath_resonance_source_record_id=snap.breath_resonance_source_record_id,
        )

    return CalibrationInput(
        iaf_hz=eff_iaf,
        smr_hz=smr_hz,
        gamma_hz=gamma_hz,
        respiratory_resonance_hz=eff_resp,
        resting_heart_rate_hz=resting_heart_rate_hz,
        left_ear_sl_gain=eff_left,
        right_ear_sl_gain=eff_right,
        cluster_focus_hz=eff_cluster,
        attestation=attestation,
    )


@dataclass(frozen=True)
class EmpiricalConnectivitySummary:
    r"""Observed functional connectivity summary blended with the structural prior.

    Attributes
    ----------
    estimator : EstimatorLiteral
        Connectivity estimator kind: undirected ``"wpli"`` / ``"icoh"`` (requiring a
        symmetric matrix in `[0, 1]`) or directed ``"psi"`` (Phase Slope Index in
        `[-1, 1]`, where positive `weights[dst][src]` denotes `src -> dst` flow).
    weights : Sequence[Sequence[float]]
        Square $N \times N$ connectivity matrix with zero diagonal.
    effective_samples : float
        Effective number of independent epochs $n_{\text{eff}} \ge 0$.
    prior_pseudocount : float
        Shrinkage pseudocount $n_0 > 0$ controlling prior retention.
    """

    estimator: EstimatorLiteral
    weights: Sequence[Sequence[float]]
    effective_samples: float
    prior_pseudocount: float = 60.0


@dataclass(frozen=True)
class CustomStructuralPrior:
    r"""Caller-supplied structural connectivity and conduction-length or delay matrices.

    Attributes
    ----------
    node_names : Sequence[str]
        Non-empty oscillator labels of length $N \in [2, 64]$.
    band_anchors : Sequence[str]
        Band anchor tag per node (`"theta"`, `"alpha"`, `"smr"`, `"gamma"`,
        `"respiratory"`, `"cardiac"`, or `"cluster"`).
    prc_kinds : Sequence[PrcKindLiteral]
        PRC family (`"type_i"` or `"type_ii"`) per node.
    weights : Sequence[Sequence[float]]
        Non-negative $N \times N$ structural matrix (`weights[dst][src]` for `src -> dst`).
    delays_s : Sequence[Sequence[float]]
        Non-negative $N \times N$ conduction delays in `[0, 0.25]` seconds.
    illustrative : bool
        `False` only when derived from measured empirical tractography/latency data;
        defaults to `True`.
    node_roles : Sequence[OscillatorRoleLiteral | None] | None
        Optional per-oscillator closed-loop rhythm roles of length $N$ (`"slow_oscillation"`,
        `"theta"`, `"gamma"`, `"respiratory"`, or `None`). At most one oscillator may declare
        each role; omitting `node_roles` leaves the compiled network untagged for closed-loop
        role lookup.
    """

    node_names: Sequence[str]
    band_anchors: Sequence[str]
    prc_kinds: Sequence[PrcKindLiteral]
    weights: Sequence[Sequence[float]]
    delays_s: Sequence[Sequence[float]]
    illustrative: bool = True
    node_roles: Sequence[OscillatorRoleLiteral | None] | None = None


def load_connectome_prior_v1(path: Path = _PRIOR_PATH) -> dict[str, Any]:
    """Load and SHA-256-verify the committed 16-parcel neuro-autonomic connectome prior.

    Parameters
    ----------
    path : Path
        Filesystem path to ``neuro_autonomic_connectome_prior_v1.json``.

    Returns
    -------
    dict[str, Any]
        Parsed and integrity-verified prior dictionary.

    Raises
    ------
    CompiledKuramotoRefusalError
        If the file is missing, corrupted, or fails SHA-256 verification.
    """
    if not path.is_file():
        raise CompiledKuramotoRefusalError("connectome prior data file is unavailable")
    raw = path.read_bytes()
    if path == _PRIOR_PATH:
        digest = hashlib.sha256(raw).hexdigest()
        if digest != CONNECTOME_PRIOR_V1_SHA256:
            raise CompiledKuramotoRefusalError("connectome prior checksum verification failed")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CompiledKuramotoRefusalError("connectome prior JSON is malformed") from exc
    if not isinstance(parsed, dict) or parsed.get("schema") != CONNECTOME_PRIOR_SCHEMA_V1:
        raise CompiledKuramotoRefusalError("connectome prior schema version is unsupported")
    return parsed


def compute_program_sha256(program_payload: Mapping[str, Any]) -> str:
    """Compute the canonical 64-char SHA-256 digest of a v1 compiled program mapping.

    Parameters
    ----------
    program_payload : Mapping[str, Any]
        Serialisable program dictionary (`program_sha256` is normalised to `""`
        prior to hashing so the digest is idempotent).

    Returns
    -------
    str
        Lowercase 64-character hexadecimal SHA-256 digest.
    """
    normalised = dict(program_payload)
    normalised["program_sha256"] = ""
    canonical_bytes = json.dumps(
        normalised,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical_bytes).hexdigest()


def verify_program_sha256(program_payload: Mapping[str, Any]) -> bool:
    """Return whether ``program_payload['program_sha256']`` matches its canonical digest."""
    claimed = program_payload.get("program_sha256")
    if not isinstance(claimed, str) or len(claimed) != 64:
        return False
    return compute_program_sha256(program_payload) == claimed


@dataclass(frozen=True)
class CompiledKuramotoArtifact:
    """Immutable compiled program wrapper with canonical JSON serialisation."""

    payload: dict[str, Any]
    program_sha256: str
    calibrated: bool
    illustrative: bool

    def to_json(self) -> str:
        """Serialise the compiled program as deterministic compact UTF-8 JSON."""
        return json.dumps(
            self.payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )


class KuramotoProtocolCompiler:
    """Compile SHA-256-attested ``fluctara.compiled-kuramoto-program.v1`` artefacts."""

    @staticmethod
    def _resolve_band_frequencies(
        calibration: CalibrationInput | None,
    ) -> tuple[
        dict[str, float],
        bool,
        float,
        float,
        tuple[str | None, str | None, str | None],
    ]:
        cal = calibration or CalibrationInput()
        iaf = 10.0 if cal.iaf_hz is None else _bounded_float(cal.iaf_hz, "iaf_hz", 6.0, 14.0)
        smr = 13.5 if cal.smr_hz is None else _bounded_float(cal.smr_hz, "smr_hz", 12.0, 15.0)
        gamma = (
            40.0 if cal.gamma_hz is None else _bounded_float(cal.gamma_hz, "gamma_hz", 30.0, 80.0)
        )
        resp = (
            0.10
            if cal.respiratory_resonance_hz is None
            else _bounded_float(
                cal.respiratory_resonance_hz, "respiratory_resonance_hz", 0.04, 0.26
            )
        )
        cardiac = (
            1.10
            if cal.resting_heart_rate_hz is None
            else _bounded_float(cal.resting_heart_rate_hz, "resting_heart_rate_hz", 0.5, 3.5)
        )
        left_gain = _bounded_float(cal.left_ear_sl_gain, "left_ear_sl_gain", 0.1, 2.0)
        right_gain = _bounded_float(cal.right_ear_sl_gain, "right_ear_sl_gain", 0.1, 2.0)
        cluster_hz = (
            gamma
            if cal.cluster_focus_hz is None
            else _bounded_float(cal.cluster_focus_hz, "cluster_focus_hz", 1.0, 250.0)
        )
        theta = max(3.5, iaf - 5.0)
        passport_meta: tuple[str | None, str | None, str | None] = (None, None, None)
        is_calibrated = False
        if cal.attestation is not None:
            p_sha = _validate_sha256_hex(cal.attestation.passport_sha256, "passport_sha256")
            iaf_rec = _validate_record_id(
                cal.attestation.iaf_source_record_id, "iaf_source_record_id"
            )
            breath_rec = _validate_record_id(
                cal.attestation.breath_resonance_source_record_id,
                "breath_resonance_source_record_id",
            )
            if (
                cal.iaf_hz is not None
                and cal.respiratory_resonance_hz is not None
                and cal.attestation.iaf_provenance == "measured_eeg"
                and cal.attestation.breath_resonance_provenance == "measured_hrv_sweep"
            ):
                is_calibrated = True
                passport_meta = (p_sha, iaf_rec, breath_rec)
        bands = {
            "theta": theta,
            "alpha": iaf,
            "smr": smr,
            "gamma": gamma,
            "respiratory": resp,
            "cardiac": cardiac,
            "cluster": cluster_hz,
        }
        return bands, is_calibrated, left_gain, right_gain, passport_meta

    @staticmethod
    def _validate_node_roles(
        raw_roles: Sequence[OscillatorRoleLiteral | None] | None,
        n: int,
    ) -> list[OscillatorRoleLiteral | None]:
        if raw_roles is None:
            return []
        if len(raw_roles) != n:
            raise CompiledKuramotoRefusalError("node_roles length must match node_names length")
        seen: set[str] = set()
        resolved: list[OscillatorRoleLiteral | None] = []
        for entry in raw_roles:
            if entry is None:
                resolved.append(None)
                continue
            if entry not in _VALID_OSCILLATOR_ROLES:
                raise CompiledKuramotoRefusalError("unsupported oscillator role label")
            if entry in seen:
                raise CompiledKuramotoRefusalError(
                    "node_roles must not assign the same role to multiple oscillators"
                )
            seen.add(entry)
            resolved.append(entry)
        return resolved

    @staticmethod
    def _extract_prior_matrices(
        custom_prior: CustomStructuralPrior | None,
        axon_velocity_m_s: float,
    ) -> tuple[
        list[str],
        list[OscillatorRoleLiteral | None],
        list[str],
        list[PrcKindLiteral],
        list[list[float]],
        list[list[float]],
        bool,
    ]:
        vel = _bounded_float(axon_velocity_m_s, "axon_velocity_m_s", 1.0, 50.0)
        if custom_prior is not None:
            n = len(custom_prior.node_names)
            if n < MIN_OSCILLATORS or n > MAX_OSCILLATORS:
                raise CompiledKuramotoRefusalError("oscillator count must be between 2 and 64")
            names = [str(x).strip() for x in custom_prior.node_names]
            if any(not x for x in names):
                raise CompiledKuramotoRefusalError("node_names must contain non-empty labels")
            node_roles = KuramotoProtocolCompiler._validate_node_roles(custom_prior.node_roles, n)
            if len(custom_prior.band_anchors) != n or len(custom_prior.prc_kinds) != n:
                raise CompiledKuramotoRefusalError(
                    "band_anchors and prc_kinds must match node_names length"
                )
            anchors = [str(a) for a in custom_prior.band_anchors]
            if any(
                a not in {"theta", "alpha", "smr", "gamma", "respiratory", "cardiac", "cluster"}
                for a in anchors
            ):
                raise CompiledKuramotoRefusalError("unsupported band_anchor label")
            prcs: list[PrcKindLiteral] = []
            for p in custom_prior.prc_kinds:
                if p not in ("type_i", "type_ii"):
                    raise CompiledKuramotoRefusalError("prc_kinds must be type_i or type_ii")
                prcs.append(p)
            if len(custom_prior.weights) != n or len(custom_prior.delays_s) != n:
                raise CompiledKuramotoRefusalError("custom prior matrices must have shape n x n")
            c_mat = [[0.0] * n for _ in range(n)]
            d_mat = [[0.0] * n for _ in range(n)]
            for dst in range(n):
                if len(custom_prior.weights[dst]) != n or len(custom_prior.delays_s[dst]) != n:
                    raise CompiledKuramotoRefusalError(
                        "custom prior matrices must have shape n x n"
                    )
                for src in range(n):
                    w = _bounded_float(
                        custom_prior.weights[dst][src],
                        "custom_prior.weights",
                        0.0,
                        MAX_COUPLING_RAD_S,
                    )
                    d = _bounded_float(
                        custom_prior.delays_s[dst][src],
                        "custom_prior.delays_s",
                        0.0,
                        MAX_DELAY_S,
                    )
                    if src == dst and w != 0.0:
                        raise CompiledKuramotoRefusalError(
                            "self-coupling diagonal weights must be zero"
                        )
                    c_mat[dst][src] = w
                    d_mat[dst][src] = 0.0 if src == dst else d
            return names, node_roles, anchors, prcs, c_mat, d_mat, bool(custom_prior.illustrative)

        doc = load_connectome_prior_v1()
        nodes = doc["nodes"]
        n = len(nodes)
        names = [str(node["id"]) for node in nodes]
        default_roles: list[OscillatorRoleLiteral | None] = [
            _DEFAULT_CONNECTOME_NODE_ROLES.get(name) for name in names
        ]
        node_roles = default_roles
        anchors = [str(node["band_anchor"]) for node in nodes]
        prcs = [node["prc_kind"] for node in nodes]
        c_mat = [[0.0] * n for _ in range(n)]
        d_mat = [[0.0] * n for _ in range(n)]
        mm_per_s = vel * 1_000.0
        for tract in doc["symmetric_cortical_tracts"]:
            u = int(tract["u"])
            v = int(tract["v"])
            w = float(tract["weight"])
            delay = min(MAX_DELAY_S, float(tract["tract_length_mm"]) / mm_per_s)
            c_mat[u][v] = w
            c_mat[v][u] = w
            d_mat[u][v] = delay
            d_mat[v][u] = delay
        for link in doc["autonomic_directed_links"]:
            src = int(link["src"])
            dst = int(link["dst"])
            c_mat[dst][src] = float(link["weight"])
            d_mat[dst][src] = min(MAX_DELAY_S, float(link["delay_s"]))
        return names, node_roles, anchors, prcs, c_mat, d_mat, bool(doc["illustrative"])

    @staticmethod
    def _apply_empirical_shrinkage(
        c_mat: list[list[float]],
        structural_gain: float,
        empirical: EmpiricalConnectivitySummary | None,
        empirical_gain: float,
    ) -> list[list[float]]:
        n = len(c_mat)
        k0 = _bounded_float(structural_gain, "structural_gain", 0.0, MAX_COUPLING_RAD_S)
        k1 = _bounded_float(empirical_gain, "empirical_gain", 0.0, MAX_COUPLING_RAD_S)
        if empirical is None:
            return [
                [
                    0.0 if src == dst else min(MAX_COUPLING_RAD_S, k0 * c_mat[dst][src])
                    for src in range(n)
                ]
                for dst in range(n)
            ]

        if empirical.estimator not in ("wpli", "icoh", "psi"):
            raise CompiledKuramotoRefusalError("estimator must be one of wpli, icoh, or psi")
        n_eff = _bounded_float(empirical.effective_samples, "effective_samples", 0.0, 1.0e9)
        n0 = _bounded_float(empirical.prior_pseudocount, "prior_pseudocount", 1.0e-3, 1.0e9)
        lam = min(MAX_SHRINKAGE_LAMBDA, n_eff / (n_eff + n0))

        if len(empirical.weights) != n or any(len(row) != n for row in empirical.weights):
            raise CompiledKuramotoRefusalError("empirical weights must have shape n x n")

        w_emp = [[0.0] * n for _ in range(n)]
        lo_bound = -1.0 if empirical.estimator == "psi" else 0.0
        for dst in range(n):
            for src in range(n):
                val = _bounded_float(
                    empirical.weights[dst][src],
                    "empirical.weights",
                    lo_bound,
                    1.0,
                )
                if src == dst and val != 0.0:
                    raise CompiledKuramotoRefusalError("empirical diagonal weights must be zero")
                w_emp[dst][src] = val

        if empirical.estimator in ("wpli", "icoh"):
            for i in range(n):
                for j in range(i + 1, n):
                    if abs(w_emp[i][j] - w_emp[j][i]) > 1.0e-9:
                        raise CompiledKuramotoRefusalError(
                            "wpli and icoh are undirected estimators and require "
                            "a symmetric connectivity matrix"
                        )

        blended = [[0.0] * n for _ in range(n)]
        for dst in range(n):
            for src in range(n):
                if src == dst:
                    continue
                directed_emp = max(0.0, w_emp[dst][src])
                raw_k = (1.0 - lam) * k0 * c_mat[dst][src] + lam * k1 * directed_emp
                blended[dst][src] = max(0.0, min(MAX_COUPLING_RAD_S, raw_k))
        return blended

    @classmethod
    def compile(
        cls,
        *,
        objective: ObjectiveLiteral = "phase_synchronisation",
        dt_s: float = 0.001,
        seed: int = 42,
        structural_gain: float = 1.2,
        empirical_gain: float = 2.0,
        noise_sigma: float = 0.20,
        phase_frustration_rad: float = 0.05,
        axon_velocity_m_s: float = 7.5,
        stimulus_drive: float = 0.65,
        stimulus_gain_rad_s: float = 3.5,
        calibration: CalibrationInput | None = None,
        empirical_summary: EmpiricalConnectivitySummary | None = None,
        custom_prior: CustomStructuralPrior | None = None,
        target_indices: Sequence[int] | None = None,
        cluster_indices: Sequence[int] | None = None,
        plasticity_enabled: bool | None = None,
        plasticity_eta: float = 0.5,
        plasticity_decay: float = 0.35,
        metastability_window: int = 64,
    ) -> CompiledKuramotoArtifact:
        r"""Compile a deterministic, SHA-256-attested ``CompiledKuramotoProgramV1``.

        Parameters
        ----------
        objective : ObjectiveLiteral
            ``"phase_synchronisation"`` or ``"cluster_desynchronisation"``.
        dt_s : float
            Integration step in `[1e-5, 0.05]` seconds.
        seed : int
            Non-negative 64-bit integer seed for reproducible Wiener increments.
        structural_gain : float
            Baseline multiplier $\kappa_0 \in [0, 50]$ applied to prior weights $C_{ij}$.
        empirical_gain : float
            Multiplier $\kappa_1 \in [0, 50]$ applied to empirical connectivity $\hat{W}_{ij}$.
        noise_sigma : float
            Uniform Wiener diffusion scale $\sigma \in [0, 20]$
            in $\text{rad}/\sqrt{\text{s}}$.
        phase_frustration_rad : float
            Intrinsic Sakaguchi phase offset $\alpha^0 \in [-\pi, \pi]$, in radians.
        axon_velocity_m_s : float
            Cortical myelinated conduction speed in `[1.0, 50.0]` m/s.
        stimulus_drive : float
            Initial normalised stimulus envelope $u_m \in [0, 1]$.
        stimulus_gain_rad_s : float
            Stimulus coupling strength $g_{im} \in [0, 50]$, in radians per second.
        calibration : CalibrationInput | None
            Optional personal calibration anchors (`calibrated=False` when omitted).
        empirical_summary : EmpiricalConnectivitySummary | None
            Optional functional connectivity summary (`wpli`, `icoh`, or `psi`).
        custom_prior : CustomStructuralPrior | None
            Optional caller-supplied structural topology replacing the 16-node default.
        target_indices : Sequence[int] | None
            Optional oscillator subset $\mathcal{S}$ (`None` selects primary cortical targets).
        cluster_indices : Sequence[int] | None
            Optional cluster subset $\mathcal{C}$ (`None` selects the default
            4-node cortical/thalamic cluster).
        plasticity_enabled : bool | None
            Enable STDP on cluster edges (`None` enables automatically for
            `cluster_desynchronisation`).
        plasticity_eta : float
            STDP learning rate $\eta \in [0, 5]$.
        plasticity_decay : float
            STDP weight decay $\gamma_{\text{decay}} \in [0, 10]$.
        metastability_window : int
            Sliding window length $W \in [2, 512]$ for Shanahan metastability.

        Returns
        -------
        CompiledKuramotoArtifact
            Immutable compiled program dictionary, canonical JSON helper, and SHA-256 digest.

        Raises
        ------
        CompiledKuramotoRefusalError
            The objective or compiler inputs are unsupported.
        """
        if objective not in ("phase_synchronisation", "cluster_desynchronisation"):
            raise CompiledKuramotoRefusalError(
                "objective must be phase_synchronisation or cluster_desynchronisation"
            )
        dt = _bounded_float(dt_s, "dt_s", MIN_DT_S, MAX_DT_S)
        checked_seed = _non_negative_int(seed, "seed", (1 << 64) - 1)
        sigma_val = _bounded_float(noise_sigma, "noise_sigma", 0.0, MAX_NOISE_SIGMA)
        alpha0 = _bounded_float(phase_frustration_rad, "phase_frustration_rad", -math.pi, math.pi)
        drive_val = _bounded_float(stimulus_drive, "stimulus_drive", 0.0, 1.0)
        stim_gain = _bounded_float(
            stimulus_gain_rad_s, "stimulus_gain_rad_s", 0.0, MAX_COUPLING_RAD_S
        )
        eta_val = _bounded_float(plasticity_eta, "plasticity_eta", 0.0, 5.0)
        decay_val = _bounded_float(plasticity_decay, "plasticity_decay", 0.0, 10.0)
        meta_win = _non_negative_int(metastability_window, "metastability_window", 512)
        if meta_win < 2:
            raise CompiledKuramotoRefusalError("metastability_window must be between 2 and 512")

        (
            bands,
            is_calibrated,
            left_sl,
            right_sl,
            (passport_sha, iaf_rec_id, breath_rec_id),
        ) = cls._resolve_band_frequencies(calibration)
        names, node_roles, anchors, prcs, c_mat, d_mat, is_illustrative = (
            cls._extract_prior_matrices(custom_prior, axon_velocity_m_s)
        )
        n = len(names)
        k_mat = cls._apply_empirical_shrinkage(
            c_mat, structural_gain, empirical_summary, empirical_gain
        )

        # Deterministic slight natural-frequency dispersion within shared band anchors
        # prevents artificial zero-detuning degeneracy while staying anchored to the recipe.
        omega_rad_s: list[float] = []
        for idx, anchor in enumerate(anchors):
            base_hz = bands[anchor]
            if (
                objective == "cluster_desynchronisation"
                and custom_prior is None
                and idx in (0, 1, 2, 5)
            ):
                base_hz = bands["cluster"] * (0.97 + 0.02 * idx)
            elif anchor in ("alpha", "theta", "smr", "gamma"):
                detune = 1.0 + 0.012 * ((idx % 5) - 2)
                base_hz = base_hz * detune
            omega_rad_s.append(round(math.tau * base_hz, 8))

        if target_indices is None:
            resolved_targets = list(range(min(n, 9))) if n >= 9 else list(range(n))
        else:
            resolved_targets = [
                _non_negative_int(i, "target_indices", n - 1) for i in target_indices
            ]
            if not resolved_targets or len(resolved_targets) > n:
                raise CompiledKuramotoRefusalError(
                    "target_indices must be non-empty and at most oscillator count"
                )

        if cluster_indices is None:
            resolved_cluster = [0, 1, 2, 5] if n >= 6 else list(range(n))
        else:
            resolved_cluster = [
                _non_negative_int(i, "cluster_indices", n - 1) for i in cluster_indices
            ]
            if len(resolved_cluster) > n:
                raise CompiledKuramotoRefusalError(
                    "cluster_indices length exceeds oscillator count"
                )

        cluster_set = frozenset(resolved_cluster)
        enable_plast = (
            (objective == "cluster_desynchronisation")
            if plasticity_enabled is None
            else bool(plasticity_enabled)
        )

        edges: list[dict[str, Any]] = []
        max_delay_steps = 0
        for dst in range(n):
            for src in range(n):
                if src == dst:
                    continue
                k_val = k_mat[dst][src]
                if k_val <= 0.0:
                    continue
                delay_val = d_mat[dst][src]
                delay_steps = math.ceil(delay_val / dt)
                if delay_steps > max_delay_steps:
                    max_delay_steps = delay_steps
                is_plastic_edge = enable_plast and (src in cluster_set) and (dst in cluster_set)
                edges.append(
                    {
                        "src": src,
                        "dst": dst,
                        "coupling_rad_s": round(k_val, 8),
                        "delay_s": round(delay_val, 8),
                        "phase_offset_rad": round(0.0 if is_plastic_edge else alpha0, 8),
                        "plastic": is_plastic_edge,
                    }
                )

        if max_delay_steps + 3 > MAX_HISTORY_STEPS:
            raise CompiledKuramotoRefusalError(
                "delay_s divided by dt_s exceeds maximum delay ring capacity"
            )

        stimulus_channels: list[dict[str, Any]] = []
        stimulus_links: list[dict[str, Any]] = []
        if objective == "phase_synchronisation":
            stimulus_channels = [
                {
                    "channel_id": "dichotic_left_alpha",
                    "initial_phase_rad": 0.0,
                    "omega_rad_s": round(math.tau * bands["alpha"], 8),
                    "drive": drive_val,
                },
                {
                    "channel_id": "dichotic_right_alpha",
                    "initial_phase_rad": 0.0,
                    "omega_rad_s": round(math.tau * bands["alpha"], 8),
                    "drive": drive_val,
                },
            ]
            stimulus_links.append(
                {
                    "osc_idx": 0,
                    "stim_idx": 0,
                    "gain_rad_s": round(min(MAX_COUPLING_RAD_S, stim_gain * left_sl), 8),
                    "phase_offset_rad": 0.0,
                }
            )
            stimulus_links.append(
                {
                    "osc_idx": 1,
                    "stim_idx": 1,
                    "gain_rad_s": round(min(MAX_COUPLING_RAD_S, stim_gain * right_sl), 8),
                    "phase_offset_rad": 0.0,
                }
            )
            if n >= 16:
                stimulus_channels.append(
                    {
                        "channel_id": "respiratory_pacer_0p1hz",
                        "initial_phase_rad": 0.0,
                        "omega_rad_s": round(math.tau * bands["respiratory"], 8),
                        "drive": drive_val,
                    }
                )
                stimulus_links.append(
                    {
                        "osc_idx": 15,
                        "stim_idx": 2,
                        "gain_rad_s": round(min(MAX_COUPLING_RAD_S, stim_gain * 0.8), 8),
                        "phase_offset_rad": 0.0,
                    }
                )
        else:
            target_cluster = resolved_cluster if resolved_cluster else list(range(min(4, n)))
            m_stagger = min(MAX_STIMULUS_CHANNELS, max(1, len(target_cluster)))
            cr_omega = round(math.tau * bands["cluster"], 8)
            for m_idx in range(m_stagger):
                stimulus_channels.append(
                    {
                        "channel_id": f"staggered_reset_{m_idx}",
                        "initial_phase_rad": round(math.tau * m_idx / m_stagger, 8),
                        "omega_rad_s": cr_omega,
                        "drive": drive_val,
                    }
                )
                osc_target = target_cluster[m_idx % len(target_cluster)]
                ear_scale = left_sl if (m_idx % 2 == 0) else right_sl
                stimulus_links.append(
                    {
                        "osc_idx": osc_target,
                        "stim_idx": m_idx,
                        "gain_rad_s": round(min(MAX_COUPLING_RAD_S, stim_gain * ear_scale), 8),
                        "phase_offset_rad": 0.0,
                    }
                )

        # Runtime-attachable sensor observation matrix H_ik (hot-pluggable, q_k = 0 by default).
        obs_count = 6 if custom_prior is None and n == 16 else min(MAX_OBSERVATION_CHANNELS, n)
        observation_links: list[dict[str, Any]] = []
        if custom_prior is None and n == 16:
            default_obs_map = (
                (8, 0, 2.2),  # posterior EEG alpha -> parietal_precuneus
                (6, 1, 2.0),  # frontal/limbic EEG theta -> hippocampal_theta
                (9, 2, 2.0),  # central EEG SMR -> sensorimotor_c3c4
                (3, 3, 2.0),  # occipital EEG gamma -> visual_v1_calcarine
                (14, 4, 3.0),  # ECG/PPG IBI phase -> cardiac_sa_pacemaker
                (15, 5, 3.0),  # respiration phase -> respiratory_pacer
            )
            for osc_i, obs_k, w_obs in default_obs_map:
                observation_links.append(
                    {"osc_idx": osc_i, "obs_idx": obs_k, "weight_rad_s": w_obs}
                )
        else:
            for k_idx in range(obs_count):
                observation_links.append({"osc_idx": k_idx, "obs_idx": k_idx, "weight_rad_s": 2.0})

        # Deterministic initial phase spread seeded from `checked_seed` without stdlib random state.
        initial_phases: list[float] = []
        state = (checked_seed + 0x9E37_79B9_7F4A_7C15) & ((1 << 64) - 1)
        for idx in range(n):
            if objective == "cluster_desynchronisation" and idx in cluster_set:
                # Start cluster nodes closely aligned to test genuine desynchronisation dynamics.
                initial_phases.append(round(0.15 + 0.015 * (idx % 4), 8))
            else:
                state = (state * 6364136223846793005 + 1442695040888963407) & ((1 << 64) - 1)
                angle = ((state >> 33) / float(1 << 31)) * math.tau
                initial_phases.append(round(_wrap_tau(angle), 8))

        payload: dict[str, Any] = {
            "schema": COMPILED_KURAMOTO_SCHEMA_V1,
            "model_name": COMPILED_KURAMOTO_MODEL_NAME,
            "model_version": COMPILED_KURAMOTO_MODEL_VERSION,
            "program_sha256": "",
            "calibrated": is_calibrated,
            "passport_sha256": passport_sha,
            "iaf_source_record_id": iaf_rec_id,
            "breath_resonance_source_record_id": breath_rec_id,
            "illustrative": is_illustrative,
            "frequency_recipe": FREQUENCY_RECIPE_V1,
            "seed": checked_seed,
            "dt_s": dt,
            "objective": objective,
            "node_names": names,
            "node_roles": node_roles,
            "omega_rad_s": omega_rad_s,
            "sigma": [sigma_val] * n,
            "prc_kinds": list(prcs),
            "initial_phases_rad": initial_phases,
            "edges": edges,
            "stimulus_channels": stimulus_channels,
            "stimulus_links": stimulus_links,
            "observation_channel_count": obs_count,
            "observation_links": observation_links,
            "target_indices": resolved_targets,
            "cluster_indices": resolved_cluster,
            "metastability_window": meta_win,
            "plasticity_enabled": enable_plast,
            "plasticity_eta": eta_val if enable_plast else 0.0,
            "plasticity_decay": decay_val,
            "plasticity_beta_rad": 0.0,
        }
        digest = compute_program_sha256(payload)
        payload["program_sha256"] = digest
        return CompiledKuramotoArtifact(
            payload=payload,
            program_sha256=digest,
            calibrated=is_calibrated,
            illustrative=is_illustrative,
        )
