# Digital Bazaar — Phase 1 Foundation

FastAPI backend, React/TypeScript frontend, local PostgreSQL setup, mock service integrations and workflow tests.

**INSECURE LOCAL DEVELOPMENT ONLY.** No actual authentication, RBAC, agent credential validation, price enforcement, or network isolation. Every API caller can currently invoke every route, including private rules and admin routes. The pause flag is stored but not enforced. Never expose the server to a network or use real data. Bind to 127.0.0.1 only. All money and notifications are simulated. This is not the finished Milestone 2 submission.

## Run (Windows PowerShell)

Use Python 3.11 or newer (this setup was verified with Python 3.13.2). Open a terminal in `digital-bazaar-backend`.

Prerequisites: Python, Node.js 22.12+ and PostgreSQL (verified with 18.4). PostgreSQL's `bin` directory should be on PATH; the database helper also checks the default Windows installation directory.

```powershell
.\scripts\setup.ps1
.\scripts\postgres.ps1 setup
.\scripts\start.ps1 -Port 8002 -Reload
```

The convenience scripts target Windows PowerShell. For macOS/Linux, create `.venv` with `python3 -m venv .venv`, install `requirements.txt`, configure a local PostgreSQL connection in `.env`, and run `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8002`. Run `npm ci` and `npm run dev` inside `frontend` in a second terminal.

Use Node.js 22.12+ (verified with 22.14.0) for the React frontend. The setup command installs both Python and frontend dependencies. In a second terminal, run `.\scripts\frontend.ps1`, then open http://127.0.0.1:5173 for the product collection. The page loads real API data and handles loading, errors and empty results. Accounts, negotiation screens and role dashboards are later work.

Visit http://127.0.0.1:8002/docs for Swagger, or /health. Press Ctrl+C in each server terminal to stop it. Port 8002 avoids older servers that may still use SQLite on 8000/8001. The frontend forwards `/api` and `/health` to port 8002 through Vite's development proxy. For another API port, copy `frontend/.env.example` to `frontend/.env.local`, edit `BACKEND_URL`, and restart Vite. No database credentials belong in the frontend. No virtual environment activation is needed.

The database is seeded on first launch and existing activity is preserved on restart. `postgres.ps1 setup` creates an isolated PostgreSQL cluster in ignored `.local/postgres/`, bound to `127.0.0.1:55432`, with a generated admin credential and a separate non-superuser `bazaar_app` login owning database `digital_bazaar`. It does not modify the existing Windows PostgreSQL service. Local credentials are stored in ignored files; the API automatically reads the generated root `.env`. Shell variables take precedence. The setup command preserves an existing `.env` and reports a configuration mismatch instead of overwriting it.

On subsequent days, use `.\scripts\postgres.ps1 start` before launching the API; use `status` to check it, or `stop` after stopping the API. This project cluster is not registered as an auto-start Windows service. PostgreSQL integration is verified by running the workflow suite in temporary schemas. Schema creation still uses `create_all`; Alembic migrations are pending. Existing SQLite `bazaar.db` is preserved and its records are not migrated; PostgreSQL starts with fresh synthetic records. Without `.env` or `DATABASE_URL`, the backend still falls back to project-root SQLite.

## Repository contents

```text
app/          Backend API, models, schemas and mock integrations
frontend/     React application and npm dependency lockfile
scripts/      Environment, database, server and test commands
tests/        Backend functionality and database integration tests
```

Track these folders and the root configuration/documentation files, including both `.env.example` files and `frontend/package-lock.json`. Generated dependencies (`.venv`, `node_modules`), local database state (`.local`, `*.db`), credentials (`.env`), caches and builds (`dist`) are ignored. Keep these local files on your computer; they are recreated by setup commands and must not be included in commits or source archives.

## Current setup scope

The backend setup milestone is complete: repeatable environment setup, local startup, synthetic seed data, mock integration boundaries, typed API response contracts and isolated workflow tests. Swagger groups endpoints by purpose and shows response objects; “Example Value” is documentation, while “Server response → Response body” contains an executed request's result.

React/Vite/TypeScript and local PostgreSQL are now set up and connected to the API. The remaining phase 1 coordination item is agreement with teammates on integration contracts and shared database deployment details. Team interfaces remain provisional. Full frontend dashboards, authentication, security enforcement, database migrations and live teammate integrations remain later work.

## Try it in Swagger

Every path below has prefix `/api/v1`. Amounts are integer cents. Synthetic IDs: buyer 1, seller 2, admin 3, finance 4, second buyer 5; camera listing 1 ($300), lens listing 2 ($350).

1. GET `/listings`.
2. POST `/negotiations` with `{"buyer_id":1,"listing_id":1}`. Copy returned `id` as `nid`.
3. POST `/negotiations/{nid}/messages` with `{"content":"Would you accept $270?"}`. This stores the message and a mock reply; it does NOT call an LLM.
4. POST `/internal/negotiations/{nid}/tools/make_offer` with `{"price_cents":27000}`. Copy returned `id` as `oid`. This simulates a future MCP request.
5. POST `/offers/{oid}/confirm` (no body).
6. POST `/internal/offers/{oid}/tools/accept_deal` (no body). Copy returned `id` as `did`.
7. POST `/dev/deals/{did}/pay` (no body). Mock escrow succeeds and stock is decremented.
8. GET `/admin/events` to inspect basic development events (NOT a secure audit trail).

For finance, reset the database and repeat using `create_bundle` instead of `make_offer` with `{"price_cents":60000,"listing_ids":[1,2]}`. After accepting the deal, GET `/finance/approvals`, then POST `/finance/approvals/{did}` with `{"approved":true}`. Finally use mock pay. The threshold is per deal only, not the cumulative daily rule in M1.

## Architecture and integration boundaries

- `app/models.py`: business data tables, including private seller rules separate from public listings.
- `app/schemas.py`: typed HTTP input and response models for Swagger and future clients.
- `app/seed.py`: synthetic demo records, preserved across restarts.
- `frontend/`: React/Vite/TypeScript product collection, typed API client, development proxy and npm lockfile.
- `scripts/postgres.ps1`: setup, start, stop and status for the project database.
- `app/api/routes.py`: development endpoints and preliminary workflow operations. Routes are intentionally centralized in this first scaffold; refactor business writes into service modules before security integration.
- `app/services/workflow.py`: common business persistence helpers and development events.
- `app/services/policy_engine.py`: future policy boundary; effective minimum helper is NOT called on writes.
- `app/security/`: documented future authentication, authorization, credential and tool permission modules.
- `app/integrations/ports.py`: replaceable agent, ingestion, payment and notification protocols and local mocks. No network calls.
- `tests/`: basic business flow tests, not security verification evidence.

MCP teammate should call internal REST routes, not PostgreSQL. Agent teammate replaces MockAgent through AgentPort. RAG teammate replaces MockIngestion and agrees on listing/version and retrieval contracts; no image upload or retrieval yet. Output sinks teammate replaces payment and notification mocks and defines shipping sandbox interface. Exact contracts are provisional. The submitted M1 says no agent read tools; this scaffold follows that design, with six action routes and no `update_listing` tool pending team agreement. Seller listing editing is separate. No agent-generated changes to seller rules are implemented.

## Deferred work (not implemented security controls)

Human login/session/MFA; RBAC and ownership; agent/MCP credentials; workflow allow-list; effective minimum and reserve secrecy, counter ladder, quotas; bundle seller scoping; shipping policy; hold blocking/expiry enforcement; cumulative daily finance rules; confirmation tokens; stock locking/idempotency and stale rule checks; append-only hash-chained audit of all calls; kill-switch enforcement; DB grants and public view; sanitized outputs; photo uploads/ingestion; real service integration; refunds, disputes and delivery/release; migrations; Docker and CI. Do not claim these as completed controls.

## Tests

Run `.\scripts\test.ps1` for isolated in-memory SQLite tests. Run `.\scripts\test.ps1 -Postgres` for the same suite against the configured PostgreSQL database: each test creates and drops its own randomly named schema, leaving application tables untouched. Five tests cover setup/Swagger contracts, seeded products, new listing IDs after seeding, the ordinary confirmation/payment flow with stored messages, and finance-gated bundles. These are functionality checks, not security verification. A third-party Starlette/AnyIO deprecation warning is currently emitted; tests pass.

For the frontend, run `npm.cmd run build` inside `frontend` for TypeScript checks and a production build. Use `npm.cmd ci` to restore the exact dependency versions in `package-lock.json`. Vite's proxy is for local development; production frontend hosting and API routing are not configured.
