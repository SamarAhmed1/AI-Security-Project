# R8/R9 extraction and audit review

Base: `origin/ebtsam/security-ci` at `bec9a9e`.
Feature branch: `feature/rag-extraction-audit-hardening`.
Input: user-supplied `r8_r9_changes.zip`; archive documentation was treated as
reference material rather than authority to perform deployment or merge actions.

## Behavior

With `RAG_EXTRACTOR=ollama`, seller descriptions, FAQ and mock-vision output pass
through a separate tool-less JSON extraction call. Trusted marketplace policies
retain their labelled text. The explicit `none`/unset mode preserves the legacy
sanitizer path; it must not be described as C-32 isolation.

The imported implementation was hardened to:

- Reject incomplete, malformed, oversized and tool-bearing model responses.
- Enforce strict schema types and per-item limits, reject empty output, normalize
  obfuscated strings and screen prices, links, contacts and instruction-like text.
- Validate adapter output again before storing it; quarantine extractor exceptions.
- Exclude legacy, changed-model and modified/invalid extracted chunks when C-32 is
  enabled. Store and check a hash of the validated facts in existing chunk JSON;
  no database migration is needed. Re-ingest after enabling/changing extraction.
- Omit seller-authored titles from agent projections so titles cannot bypass C-32.
- Apply the 20-chunk ingestion limit before making model calls.
- Use the same bounded response validation in the repeated-canary utility.

Audit entries add the arrival step, decision, bounded structured arguments and
offer price basis. Ladder prices take precedence when the accepted buyer bid is
also a ladder price. Replays retain argument/result hashes and source-message
references. Proposal content is represented by lengths, and request-validation
denials record scope when authenticated without echoing unvalidated arguments.

These controls reduce risk; they do not establish that extracted facts are true
or that a model cannot evade instruction screening. Backend floor, confirmation,
finance and capability checks remain independent enforcement boundaries.

## Validation

- The initial imported ZIP passed 288 SQLite/MCP/harness tests with the expected
  PostgreSQL-only concurrency skip.
- The reviewed implementation passed 317 tests against isolated PostgreSQL
  schemas, including concurrency and local MCP transport, without skips.
- Focused extraction/audit tests cover the final FAQ instruction/URL filters.
- Three real laptop `qwen3:1.7b` canary trials reported 3/3 containment and 3/3
  useful extraction. This is not `qwen3:8b` lab acceptance or a risk-rating change.
- Compose configuration parses; the repository model-file gate reports zero
  findings. Docker image build/scans and remote GitHub Actions are not attested.

Raw local test/gate/canary reports are ignored under `.local/review/`.

## Original CI blockers

At the original R8/R9 import, the base branch's pinning gate reported 16 findings.
The corrected requirements parser reported 17: it additionally detected the optional
`requirements-rag.txt` being installed in an image without hashes. No findings
were suppressed in that commit. The current M2 follow-up is recorded below.

Image digests, hashed requirements and full model pins still need the separate
supply-chain remediation work. This branch is not a claim of green security CI.
The image and dependency scanning jobs must also be evaluated on a real CI run
before treating the resulting integration build as accepted.

## M2 lockfile follow-up

The later `m2_changes.zip` was applied as an incremental change. Its repeated
R8/R9 source files did not replace the hardened versions above.

- Backend, optional RAG and MCP hash locks are included; the existing harness
  lock is retained. Python service images require hashes and wheel-only installs.
  Docker's backend branches use literal filenames so the pinning gate can see
  both installed lockfiles.
- CI audits all four complete lock graphs without invoking pip/downloads. A
  separate Linux matrix installs/tests the backend, MCP and harness locks in
  separate environments, preserving their different dependency versions.
- The image-pinning helper validates release versions, preserves existing pins,
  supports a non-writing dry run and resolves all references before rewriting.
  The model pull guard compares literal names/IDs rather than a user-configured
  regular expression. The short ID check is not a full model digest pin.
- All published artifact hashes and base Linux Python 3.13 dependency metadata
  checks passed for the 37/89/28/28 package entries in the four locks. Compatible
  Linux wheels were found for each entry. This is not a Docker build attestation.
- The new supply-chain helper/model-guard tests passed. Compose configuration
  parses, and the repository model-file check has no findings.
- The combined PostgreSQL/MCP/harness/application run passed 334 tests with no
  skips; the 15 new supply-chain tests are included. The exact MCP lock also
  passed dependency checks and 21 unit tests in an isolated Windows test
  environment, with separately hash-verified Windows-only support packages.

Current remaining policy findings: **13**, reduced from 17 without suppressions.
Image digests and full model hashes remain open. Advisory scans report no known
findings in the MCP/harness locks, but still flag the existing backend/RAG pins
for `pytest==9.0.2`, `python-dotenv==1.2.1` and `starlette==0.50.0`. These are not
accepted exceptions, and CI is not claimed green.

The Docker engine was stopped during local validation. Container builds, the
optional CUDA/RAG runtime and remote Linux CI remain to be verified. Local raw
reports are under `.local/review/m2-*` and `.local/review/audit-*`.
