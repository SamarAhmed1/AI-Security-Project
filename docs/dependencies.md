# Dependencies: admission rule, lockfiles and pinning

Brief section 5.5 Part B (B3 pinning, B4 dependency admission). Applies to every package, container
image, model, GitHub Action and MCP server, **including anything an AI coding assistant suggests**.

## 1. Admission rule (before anything new is added)

A dependency is admitted only if all four checks pass, and the evidence is written in the PR
(the PR template has the checklist). The reviewer checks the evidence, not just the box.

| Check | What to verify | Evidence to paste in the PR |
|---|---|---|
| **Exists** | The name resolves on the official registry (PyPI, npm, Docker Hub, Hugging Face, GitHub). AI assistants sometimes invent package names that attackers later register ("slopsquatting"). | Registry link, date checked |
| **Correct package** | It is the project you meant: the registry page links to the official repository and docs; the name is not a near-miss of a popular package (typosquat). | Repository link; look-alike names checked |
| **Credible maintainer** | A known organization or maintainer, release history longer than a few weeks, recent releases, real users. | Publisher, first/last release, number of releases |
| **Pinned** | Exact version, plus hash (Python), digest (images), commit SHA (Actions), revision + SHA-256 (models). Models, datasets and MCP servers are also added to `sbom/ai-bom.cdx.json`. | Lockfile / Dockerfile / workflow diff |

Rejected or unclear → don't add it; record the decision in the PR.

## 2. Lockfiles (Python)

A lockfile lists **every** package that gets installed, including dependencies of dependencies, each
with an exact version and the SHA-256 of the file. With `--require-hashes`, pip refuses any file whose
hash doesn't match. The images also require wheels, avoiding implicit unpinned build
dependencies from source distributions. Hashes establish artifact integrity, not that
the admitted upstream package is benign or free of vulnerabilities.

| Human-edited (top-level pins) | Generated lockfile (installed by Docker) | Image |
|---|---|---|
| `requirements.txt` | `requirements.lock` | backend |
| `requirements-rag.txt` | `requirements-rag.lock` (constrained to `requirements.lock`) | backend with `INSTALL_RAG_MODEL=true` |
| `mcp_server/requirements.txt` | `mcp_server/requirements.lock` | mcp |
| `digital_bazaar_harness/requirements.in` | `digital_bazaar_harness/requirements.lock` | harness |
| `frontend/package.json` | `frontend/package-lock.json` (npm, has integrity hashes) | frontend |

Never edit a `.lock` by hand. To add or upgrade a Python package: pass the admission rule, change the
human-edited file, then regenerate on **Linux with Python 3.13** (the images' target)
and `pip-tools`. These Linux locks are not a Windows development environment lock:

```bash
pip install pip-tools==7.7.0
F="--allow-unsafe --generate-hashes --strip-extras --no-emit-index-url"
pip-compile $F --output-file=requirements.lock requirements.txt
pip-compile $F --constraint requirements.lock --output-file=requirements-rag.lock requirements-rag.txt
pip-compile $F --output-file=mcp_server/requirements.lock mcp_server/requirements.txt
(cd digital_bazaar_harness && pip-compile $F --output-file=requirements.lock requirements.in)
```

Commit the human-edited file and the lockfile together; CI's `pip-audit` scans all
four complete lockfiles with pip resolution disabled, so the scan does not download
GPU wheels. CI separately installs/tests the backend, MCP and harness locks on Linux.
The optional RAG lock includes CUDA and still needs its full image/runtime check on
the target machine; passing a static advisory/hash check does not establish that.

## 3. Pinning images, actions and models

| What | How it is pinned | Tool / check |
|---|---|---|
| Container images | `name:tag@sha256:<digest>` in every Dockerfile, `docker-compose.yml` and the CI matrix | `python scripts/pin_images.py --ollama-tag <release> --write` (on a machine with Docker); `scripts/check_pins.py` in CI |
| GitHub Actions | Full 40-character commit SHA, tag in a comment | `scripts/check_pins.py` |
| qwen3:8b | Exact name and short Ollama ID checked after pull (`OLLAMA_MODEL_ID`, default `500a1f067a9f`); the full manifest SHA-256 remains outstanding | `ollama-pull` service in `docker-compose.yml`; AI-BOM gate still reports missing full hashes |
| all-MiniLM-L6-v2 | `RAG_MINILM_REVISION` (40-char commit) + `RAG_MINILM_SHA256` (of `model.safetensors`), enforced at load | `app/rag/embeddings.py` |

## 4. Model files

Only non-executable weight formats are allowed: **safetensors** (MiniLM) and **GGUF** (Ollama).
Pickle-based formats (`.bin`, `.pt`, `.pkl`, …) can run code when loaded and fail CI
(`scripts/check_model_files.py`) unless scanned with ModelScan and allow-listed with a justification.

## 5. Admission record: `mcp` (MCP Python SDK)

Used by the MCP server and the harness. Checked on 2026-12-06 against the PyPI JSON API.

| Check | Result |
|---|---|
| Package / version | `mcp==2.3.0`, proposed in M1 supply-chain inventory (SC-13); used by `mcp_server/` and `digital_bazaar_harness/` |
| Exists | Yes: https://pypi.org/project/mcp/ (summary "Model Context Protocol SDK"), 2.3.0 uploaded 2026-10-02 |
| Correct package | Registry links to the official repository https://github.com/modelcontextprotocol/python-sdk and docs https://py.sdk.modelcontextprotocol.io/. Look-alikes checked and **rejected**: `modelcontextprotocol` (a scaffolding CLI by an individual, 3 releases), `python-mcp` (unrelated prompt-management service, 2 releases, no repository), `mcp-python` (a Python REPL MCP server by an individual, 4 releases). `mcp-sdk` does not exist. |
| Credible maintainer | Published by "Model Context Protocol a Series of LF Projects, LLC" (Linux Foundation project), MIT licence, 73 releases since 2024-11-20, latest 2026-10-02 |
| Pinned | `mcp==2.3.0` with both file hashes in `mcp_server/requirements.lock` and `digital_bazaar_harness/requirements.lock`; they match PyPI's published SHA-256 for `mcp-2.3.0.tar.gz` (`8b147a50…`) and `mcp-2.3.0-py3-none-any.whl` (`dd0c44c0…`) |
| Decision | Registry/project links and published hashes revalidated during automated review. **Human admission approval pending.** Reviewer: [name], PR: [link] |
