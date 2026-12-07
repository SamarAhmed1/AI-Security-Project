# Running the whole Digital Bazaar stack

The app is a web application: React frontend → FastAPI backend, plus three agent
services (harness, MCP server, Ollama) on a private network.

```
browser ──► frontend (nginx :8080) ──/api──► backend :8000 ──► PostgreSQL
                                               ▲   ▲
             harness ──claim/context/reply─────┘   │ tool routes
               │  └──── MCP (streamable HTTP) ──► mcp :8000 ───┘
               └──── /api/chat ──► ollama :11434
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

## Hosted GPT with Docker (optional)

The GPT profile uses the Responses API for the agent and a separate tool-less
product-fact extractor. Backend price, scope, confirmation and authorization
checks still decide which actions are allowed. GPT mode enables real seller-photo
vision with `RAG_VISION=openai` (`RAG_VISION_MODEL` defaults to `OPENAI_MODEL`).
Ollama mode retains `MockVision`. Seller photos, seller text and buyer messages are sent to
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
The key is passed only to backend and harness, never frontend or MCP. Keep the
private env file out of shared ZIPs. The profile gives those two services internet
access; the default Ollama profile remains available. No model weights are downloaded.
Default model: `gpt-6-luna` (cost-focused), configurable in `.local/compose/openai.env` with
`OPENAI_MODEL`, `OPENAI_REASONING_EFFORT` and `OPENAI_MAX_OUTPUT_TOKENS`.
Each reply can use several paid calls; output caps are per call, not a spending limit.
Missing keys, API errors, refusals and malformed output fail closed without
silently switching providers. An invalid strategy keeps the current offer.

After switching providers, rebuild facts once (paid extraction calls) so existing
listings are available under the new extractor identity:

```powershell
docker compose --env-file .local/compose/openai.env -f docker-compose.yml -f compose.openai.yml exec backend python -m app.rag.reindex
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

Verify the merged network contract without keys or a running Docker daemon:
`python -m pytest -q tests_deployment` (requires the Docker Compose CLI).

To prepare without a key or network call, run `.\scripts\openai.ps1 prepare`.
`check` performs a small paid connection check; `configure` makes no API call.
Until the key and credits are ready, the existing Qwen stack remains running.

## Option A: Docker (lab)

Needs Docker Desktop/Engine with Compose, ~16 GB RAM for `qwen3:8b` (GPU recommended).

```powershell
python scripts/compose_secrets.py                       # once: keys + env files in .local/compose/
docker compose --profile setup run --rm ollama-pull     # once: downloads OLLAMA_MODEL (default qwen3:8b)
docker compose up --build -d
docker compose exec ollama ollama run qwen3:8b "hi"     # warm the model first (the extractor needs it)
docker compose exec backend python -m app.rag.demo_seed # once: listings text, policies, canary listings, index
```

The `demo_seed` step sends every seller listing through the C-32 extractor (a tool-less qwen3 call),
so run it **after** Ollama is up and warm. A listing that fails extraction is quarantined (not shown
to the agent); fix the cause and run `docker compose exec backend python -m app.rag.reindex`.

Open http://localhost:8080. Demo passwords: `.local/compose/demo-accounts.json`.
Swagger (local only): http://127.0.0.1:8000/docs.

- Smaller model: set `OLLAMA_MODEL=qwen3:1.7b` (env var or a `.env` next to the compose
  file) for both the pull and `up`. Also set `OLLAMA_MODEL_ID` to that model's reviewed
  ID: the pull check deliberately rejects a model that differs from the expected one.
- No internet at the lab: pull at home, then copy the `ollama_models` volume, or run
  `ollama pull` on a machine with access and copy its models folder.
- GPU: don't edit `docker-compose.yml`; put the `deploy:` block in a `docker-compose.override.yml`
  (loaded automatically, keep it out of git). Add `OLLAMA_KEEP_ALIVE: "-1"` there too.
- Linux (Docker Engine): after `compose_secrets.py`, run `sudo chown -R 10001:10001 .local/compose`
  or the backend exits with `PermissionError` (it runs as uid 10001). Read files there with `sudo cat`.
- Warm the model once before demoing (`docker compose exec ollama ollama run qwen3:8b "hi"`):
  a cold load takes ~90 s on the lab RTX 2080 and the harness gives a turn 60 s.
- The offer budget is per buyer + listing across conversations (5 verdicts). For repeated tests use
  `buyer2`, or reset the dev database: `docker compose down`, `docker volume rm ai-security-project_pgdata`,
  `docker compose up -d`, then `demo_seed` again.
- Logs: `docker compose logs -f harness mcp backend`. The harness logs nothing itself; its steps are in
  the audit table: `docker compose exec db psql -U bazaar_app -d digital_bazaar -c "SELECT id, kind, left(details::text,160) FROM events ORDER BY id DESC LIMIT 20;"`
- Kill switch: admin → pause agent (or `retrieval` to stop RAG only).
- Dual-LLM (C-32, R8): seller text is read by a separate qwen3 call with **no tools**; the agent only gets
  the extracted facts. Check it on the real model with repeated trials (model-level control):
  `docker compose exec backend python -m app.rag.extractor_canary --runs 20`. Report `containment`
  (must be N/N) and `useful_extraction`. `RAG_EXTRACTOR=none` turns it off (legacy cleaned-text path).
- Seller photos: open **Your listings**, edit a listing, and attach a JPEG, PNG or WebP
  (up to 5 MB, 5 per listing version, 5 per seller per hour). Uploads require ownership and fresh
  seller MFA. Buyers cannot upload photos. Only screened facts from the current listing
  version reach `seller_image_descriptions`; listing edits require re-uploading photos.
  Vision currently uses `MockVision`, a stand-in, before tool-less C-32 extraction.
  Failed screening is shown as "Held for review". Photos are not publicly downloadable.
- After enabling extraction or changing its model, run `python -m app.rag.reindex`
  in the backend environment. Legacy chunks and facts from another extractor are
  excluded until re-ingested. Each extracted chunk records a validated facts hash;
  missing, modified or invalid facts are not returned to the agent.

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
$env:OLLAMA_HOST="http://127.0.0.1:11434"; $env:OLLAMA_MODEL="qwen3:1.7b"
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
