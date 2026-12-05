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

## Option A: Docker (lab)

Needs Docker Desktop/Engine with Compose, ~16 GB RAM for `qwen3:8b` (GPU recommended).

```powershell
python scripts/compose_secrets.py                       # once: keys + env files in .local/compose/
docker compose --profile setup run --rm ollama-pull     # once: downloads OLLAMA_MODEL (default qwen3:8b)
docker compose up --build -d
docker compose exec backend python -m app.rag.demo_seed # once: listings text, policies, canary listing, index
```

Open http://localhost:8080. Demo passwords: `.local/compose/demo-accounts.json`.
Swagger (local only): http://127.0.0.1:8000/docs.

- Smaller model: set `OLLAMA_MODEL=qwen3:1.7b` (env var or a `.env` next to the compose
  file) for both the pull and `up`.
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

## Option B: no Docker (laptop or lab without Docker)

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

- The harness gives a whole buyer turn 60 s. A CPU-only 8B model can exceed that; the
  buyer then gets the fixed fallback reply. Use a GPU or a smaller model.
- `RAG_EMBEDDER=hash` (default) matches words, not meaning. For the demo, build with
  `INSTALL_RAG_MODEL=true`, set `RAG_EMBEDDER=minilm` and the two `RAG_MINILM_*` pins.
- Image digests are not pinned yet (TODO for the platform/supply-chain owner).
