# Digital Bazaar — agent harness

Reference implementation of M1 sections 2.2, 8 and 9.3. Python 3.11+. The loop itself uses only the standard library. No database access. The supplied MCP adapter requires the Python MCP SDK (not installed or live-tested here).

## Run unit tests

```sh
python -m unittest discover -s tests -v
```

## Integration

Place this directory in your repository. Coordinate actual endpoint names and schemas with the backend/MCP engineers before merging. The HTTP service listens internally on port 8080; POST `/run` with `X-Service-Key` and JSON `{ "scope": { "buyer_id": "b", "listing_id": "l", "seller_id": "s", "negotiation_id": "n", "run_id": "r", "message_id": "m", "credential": "backend-issued-token" }, "buyer_message": "Can you offer a discount?" }`. The trusted backend, not the browser, constructs this request. The backend must verify all scope fields against the credential at each endpoint; do not trust the incoming IDs. Use a distinct service identity for the agent and secure internal service authentication.

BackendHTTP proposes these internal POST endpoints (all under `/internal/agent/`):

| Path | Request beyond scope | Response |
|---|---|---|
| authorize | none | `{"enabled":true,"step":"negotiating","allowed_tools":["make_offer"]}` |
| history | none | `{"events":[]}` |
| history/append | events | `{}` |
| context | buyer_message | listing_public, other_listings, extracted_reference, policy_decisions, seller_image_descriptions, manifest |
| audit | event | `{}` |
| escalate-only | none | `{}` |
| validate-reply | text | `{"text":"validated buyer-facing response"}` |

History event types: `{ "kind":"buyer", "text":"..." }` and `{ "kind":"action", "tool":"make_offer", "receipt":{"status":"approved","offer_id":"o1","price_cents":27000} }`. Backend must use authenticated buyer/listing/negotiation scoping, row-level security, lifecycle deletion on close and concurrency locking across workers. Do not persist retrieval, raw tool results, model reasoning or credentials as chat history. The harness local lock is only single-process protection. Backend should deduplicate message IDs and enforce global daily quotas. 

Context must contain only public listing projections, scoped and quarantined fixed-field extracted references, safe policy decisions, typed image descriptions and a context manifest (versions, source IDs/hashes). Never include reserves, raw seller rules, raw retrieved text, or confirmation tokens even nested in allowed keys. This is an upstream contract, not a guarantee from top-level filtering. JSON framing labels content as data, not a proof against injection. Backend must implement extraction C-32 and reply validation C-15, including number checks and fixed fallback, plus frontend sanitization. Current adapter groups context in one labeled untrusted JSON block rather than M1's separate blocks.

Tool schemas in `harness.py` are proposed contracts, not taken verbatim from M1 (which does not specify exact schemas). Prices are integer cents. Align schemas with your MCP server and pin/review manifest in CI. MCP returns `structuredContent` with `status` and optional offer_id, deal_id, price_cents, hold_id. The agent strips other receipt fields. Backend must validate seller/listing ownership, price ladder, reserve, shipping options, quotas, current step, idempotency and kill switch inside every write transaction. Treat call ID as idempotency key. The `accept_deal` model schema takes only offer ID: backend retrieves the single-use buyer confirmation token internally and enforces finance approvals; never pass the token to the model. Escalation has no recipient/body and listing edit is proposal only. MCP must log authoritative args, results, policy decisions and approver to the hash-chained audit sink; harness audit events supplement this (not full C-19). Use credential fingerprints rather than storing live credentials in logs.

## Docker

`compose.agent.yml` is a merge fragment, not a complete marketplace deployment. Backend and MCP must join the private network. Provision and verify Ollama model weights offline in the external `ollama_models` volume before launch. Set reviewed `PYTHON_IMAGE`, `OLLAMA_IMAGE` digests, `OLLAMA_MODEL` tag mapped to verified manifest, and service secrets. No model or harness host port is published. After dependency admission, use your team's lock tool (e.g. pip-tools with `--generate-hashes`) to produce `requirements.lock` from `requirements.in`, then review and scan it. The Docker build intentionally requires that lockfile and a pinned base image; no fabricated hashes supplied. Merge with existing Compose file, adjusting build paths and service URLs. Model API and MCP transport compatibility must be verified in your environment.

## Controls and limitations

Local controls: strict seven-tool and step allow-list, schema validation, eight attempted calls and two dispatched side effects per buyer turn, duplicate detection, three rejections request escalation-only transition, pre-run/pre-call authorization, bounded context, per-process active-run lock, structured receipt projection. Multi-tool responses are rejected. Timeouts use a 60-second budget with bounded model and MCP requests; synchronous backend HTTP calls and socket reads can exceed a hard wall-clock deadline, so enforce a service deadline in deployment. An ambiguous write result stops without retry. Backend must recheck permissions/kill switch at commit; a race cannot be solved by harness alone. Escalate-only changes state, not a direct notification; backend owns seller handoff. The harness records buyer messages and receipts, not assistant text (matches M1's limited memory). Raw model output is never used to commit business state. Context/token caps are approximate byte limits, not exact tokenizer accounting. Production queue limits, daily budgets, cross-process concurrency, authentication/TLS, revocation, role-claim detection and protected persistent audit are backend/platform responsibilities.

Tests use synthetic mocks, not live Ollama, MCP, PostgreSQL or a deployed marketplace. They establish local behavior only. No claim that full M1 controls are verified. Add end-to-end tests for policy/price floor, finance, confirmation token, RLS, kill switch during execution and context minimization. Disclose AI-assisted code and review it before merging per course requirements.
