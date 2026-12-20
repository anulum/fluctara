<!-- SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Portable experience files -->

# Portable experience bundles

Every route under `/api/v1/studio/experience-bundles` requires current authentication.
`X-Fluctara-Account-ID`, when present, must match that account. Responses are
private and must not be shared by an HTTP cache.

| Method and suffix | Behaviour |
| --- | --- |
| `GET /capabilities` | Return `fluctara.experience-capabilities.v1`, separately configured `trusted_keys`, `export_enabled`, `import_enabled`, and `maximum_bytes`. No render or signing is started. |
| `GET /references?cursor=CURSOR` | Return bounded `references` and `next_cursor`; follow the returned cursor unchanged. Choices are current workspace sources and account-claimed purchase metadata. |
| `POST /export` | Repackage an owned completed Studio export as a signed ZIP. Requires the existing `X-Fluctara-Export-Ticket` header. |
| `POST /import` | Verify a raw ZIP and current reference authority, then create an independent Studio project. Requires `Content-Type: application/zip` and an `Idempotency-Key`. Returns 201. |

Export JSON contains the completed `operation_id`, `projection` (`private` or
`teaching`), optional `claim_classification` (`exploratory` or `cultural`; omitted
when left at the original six-key v1 default, which resolves to `exploratory`),
and optional `references` (at most 32). A workspace selector is
`{"kind":"workspace","reference":REFERENCE}` using the existing versioned
workspace reference. A purchase selector is
`{"kind":"purchase","purchase_id":"PURCHASE","asset_id":"ASSET"}`.
The server resolves owner, immutable asset, original media licence and access
window; selectors cannot supply a new entitlement. Teaching excludes private
companion references and replaces the title and every timeline scene/marker
identifier and label. Numerical render intent is retained.

The file includes `manifest.json`, `project.json`, `receipt.json`, `rights.json`,
`README.txt`, and exactly one media family: `audio.wav`, `audio.flac`, `audio.mp3`,
or the five original audiovisual roles `master.nut`, `upload.mp4`, `preview.mp4`,
`poster.png`, `audio.wav`. Old audiovisual delivery/review documents, bearer
credentials and paid media bodies are absent. Companion references are metadata,
not renderer inputs or an execution grant. Existing linked-source render refusal
continues to apply.

The closed `fluctara.experience-bundle.v1` envelope binds exact canonical UTF-8
manifest text, SHA-256 and a detached Ed25519 signature. Each signed role binds
its exact name, complete byte count and SHA-256. The portable receipt records the
project, original PCM digest, rate, frames, precision, codec, renderer identity,
dependency identity and measured mastering observations. Verification confirms
this signed observation; independent native rerender compares PCM itself.

Readers accept only the canonical stored ZIP profile, fixed ordered regular-file
roles and exact canonical JSON. They verify all bytes without extraction.
Whole-file limit is 258 MiB including archive overhead; each metadata member is
at most 256 KiB, signed inner manifest text 65536 UTF-8 bytes, and each media member
256 MiB. Unsupported versions, duplicate/unknown/missing roles, compression,
changed bytes, noncanonical metadata and untrusted issuers refuse.

Import verifies the complete upload before saving, unconditionally checks
decoded lossless WAV and FLAC media against `receipt.canonical_pcm_sha256`,
enforces the sensory-safety and claim-policy veto (`[20 Hz, 0.80 * Nyquist]`
carriers and right-ear binaural `carrier + beat`, `(0, 100] Hz` modulation, pre-clamp
`sample_peak <= 2.0` and `<= 10 %` clipped samples, no `> 3 Hz` audiovisual
scene-cut flash trains or unverified clinical cure/treatment claims under
`fluctara.claims.policy`), and revalidates original reference ownership, exact version/digest, source lifecycle and purchase
access expiry.
Exact same-account file/key retries return the same new project. Changing the
complete bundle under that key conflicts even if project content is unchanged.
Keep the original file: cloud save retains the independent project, while the
file retains its media, receipt and companion context. Original paid downloads
remain separate from subscription and reference access windows.

| Status | Refusal |
| --- | --- |
| 401 / 403 | Authentication, invalid download permission or retired processing. |
| 404 / 409 | Missing/foreign export or reference; mismatched account, changed project, reference or replay identity. |
| 410 | Expired purchase access or withdrawn/revoked source. |
| 413 / 415 / 422 | Excessive upload, incorrect media type, invalid file/project/issuer/signature. |
| 499 | Internal status when the client disconnects during upload. The server releases temporary storage without creating a project. |
| 503 / 504 | Disabled admission or unavailable private custody/verification; finite execution deadline. |

A failed streaming delivery is incomplete and must not be opened or imported.
Clients must retain an uncertain import's retry identity instead of silently
creating another project.

## File-purpose operator configuration

`FLUCTARA_EXPERIENCE_BUNDLES_ENABLED=true` admits new exports. The default is off.
The separate `FLUCTARA_EXPERIENCE_TRUSTED_KEYS_JSON` maps up to 16 issuer IDs to
canonical Base64 32-byte Ed25519 public keys. Signing additionally requires the
matched `FLUCTARA_EXPERIENCE_KEY_ID` and
`FLUCTARA_EXPERIENCE_SIGNING_KEY_B64`. No key is generated automatically, no auth
key is reused, and an embedded public key never enrolls itself. Original Studio
private export storage and finite execution limits still apply. New-project
imports additionally require `FLUCTARA_STUDIO_WRITES_ENABLED=true`.

For read-preserving rollback, stop new bundle exports/signing and Studio writes
while retaining the independently configured public verification pins and reader.
Rotation retains old public keys deliberately so existing files remain readable.
The browser retains only public pins; connecting to a trusted installation loads
them. Offline verification reports local expiry but cannot discover later
revocation, account changes or withdrawn source authority.
