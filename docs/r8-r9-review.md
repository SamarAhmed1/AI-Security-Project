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

## Existing CI blockers

The base branch's pinning gate reports 16 findings. The corrected requirements
parser reports 17: it additionally detects that the existing optional
`requirements-rag.txt` is installed in an image without hashes. No new unpinned
dependency or image is introduced, and no findings are suppressed.

Image digests, hashed requirements and full model pins still need the separate
supply-chain remediation work. This branch is not a claim of green security CI.
The image and dependency scanning jobs must also be evaluated on a real CI run
before treating the resulting integration build as accepted.
