## What changed

<!-- One or two lines. Link the threat / control IDs (e.g. T-07, C-29) if this touches a control. -->

## Checks

- [ ] `security-ci` is green, or every new red finding is logged in the remediation log (SF-xx) with a decision
- [ ] Tests added or updated for any control change (threat ID in the test name or docstring)
- [ ] No secrets, `.env`, `.local/` or `docker-compose.override.yml` in the diff

## New dependency? (admission rule, brief section 5.5 Part B; see docs/dependencies.md)

Fill this in for every new package, image, model, action or MCP server, especially one an AI assistant suggested:

- [ ] **It exists:** link to the registry page (PyPI / npm / Docker Hub / Hugging Face / GitHub)
- [ ] **It is the one we meant:** exact name checked against the official docs (no typosquat, no hallucinated name)
- [ ] **Credible maintainer:** publisher, age of the project, recent releases, download count
- [ ] **Pinned:** exact version + hash / digest / commit SHA, and added to the AI-BOM if it is a model, dataset or MCP server

## AI-assisted changes

- [ ] If an AI assistant wrote part of this PR: which tool, and a human reviewed every changed line before requesting review
