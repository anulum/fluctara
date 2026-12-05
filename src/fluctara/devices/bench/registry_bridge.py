# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Registry Bridge
"""Turn a sealed bench record into evidence for the qualification registry.

The record's digest becomes the evidence artifact digest, so an operator can
append the evidence to an exact-tuple :class:`QualificationClaim` and move it
through the registry's own audited transitions. The bridge decides nothing
about the claim's status.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fluctara.contracts.device_bench import BenchVerdict, DeviceBenchRecord
from fluctara.contracts.qualification import (
    EvidenceKind,
    EvidenceResult,
    QualificationEvidence,
)

_RESULTS = {
    BenchVerdict.PASS: EvidenceResult.POSITIVE,
    BenchVerdict.FAIL: EvidenceResult.NEGATIVE,
    BenchVerdict.INCOMPLETE: EvidenceResult.INCONCLUSIVE,
}
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def qualification_evidence(
    record: DeviceBenchRecord,
    *,
    evidence_id: str | None = None,
) -> QualificationEvidence:
    """Return verification evidence for a qualification claim from one bench record.

    Parameters
    ----------
    record : DeviceBenchRecord
        A sealed bench record.
    evidence_id : str or None
        Evidence identifier; defaults to ``device-bench:`` plus the first 16
        hexadecimal digits of the record digest.

    Returns
    -------
    QualificationEvidence
        Verification evidence whose result follows the record verdict (pass is
        positive, fail negative, incomplete inconclusive), observed at the
        evaluation time and carrying the record's signature when it has one.
    """
    artifact = record.record_sha256.removeprefix("sha256:")
    return QualificationEvidence(
        evidence_id=evidence_id or f"device-bench:{artifact[:16]}",
        kind=EvidenceKind.VERIFICATION,
        result=_RESULTS[record.verdict],
        artifact_sha256=artifact,
        observed_at=_EPOCH + timedelta(microseconds=record.evaluated_at_utc_us),
        signature=record.signature,
        notes=(
            f"Device bench record {record.record_id}: procedure {record.procedure_id} "
            f"v{record.procedure_version}, verdict {record.verdict.value}, acceptance policy "
            f"{record.acceptance_policy_id} v{record.acceptance_policy_version}."
        ),
    )
