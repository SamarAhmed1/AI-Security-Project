# Release readiness and remediation evidence

Local remediation date: 2026-12-07. Baseline: `integration` at `860a088`.
Fix commit: [`11cb7e8`](https://github.com/SamarAhmed1/AI-Security-Project/commit/11cb7e8d545a680361b3da56ddfb1d010d3adf87). The owner approved committing/pushing and authenticated GitHub API verification on 2026-12-07; do not treat the baseline as the fix commit.

## Changes and evidence

| Item | Local result | Evidence |
|---|---|---|
| README and default deployment | GPT-first setup; real agent, C-32 extraction and seller vision; Docker accounts path corrected | README, RUNNING, base Compose contract test |
| Legacy harness Compose fragment | Removed, along with its references | Git diff; pinning gate |
| Python vulnerabilities | Backend and RAG: 14 reported records in three packages before; zero after. MCP and harness after scans also zero | `evidence/scans/before/`, `evidence/scans/after/` |
| Image and model pinning | Zero findings; every runtime/build image uses a verified registry digest. HOSTED-001 is printed explicitly | `evidence/scans/after/pins.json`, AI-BOM, exception file |
| Frontend CI | Added SHA-pinned setup-node and npm ci/test/build | `.github/workflows/security-ci.yml` |
| GitHub green/red runs and branch protection | **Pending publication, repository access and owner verification** | No remote run URL is asserted |

The advisory feed repeats IDs: the backend's 14 records represent **seven unique advisory IDs**. The optional RAG graph includes the same affected packages. Raw reports are preserved without deduplicating them.

## Remediation log

Each row's decision is **upgrade**; fix commit is **11cb7e8**, as described above. CVSS v3.1 base scores below were calculated from the official OSV vectors saved in `before/advisory-severity.json`; one advisory supplies no vector and is explicitly unrated.

| Finding | Advisory | Package before -> after | Severity | Decision |
|---|---|---|---|---|
| SF-01 | PYSEC-2026-1845 | pytest 9.0.2 -> 9.0.3 | Medium, 6.8 | Upgrade |
| SF-02 | PYSEC-2026-2270 | python-dotenv 1.2.1 -> 1.2.2 | Medium, 6.6 | Upgrade |
| SF-03 | PYSEC-2026-161 | starlette 0.50.0 -> 1.10.0 | Unrated by source | Upgrade via FastAPI 0.165.2 |
| SF-04 | PYSEC-2026-2281 | starlette 0.50.0 -> 1.10.0 | High, 7.5 | Upgrade via FastAPI 0.165.2 |
| SF-05 | PYSEC-2026-2280 | starlette 0.50.0 -> 1.10.0 | Medium, 5.3 | Upgrade via FastAPI 0.165.2 |
| SF-06 | PYSEC-2026-249 | starlette 0.50.0 -> 1.10.0 | High, 7.5 | Upgrade via FastAPI 0.165.2 |
| SF-07 | PYSEC-2026-248 | starlette 0.50.0 -> 1.10.0 | Medium, 5.3 | Upgrade via FastAPI 0.165.2 |

Before: [backend](../evidence/scans/before/pip-audit-backend.json), [RAG](../evidence/scans/before/pip-audit-rag.json), [pinning](../evidence/scans/before/pins.json).
After: [backend](../evidence/scans/after/pip-audit-backend.json), [RAG](../evidence/scans/after/pip-audit-rag.json), [MCP](../evidence/scans/after/pip-audit-mcp.json), [harness](../evidence/scans/after/pip-audit-harness.json), [pinning](../evidence/scans/after/pins.json).

Demo example: show SF-04 in the before report, the FastAPI/Starlette lockfile diff (and its eventual commit), then the clean after report. A clean advisory scan covers known advisories at scan time, not an absence of all vulnerabilities.

## Hosted model exception

OpenAI's [GPT-6 Luna page](https://developers.openai.com/api/docs/models/gpt-6-luna) lists no dated snapshot. On 2026-12-07 the owner explicitly chose to retain this low-cost model. `HOSTED-001` permits only `model-gpt-6-luna`, provider OpenAI, version `gpt-6-luna`, until **2027-01-07**. The gate reports that exemption and still rejects other unpinned aliases or an expired exemption. No weight hash or dated model ID was fabricated. This leaves provider-side model drift as a reproducibility risk; review the exception and rerun negotiation/injection checks before changing the model.

Optional native Qwen hashes were calculated over the official registry manifest bytes. The optional MiniLM revision and safetensors hash came from official Hugging Face metadata. These are inventory pins, not a claim that offline weights were downloaded or exercised in this validation. Default Docker does not run Ollama or MiniLM.

## Validation

The before reports were saved before editing either lockfile. Both changed lockfiles were regenerated using pip-tools 7.7.0 under Linux/Python 3.13. All four service images built with their hash-locked dependencies.

- Full PostgreSQL backend suite: **437 passed**, zero skips ([JUnit](../evidence/scans/after/pytest-backend.xml)).
- MCP: **22 passed** ([JUnit](../evidence/scans/after/pytest-mcp.xml)); harness: **18 passed**.
- Frontend: clean `npm ci`, **12 tests passed**, TypeScript check and production build passed.
- Default Compose contract: **1 passed** ([JUnit](../evidence/scans/after/pytest-compose.xml)); exact exception and policy checks: **19 passed** ([JUnit](../evidence/scans/after/pytest-policy.xml)).
- Plain Compose startup: all services healthy. One isolated synthetic buyer received a real GPT-generated, backend-approved $300 offer ([live result](../evidence/scans/after/live-gpt-default.json)). The authenticated harness audit recorded `gpt-6-luna` ([model metadata](../evidence/scans/after/model-audit.json)); this identifies configuration, not independent provider attestation. The fixture was cancelled/archived afterward; audit verification passed.

The FastAPI upgrade required one test compatibility adjustment: inspect registered tool paths through `app.openapi()['paths']`, since included routers may now be stored lazily. The HTTP scope/authorization checks are unchanged.

## Remote release checks still required

The GitHub connector returned 404 for this repository's run/protection endpoints. Automatic approval review initially rejected a stored-credential API fallback. The owner then explicitly approved it on 2026-12-07; authenticated API access works without logging the credential.

The branch-protection endpoint returned **HTTP 403**: "Upgrade to GitHub Pro or make this repository public to enable this feature." Branch protection cannot be enabled under the current private-repository plan. No visibility or billing changes were made.

Verified workflow-definition failure: [baseline at 860a088](https://github.com/SamarAhmed1/AI-Security-Project/actions/runs/47722242611) and [initial fix push](https://github.com/SamarAhmed1/AI-Security-Project/actions/runs/47734171231). These runs created no jobs; they are **not** evidence that a vulnerability gate executed. Official actionlint 1.7.11 found an existing invalid YAML scalar containing `--only-binary=:all:`. Moving that command to a YAML block fixes parsing. The temporary checker was downloaded only to ignored `.local/actionlint`, from the official rhysd/actionlint v1.7.11 release, and its Windows archive was checked against the release SHA-256 `5414b7124a91f4b5abee62e5c9d84802237734f8d15b9b7032732a32c3ebffa3`.

After owner-authorized publication:

1. Open the [Actions page](https://github.com/SamarAhmed1/AI-Security-Project/actions/workflows/security-ci.yml). Confirm a run for the actual published commit, inspect every job and save its green run URL here. Local test results are not a substitute for this link.
2. Save a genuine failing GitHub run URL and its logs to demonstrate a blocking gate. The local before reports demonstrate findings but are not labelled a GitHub run.
3. After these fixes are merged and their checks pass, configure branch protection for `integration` in Settings -> Branches (or an equivalent ruleset). Require the actual check names from the green run, including Frontend tests and build, backend/MCP/harness tests, every locked-environment matrix entry, secret scanning, dependency scanning, pinning/model-file checks, every image scan/SBOM entry, and source SBOM/AI-BOM.
4. Verify on a PR that a failed required check prevents merging; save the run/PR and protection evidence. Availability depends on repository permissions and the GitHub plan. Do not claim branch protection is enabled until checked.

Image Trivy, OSV, gitleaks and hosted Actions runs still need their remote gate results. Fix any failures before recording a green release. No vulnerabilities are suppressed merely to obtain a green result.

The first executable run, [47734515555](https://github.com/SamarAhmed1/AI-Security-Project/actions/runs/47734515555), revealed two existing CI configuration problems. Trivy and OSV report steps lacked a `reports` directory; jobs now create it before scanning. Recursive OSV scanning did not recognize the custom `.lock` filenames and inferred old transitive versions from the top-level manifests (for example python-multipart 0.0.9 and torch 2.9.1). CI now explicitly passes all four resolved Python lockfiles using OSV's documented `requirements.txt:` parser, plus `frontend/package-lock.json`. This scans the deployed dependency graphs; it adds no advisory suppression. The raw after lockfiles contain the actual fixed versions.

The next run, [47734938745](https://github.com/SamarAhmed1/AI-Security-Project/actions/runs/47734938745), passed the dependency gate and produced genuine failing Trivy gates on fixable HIGH/CRITICAL findings. Verified raw image reports are preserved in `evidence/scans/before/trivy-*.json`. Remediation updates only container components:

| Finding group | Fix | Decision |
|---|---|---|
| SF-08: Debian OpenSSL / zstd | Exact security-repository package versions in the three Python images | Upgrade |
| SF-09: pip-vendored msgpack, urllib3 and setuptools | Remove pip and ensurepip after hash-locked installation; no installer is needed in runtime containers | Remove unused component |
| SF-10: old nginx / Alpine libraries | Official nginx 1.30.8 Alpine, verified digest, plus exact signed Alpine security updates | Upgrade |
| SF-11: PostgreSQL Alpine libraries / obsolete Go runtime in gosu | Keep PostgreSQL 16 and its volume/entrypoint, patch exact library versions, replace the gosu executable with Alpine's small C su-exec implementation | Upgrade / replace helper |

The replacement helper is official Alpine `su-exec=0.3-r0` from the signed v3.24 main repository (upstream ncopa/su-exec). Only the entrypoint privilege-drop command changes from `gosu postgres ...` to `su-exec postgres ...`; the obsolete binary and alias are removed entirely. A temporary, network-isolated PostgreSQL startup verifies privilege dropping before the image is used with existing data. Base image digests remain pinned; OS package versions are explicit. No Trivy exclusions or threshold changes were added.
