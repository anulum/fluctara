# Fluctara Trust Bundle

Evidence-backed transparency documents for the Fluctara backend. Every claim
in these documents is either verifiable by a command in this repository or
explicitly marked as a known gap.

| Document | Contents |
| --- | --- |
| [threat-model.md](threat-model.md) | Assets, trust boundaries, adversaries, controls in place, and the open gap register |
| [data-flow.md](data-flow.md) | Where data enters, moves, rests, and leaves the system |
| [claim-registry.md](claim-registry.md) | Public claims made by this repository and how each one is verified |
| [provenance.md](provenance.md) | Build/release provenance — current state and the policy for future releases |
| [data-card-sensory-anatomy.md](data-card-sensory-anatomy.md) | Sources, licences, processing, intended use and limits of the shipped 3D reference anatomy; no trained model is shipped |
| [osps-baseline.md](osps-baseline.md) | Self-assessment against each level 3 requirement of the OpenSSF OSPS Baseline, gaps included |
| [fair4rs.md](fair4rs.md) | Each FAIR4RS principle with the evidence that meets it or the gap that remains |
| [sbom/](sbom/) | CycloneDX SBOMs (Python runtime + all 16 Rust crates) with regeneration recipes |

Related repository-root documents: [SECURITY.md](../../SECURITY.md) (reporting
policy), [PRIVACY.md](../../PRIVACY.md),
[RECORD_OF_PROCESSING_ACTIVITIES.md](../../RECORD_OF_PROCESSING_ACTIVITIES.md)
(GDPR ROPA), [VALIDATION.md](../../VALIDATION.md) (scientific validation),
[GOVERNANCE.md](../../GOVERNANCE.md).

Honesty rule for this bundle: gaps are listed before strengths, and no
document claims a control that is not wired into code, CI, or deployment.
