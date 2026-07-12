# Security Policy

## Supported Versions

| Version | Supported |
|---------|-----------|
| 0.1.x | Yes |

## Reporting a Vulnerability

Report security vulnerabilities via [GitHub Security Advisories](https://github.com/anulum/fluctara/security/advisories/new).

Do **not** open a public issue for security vulnerabilities.

## Response Timeline

- Acknowledgment: within 48 hours
- Assessment: within 7 days
- Fix: within 30 days for critical, 90 days for non-critical

## Scope

- Fluctara Python package (`src/fluctara/`)
- Fluctara Rust crates (`fluctara-rs/`)
- CI/CD workflows (`.github/workflows/`)
- Static site (`docs/site/`)

Out of scope: the SvelteKit frontend (`fluctara.com` repo) has its own security policy.

## Trust Bundle

Threat model, data-flow map, claim registry, provenance policy, and
CycloneDX SBOMs live in [`docs/trust/`](docs/trust/README.md).
