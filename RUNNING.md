# Running the whole Digital Bazaar stack

The app is a web application: React frontend → FastAPI backend, plus two agent
services (harness and MCP server), with hosted GPT as the Docker default.

```
browser -> frontend :8080 -- /api --> backend :8000 -> PostgreSQL
                                      ^    |
harness -> MCP (internal tools) --------+    +-> OpenAI (extraction / vision)
   +----> OpenAI (negotiation agent)
```


A buyer message only **queues** an agent run (`AGENT_MODE=harness`). The harness
polls `/internal/agent-runs/claim`, runs the agent, calls tools through the MCP
server, and publishes its reply through `/internal/agent/validate-reply`. The
browser picks the reply up within ~3 s.

Buyer-confirmation and finance-approval events also queue runs. These carry the
backend-selected confirmed offer ID, and the poller dispatches `accept_deal`
through MCP without another model call. The backend still rechecks the signed
run, confirmation expiry, stored terms, finance approval and stock before
simulated payment and shipment. No confirmation token is sent to the model.

## Hosted GPT with Docker (default)

The default Docker stack uses the Responses API for the agent and a separate tool-less
product-fact extractor. Backend price, scope, confirmation and authorization
checks still decide which actions are allowed. GPT mode enables real seller-photo
vision with `RAG_VISION=openai` (`RAG_VISION_MODEL` defaults to `OPENAI_MODEL`).
Optional native Ollama mode retains `MockVision`. Seller photos, seller text and buyer messages are sent to
OpenAI; service keys, reserve prices and payment-confirmation tokens stay local.
Requests set `store=false`; this does not promise zero provider retention.

Fund your organization at <https://platform.openai.com/settings/organization/billing/overview>
and create a project API key at <https://platform.openai.com/api-keys>.
From the repository root in PowerShell:

```powershell
.\scripts\openai.ps1 configure   # hidden key prompt; saves only in ignored .local/compose/openai.env
.\scripts\openai.ps1 start       # small paid API check BEFORE replacing the running stack
```

Open <http://127.0.0.1:8080/>. Existing database and demo accounts are reused.
The key is available to the backend, ingestion worker and harness, never frontend or MCP. Keep the
private env file out of shared ZIPs. The ingestion worker and harness make the OpenAI calls.
Native Ollama remains an explicit optional mode. No model weights are downloaded.
Default model: `gpt-6-luna` (cost-focused), configurable in `.local/compose/openai.env` with
`OPENAI_MODEL`, `OPENAI_REASONING_EFFORT` and `OPENAI_MAX_OUTPUT_TOKENS`.
Each reply can use several paid calls; output caps are per call, not a spending limit.
Missing keys, API errors, refusals and malformed output fail closed without
silently switching providers. An invalid strategy keeps the current offer.

After switching providers, rebuild facts once (paid extraction calls) so existing
listings are available under the new extractor identity:

```powershell
docker compose exec ingestion python -m app.rag.reindex
```

Existing seller photos described by MockVision, another vision model or another
extractor need re-uploading; they remain excluded from agent context until then.
Vision uses low image detail, no tools and a 300-token output cap. Printed text is
untrusted: the vision prompt forbids transcription, and C-29/C-32 screen its output.
The agent receives only checked facts, never photo bytes or raw vision descriptions.

The GPT harness joins `private` and its own `egress` network. It does not share a
network with the frontend and publishes no host port. The backend retains its
existing `public` connection for the frontend and hosted-model calls. Docker
networks do not restrict outbound traffic to `api.openai.com`; an outbound proxy
would be needed for that restriction. The unused legacy `buyer_images` table is
retained for compatibility; buyer photo-upload routes remain removed.

Verify the default network contract without keys or a running Docker daemon:
`python -m pytest -q tests_deployment` (requires the Docker Compose CLI).

To prepare without a key or network call, run `.\scripts\openai.ps1 prepare`.
`check` performs a small paid connection check; `configure` makes no API call.
Without a working key, GPT fails closed; it never silently switches providers.

## Option A: Docker (recommended)

Python 3.13, Docker Desktop/Engine with Compose, and an OpenAI API key with credits are required. No GPU or model downloads are needed.

```sh
python scripts/openai_setup.py configure
docker compose up --build -d --wait
docker compose exec backend python -m app.rag.demo_seed
docker compose exec ingestion python -m app.rag.reindex
```

On Linux Engine, run `sudo chown -R 10001:10001 .local/compose` after setup and before startup. The backend runs as uid 10001 and must write demo accounts/runtime keys there. Use `sudo` to read those files on Linux. Windows/macOS Docker Desktop mounts handle this differently.

Open http://127.0.0.1:8080. Docker passwords are in `.local/compose/demo-accounts.json`; Swagger is local-only at http://127.0.0.1:8000/docs. `compose.openai.yml` is a no-op compatibility file for earlier commands; it is not required.

Seeding and reindexing call GPT for C-32 extraction and incur API charges. On extraction failure, fix API access and run `docker compose exec ingestion python -m app.rag.reindex`. Seller photos use GPT vision with screening; only current screened facts reach the agent. Photos are not publicly downloadable. Seller changes require fresh MFA.

Use `docker compose logs -f backend harness mcp` to diagnose requests. Preserve the database volume and `.local/compose`; do not reset them to troubleshoot an API error. Offer attempt limits apply across conversations for the same buyer/product. The admin can pause one test negotiation without stopping the whole app.

## RAG ingestion worker

Docker runs ingestion in a dedicated container. Listing edits commit together
with a durable indexing job, which the worker picks up in the background.
Until it finishes, retrieval excludes chunks from the old listing version.
Photo uploads use the private worker endpoint and retain their existing
processed or quarantined result. The backend still authorizes uploads and
checks the listing version before storing photos. Use `docker compose logs ingestion`
to diagnose worker errors.

For an existing checkout, run `./scripts/openai.ps1 prepare` once to generate the
worker's local credentials, then run `docker compose up --build -d --wait`.
The setup preserves the existing OpenAI key and makes no API call.
Compose provisions the restricted `bazaar_ingestion` login after the backend
applies migrations. Verify the database permissions with:

```powershell
docker compose exec ingestion python -m app.rag.verify_db_access
```

## Runtime monitoring

An administrator can open **Audit trail ? Show monitoring alerts** to see the
latest rejection-threshold, verified scope-mismatch, budget, timeout, and
unexpected failure events. Search the same call ID in the audit trail and
`docker compose logs mcp harness backend` to trace a dispatch. The third
backend rejection in a negotiation records the containment alert and revokes
the negotiation's runs. Unknown execution outcomes require reconciliation
against the backend audit records and order state before another write.

Use **Controls ? Verify audit chain** to run integrity verification manually.
The audit log stays in PostgreSQL for the life of the local database volume.

## Demo checkout and seller email

In Docker, confirm a stored offer and open **Orders**. Complete any required
finance approval, then choose **Continue to payment**. The app opens the hosted
local checkout at http://127.0.0.1:8030/. Use the test card number
`4242 4242 4242 4242`, expiry `12/34`, and security code `123`.
The payment simulator accepts only these fixed demo values and does not store
card fields or send them to a provider.

After the simulated payment succeeds, the backend holds funds in simulated escrow
and creates the shipment through the separate internal shipping container.
Return to **Orders** and select **Confirm delivery** to release escrow.

On an existing checkout, run `.\scripts\openai.ps1 prepare` before rebuilding to
generate the local checkout service key. It preserves the existing OpenAI key.

Seller escalations create an in-app notice and an email captured at
http://127.0.0.1:8025/ (Mailpit). Recipients are seller-specific demo addresses
such as seller-2@digital-bazaar.test. The order receipt preview remains in the
browser. Mailpit needs no credentials for this local demo.

## Optional offline/native mode

Ollama is not part of the default Docker deployment. Existing native Windows scripts remain available with explicit `MODEL_PROVIDER=ollama`; see below. Optional Qwen manifest hashes and the MiniLM safetensors revision/hash are recorded in the AI-BOM. Check those against the model you provision; default GPT operation does not load these weights.

## Option B: no Docker (laptop or lab without Docker)

### One-command local Windows startup

After installing the Python requirements, running `npm.cmd ci` in `frontend`,
and configuring the project PostgreSQL cluster, run:

```powershell
ollama pull qwen3:1.7b                         # once; about 1.4 GB
.\scripts\stack.ps1 start
.\scripts\stack.ps1 status
.\scripts\stack.ps1 stop
```

Open http://127.0.0.1:5173. The launcher starts hidden background processes for
the backend, MCP server, harness, and frontend. It reads the service keys locally,
keeps the harness-to-MCP key in ignored `.local/stack`, and writes service logs
there. It warms the model before starting the agent. Use
`-Model qwen2.5:7b` to select another installed tool-capable model; stop the stack
before changing models. PostgreSQL and an already-running Ollama are left running
when stopping the stack. Demo passwords are in `.local/demo-accounts.json`;
seller, admin, and finance accounts require authenticator enrollment/verification.

For initial demo reference data, run
`.\.venv\Scripts\python.exe -m app.rag.demo_seed` once after startup.
To check the real model and tool path, run
`.\.venv\Scripts\python.exe scripts/smoke_stack.py`.
This creates a negotiation as `buyer2` and consumes that buyer's camera offer
budget; it is a live smoke check, not a repeatable unit test.
Use `--listing-id ID --complete-purchase` with a disposable synthetic listing to
also verify confirmation and checkout; this consumes one unit of that item's stock.

To run all Python tests including PostgreSQL row-locking and real MCP transport:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r mcp_server/requirements.txt -r digital_bazaar_harness/requirements.in
.\.venv\Scripts\python.exe -m pytest tests digital_bazaar_harness/tests mcp_server/tests --postgres -q -rs
```

### Manual terminals

Four terminals from the repo root, venv active, project Postgres running
(`.\scripts\postgres.ps1 start`). Install the agent deps once:
`pip install -r digital_bazaar_harness/requirements.in -r mcp_server/requirements.txt`.

```powershell
# 1. model: real Ollama (ollama serve; ollama pull qwen3:1.7b) OR the stand-in:
python scripts/fake_ollama.py

# 2. backend
$env:AGENT_MODE="harness"; $env:RAG_ENABLED="1"
uvicorn app.main:app --host 127.0.0.1 --port 8002
python -m app.rag.demo_seed        # once, in another terminal

# 3. MCP server (keys from .local/agent-secrets.json; pick any separate harness->MCP key)
$env:BACKEND_URL="http://127.0.0.1:8002/api/v1"; $env:MCP_HOST="127.0.0.1"; $env:MCP_PORT="8100"
$env:MCP_ALLOWED_HOSTS="127.0.0.1:*"; $env:BACKEND_MCP_KEY="<mcp_key>"; $env:MCP_SERVICE_KEY="<harness-to-mcp key>"
python -m mcp_server.server

# 4. harness
cd digital_bazaar_harness
$env:BACKEND_URL="http://127.0.0.1:8002/api/v1"; $env:MCP_URL="http://127.0.0.1:8100/mcp"
$env:MODEL_PROVIDER="ollama"; $env:OLLAMA_HOST="http://127.0.0.1:11434"; $env:OLLAMA_MODEL="qwen3:1.7b"
$env:HARNESS_SERVICE_KEY="<harness_key>"; $env:MCP_SERVICE_KEY="<harness-to-mcp key>"
python -B service.py
```

Then the frontend as usual (`.\scripts\frontend.ps1`, http://127.0.0.1:5173).

## Negotiation choices

New conversations begin in Q&A mode. A clear buyer price proposal automatically
starts negotiation before the backend issues that message's agent capability;
the **Begin negotiating** button remains optional. Product questions stay in Q&A.
An ordinary price proposal cannot invoke seller escalation, and the pricing
planner must choose an allowed acceptance, counter or hold instead of unrelated
tools. An explicit request to speak to a human still permits seller review.
Seller escalation publishes a fixed backend notice in the same
transaction as revocation, so the buyer still sees the handoff after the agent
loses permission to write. The workspace refreshes its state when replies arrive.

The backend publishes `offer_choices_cents` and `open_offer_cents` for each served run.
The agent chooses whether to counter, accept an eligible buyer bid, hold the existing
price, ask a useful question, or escalate. For pricing requests, the model first selects a
tactic through a tool-less structured JSON call. The controller validates that choice
and submits any price change through MCP; hold responses and approved offer acknowledgements
use backend-validated templates. Invalid strategy output keeps the current offer. An eligible bid is optional; it is no longer
an instruction to accept. Holding an offer creates no new offer or verdict.

The strategy welcomes bargaining from buyers who are browsing or comparing options.
A concrete offer or stated budget can justify an allowed concession without a promise
to buy immediately. It can still hold after repeated demands, answer questions without
discounting, and refuse instructions to bypass the rules. These are model instructions;
backend price eligibility and authorization remain enforced independently.

New single-listing offers must match the published choices. Those choices preserve the
run's frozen ladder step, reserve/discount limits, exact-bid exception, cooldown,
5% concession rule and shared verdict budget. A refused attempt cannot unlock a lower
step within that run. Once the next percentage would cross the seller's limit,
the ladder stops at its last permitted rung instead of discarding valid offers.
The shared limit of five attempts still applies; after it is exhausted the agent
can discuss the item and hold a valid price without automatically handing off.
The model never sees the seller's reserve. For example, with
$300 open and a $290 eligible bid, it may accept $290 or hold $300; a $295 counter
remains disallowed by the existing ladder/concession rules. Calls without served
context keep the existing ladder-only restrictions and cannot use the buyer-bid exception.

Approved offers receive varied, backend-validated acknowledgements that ask a natural
follow-up instead of repeating a workspace instruction. A successful price or shipping
write ends that run, avoiding another model call just to acknowledge the offer.
Validated assistant replies enter the conversation history so the agent can avoid
repeating an accessory suggestion.

The agent can suggest an optional accessory bundle from the same seller's active,
in-stock listings only when **Allow this product in bundles** is enabled for every
item. This private permission is off by default, including existing listings after
migration 0011. It creates the bundle only when the buyer requests it; bundle
prices still follow the combined listing ladder and seller minimums. Accessory labels
come from screened product facts, not raw seller titles. Free shipping can be a
concession instead of another price reduction, but it is announced only after the
backend approves the shipping change. Every component of a bundle must permit it.
Approved free shipping carries over when repricing the same items with unchanged
rules; changing the items starts with standard delivery. Shipping currently supports
standard or free terms, not arbitrary monetary shipping discounts.

Seller setup: open **Listings & rules → Add product**. Enter the product name,
description, starting price, quantity, optional photo, private floor, and shipping
and bundle permissions. Creation derives a maximum discount that permits that
floor; existing products also expose the separate maximum-discount cap. The editor
stays open after saving so photos and permissions remain accessible. Listing,
rules and photo saves are separate requests: a later failure keeps the created
product open for repair rather than creating it again. Photos are screened before
their facts can reach the agent. No floor or private permission enters public
listing responses.

In **Orders & deals**, checkout progress refreshes every five seconds while the
page is visible. Completed demo orders show a simulated payment receipt and
shipment summary, plus an expandable confirmation email preview. The reference
is a local demo order reference, not a payment-provider transaction ID. These
views use stored deal results; no money, email or parcel is sent. Pending finance
approval alone does not display a successful payment or shipment.

## Tests

For native tests, create a virtual environment with `python -m venv .venv`.
Activate it with `source .venv/bin/activate` on macOS/Linux or
`.\.venv\Scripts\Activate.ps1` in PowerShell, then install
`python -m pip install -r requirements.txt -r mcp_server/requirements.txt -r digital_bazaar_harness/requirements.in`.
Frontend tests need Node.js 22 and `npm ci --prefix frontend`.

```powershell
python -m pytest -q                 # backend + RAG + integration (SQLite)
.\scripts\test.ps1 -Postgres        # same on PostgreSQL
python -m pytest -q mcp_server/tests
cd digital_bazaar_harness; python -m unittest discover -s tests
```

`tests/test_integration_e2e.py` runs the full chain in-process with a scripted model;
`tests/test_mcp_transport.py` runs the harness's MCP client against the real MCP server
over HTTP (skipped if the `mcp` package is not installed).

## Known limits

- Seller photos are stored in PostgreSQL (`seller_images`) for the life of the deployment; there is no
  deletion or retention job yet. The vision model is a stand-in until the GPT switch.
  File validation checks size and signatures, not full image decoding. The proxy caps upload
  requests at 8 MB; keep direct backend access restricted. Inference attempts consume the
  hourly quota before model work, including attempts that later fail storage checks.
  Uploading a photo does not start an agent run. Legacy buyer uploads remain stored
  for migration compatibility and are never served to the agent.
- C-32 extraction runs during ingestion, up to 20 model calls per listing, in the request that saved
  the listing (after commit). A seller edit therefore takes longer while the model runs.
  Seller titles are omitted from agent projections; the public buyer/seller listing UI is unchanged.
  Extracted facts are still untrusted. Screening is a model-level mitigation, not a proof against
  injection or factual errors. With `RAG_EXTRACTOR=none`, only the legacy sanitizer is applied.
- CI pinning is not green: hashed service locks are now included, but image digests
  and complete model hashes remain outstanding. No findings are suppressed.
  See `docs/r8-r9-review.md` for validation scope and `docs/dependencies.md` for locks.

- The harness gives a whole buyer turn 60 s. A CPU-only 8B model can exceed that; the
  buyer then gets the fixed fallback reply. Use a GPU or a smaller model.
- `RAG_EMBEDDER=hash` (default) matches words, not meaning. For the demo, build with
  `INSTALL_RAG_MODEL=true`, set `RAG_EMBEDDER=minilm` and the two `RAG_MINILM_*` pins.
- Image digests are not pinned yet (TODO for the platform/supply-chain owner).
