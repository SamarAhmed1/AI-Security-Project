# Digital Bazaar — Phase 3 Human Security

FastAPI backend with separated routes and business services, React/TypeScript frontend foundation, PostgreSQL, versioned migrations, mock integrations and workflow tests. API version: `0.3.0`.

**LOCAL DEVELOPMENT ONLY.** Human authentication, MFA, sessions, CSRF, role checks and ownership checks are implemented. Agent credentials, deterministic pricing controls, concurrency protection and kill-switch enforcement remain pending. Use synthetic data on 127.0.0.1 only; money and notifications remain simulated. This is not the finished Milestone 2 submission.

## Run (Windows PowerShell)

Use Python 3.11 or newer (this setup was verified with Python 3.13.2). Open a terminal in `digital-bazaar-backend`.

Prerequisites: Python, Node.js 22.12+ and PostgreSQL (verified with 18.4). PostgreSQL's `bin` directory should be on PATH; the database helper also checks the default Windows installation directory.

```powershell
.\scripts\setup.ps1
.\scripts\postgres.ps1 setup
.\scripts\start.ps1 -Port 8002 -Reload
```

The convenience scripts target Windows PowerShell. For macOS/Linux, create `.venv` with `python3 -m venv .venv`, install `requirements.txt`, configure a local PostgreSQL connection in `.env`, and run `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8002`. Run `npm ci` and `npm run dev` inside `frontend` in a second terminal.

Use Node.js 22.12+ (verified with 22.14.0) for the React frontend. The setup command installs both Python and frontend dependencies. In a second terminal, run `.\scripts\frontend.ps1`, then open http://127.0.0.1:5173 for the product collection. The page loads real API data and handles loading, errors and empty results. The frontend supports password sign-in, authenticator enrollment/verification and sign-out. Negotiation screens and role dashboards are later work.

Visit http://127.0.0.1:8002/docs for Swagger, or /health. Press Ctrl+C in each server terminal to stop it. Port 8002 avoids older servers that may still use SQLite on 8000/8001. The frontend forwards `/api` and `/health` to port 8002 through Vite's development proxy. For another API port, copy `frontend/.env.example` to `frontend/.env.local`, edit `BACKEND_URL`, and restart Vite. No database credentials belong in the frontend. No virtual environment activation is needed.

The database is seeded on first launch and existing activity is preserved on restart. `postgres.ps1 setup` creates an isolated PostgreSQL cluster in ignored `.local/postgres/`, bound to `127.0.0.1:55432`, with a generated admin credential and a separate non-superuser `bazaar_app` login owning database `digital_bazaar`. It does not modify the existing Windows PostgreSQL service. Local credentials are stored in ignored files; the API automatically reads the generated root `.env`. Shell variables take precedence. The setup command preserves an existing `.env` and reports a configuration mismatch instead of overwriting it.

On subsequent days, use `.\scripts\postgres.ps1 start` before launching the API; use `status` to check it, or `stop` after stopping the API. This project cluster is not registered as an auto-start Windows service. The API applies Alembic migrations before seeding. Existing SQLite `bazaar.db` is preserved and its records are not copied to PostgreSQL. Without `.env` or `DATABASE_URL`, the backend falls back to project-root SQLite, which uses the same migration history.

## Repository contents

```text
app/          Backend API, models, schemas and mock integrations
frontend/     React application and npm dependency lockfile
scripts/      Environment, database, server and test commands
tests/        Backend functionality and database integration tests
migrations/   Versioned schema changes and Alembic environment
```

Track these folders and the root configuration/documentation files, including both `.env.example` files and `frontend/package-lock.json`. Generated dependencies (`.venv`, `node_modules`), local database state (`.local`, `*.db`), credentials (`.env`), caches and builds (`dist`) are ignored. Keep these local files on your computer; they are recreated by setup commands and must not be included in commits or source archives.

## Current setup scope

The backend setup milestone is complete: repeatable environment setup, local startup, synthetic seed data, mock integration boundaries, typed API response contracts and isolated workflow tests. Swagger groups endpoints by purpose and shows response objects; “Example Value” is documentation, while “Server response → Response body” contains an executed request's result.

Phase 2 includes separated route modules, service-owned business operations, listing search/filtering/archiving, negotiation and deal lookup, offer replacement/rejection, pre-confirmation cancellation, readable holds, creation timestamps and tested migrations. Existing endpoint URLs are preserved. All collection endpoints return arrays ordered by ascending ID with `limit` (default 100, maximum 100) and `offset` (default 0).

Phase 3 adds Argon2id password hashes, revocable HttpOnly/SameSite cookie sessions, CSRF checks, TOTP MFA enrollment and verification, login/MFA attempt limits, password changes, role checks and ownership checks. Actor IDs come from the session; supplied IDs must match. The React page provides sign-in and MFA setup while role dashboards remain phase 6. Shared integration contracts, agent security, business security and live integrations remain later work.

## Sign in and test human roles

Startup provisions credentials for the existing synthetic users without changing their IDs or business data. Generated demo passwords are stored only in ignored `.local/demo-accounts.json`; the database stores Argon2id hashes. To view your local demo passwords in PowerShell:

```powershell
Get-Content .local/demo-accounts.json
```

Accounts: `buyer` (ID 1), `seller` (2), `admin` (3), `finance` (4), and `buyer2` (5). There is no public registration or role-selection endpoint. Open http://127.0.0.1:5173, expand **Sign in to your account**, enter one account's credentials, choose **Set up authenticator**, add the setup key to a TOTP authenticator app, and enter its six-digit code. Enrollment is per account and only required once. Later sign-ins use the saved authenticator. Sign out before switching roles.

Password login creates a restricted five-minute session; all protected business actions require MFA. Successful verification rotates the session cookie and CSRF token and grants an eight-hour absolute session. MFA secrets are encrypted in the database; the encryption key is in ignored `.local/mfa.key`. Keep that key when backing up the database. Automated MFA recovery and public account provisioning are not implemented. Passwords and MFA secrets are not returned by user-list or account-session APIs.

For Swagger, POST `/api/v1/auth/login`, copy its `csrf_token` into **Authorize: X-CSRF-Token**, POST `/auth/mfa/enroll` if needed, then POST `/auth/mfa/verify` with the authenticator code. These shorter paths also have prefix `/api/v1`. Copy the new CSRF token into Authorize after verification. Cookie handling is automatic in the browser. GET `/auth/me` recovers the current CSRF token after a page refresh. POST `/auth/logout` revokes that session. POST `/auth/password` accepts `current_password` and `new_password` (minimum 12 characters) and revokes every session for that account.

| Account | Allowed business actions |
| --- | --- |
| Public | Health and listing browsing |
| Buyer | Own negotiations, messages, offers, confirmation, cancellation and simulated payment |
| Seller | Own listings/private rules and own negotiations, messages, offers and deals for viewing |
| Finance | Deal records, pending approvals and finance decisions |
| Admin | Redacted development events, user directory, pause flag and local internal-tool simulation |

All writes with a session require `X-CSRF-Token`. Unknown/expired sessions return 401; pending MFA, wrong roles, forged actor IDs or bad CSRF return 403; other users' owned resources return 404. Five failed password attempts lock that username for 15 minutes. Five failed MFA attempts revoke the pending session and lock MFA for that user for 15 minutes, including new login sessions. Used OTP counters cannot be replayed; wait for a new authenticator code if signing in again during the same 30-second window. Only a narrow adjacent time window is accepted.

Internal tools are temporarily restricted to MFA-verified admins for local simulation. Human sessions are not agent service credentials; real agent/MCP access remains disabled until phase 4 credentials are added. Finance decisions require the finance role, but signed confirmation tokens, cumulative finance rules, transaction locking and secure audit are still phase 5.

`COOKIE_SECURE=false` is the loopback HTTP default; HTTPS deployments must set it to true. `ALLOWED_ORIGINS` accepts comma-separated exact origins (default 127.0.0.1/localhost on 5173 and 8002). Extend it explicitly if changing local ports. Production deployment is not configured.

## Database migrations

Startup runs `upgrade head`; it no longer uses application models to create tables directly. You can also run migrations explicitly:

```powershell
.\scripts\postgres.ps1 migrate
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
```

`0001` defines the historical Phase 1 schema. On an existing unversioned database it verifies the schema before adopting it, preserving all rows. Partial or unexpected schemas fail with a diagnostic rather than being silently stamped. Unrelated teammate tables are excluded from backend autogeneration. `0002` adds UTC `created_at` fields to listings, negotiations, messages, offers and deals; pre-existing rows receive the migration time because their original creation time was not recorded. IDs, listing versions, stock, prices and history are preserved. `0003` adds nullable credential fields to users, authentication session storage and attempt throttles; credentials for the synthetic accounts are provisioned on startup.

For future model changes, generate a revision with `.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "Describe the change"`, inspect the generated migration, then apply it. Keep migration files in Git. Back up data before migration; downgrade operations may remove columns or tables and should not be used to reset a demo. Offline SQL generation is not supported because adoption requires inspecting the existing schema. Automatic startup migration is a local-development convenience; multi-instance deployment orchestration is deferred.

## API behavior and new endpoints

Every path below has prefix `/api/v1`. Buyer/seller collections are scoped to the signed-in user. Filters cannot expand ownership; another actor ID is rejected.

| Endpoint | Purpose |
| --- | --- |
| `GET /listings` | Filter with `q`, `seller_id`, `status`, `limit`, `offset` |
| `GET /seller/listings?seller_id=2` | Seller's listing collection |
| `PATCH /seller/listings/{listing_id}` | Edit fields, stock, or `status: archived/active` |
| `GET /negotiations` | Filter by buyer, seller, listing or state |
| `GET /seller/negotiations?seller_id=2` | Seller's inbox, including escalations |
| `POST /negotiations/{nid}/cancel` | Cancel an unconfirmed negotiation |
| `GET /offers/{oid}` | Retrieve stored offer terms |
| `POST /offers/{oid}/reject` | Reject an open offer and return to negotiating |
| `GET /offers/{oid}/holds` | Inspect holds and their computed `expired` flag |
| `GET /deals` | Filter by buyer, seller or status |
| `GET /deals/{did}` | Inspect payment/finance progress |
| `GET /admin/events?kind=offer_created` | Filter development events |

New offers supersede earlier open offers in the same negotiation. Superseded, rejected and cancelled offers cannot be confirmed. Cancellation and escalation close open offers and expire their holds. Confirmed negotiations proceed to a deal; deals above 50000 cents require the simulated finance decision. Exactly 50000 cents does not require that decision. Finance rejection marks the offer rejected and allows a fresh negotiation offer. A failed mock payment leaves stock and deal status unchanged so it can be retried. Completed payments cannot be run again in sequence. These are application consistency checks; concurrency locking, replay resistance and authenticated approvals remain deferred.

Listing stock zero means `sold`; archived listings stay archived when stock changes until explicitly reactivated. Input errors return 422, missing records 404, and conflicting workflow actions 409. Unavailable mock agent/payment/notification integrations return 502. Listing ingestion notification occurs after the listing commit; if that integration fails, the committed listing remains and the API reports 502. Reliable outbox/retry semantics for real integrations are deferred. Holds currently record expiry only; they do not reserve inventory or enforce prices.

## Try it in Swagger

Every path below has prefix `/api/v1`. Amounts are integer cents. Synthetic IDs: buyer 1, seller 2, admin 3, finance 4, second buyer 5; camera listing 1 ($300), lens listing 2 ($350).

1. GET `/listings`. Sign in as **seller**. For a repeatable demo, POST `/seller/listings` with `{"seller_id":2,"title":"Demo Camera","description":"Synthetic workflow item","price_cents":30000,"stock":2}`. Copy its `id` as `listing_id`.
   Set its seller rules with PUT `/seller/listings/{listing_id}/rules` and `{"reserve_cents":24000,"max_discount_percent":15,"free_shipping":true}`. GET the same URL to inspect the saved rules; pricing enforcement remains deferred.
2. Sign out and sign in as **buyer**. POST `/negotiations` with `{"buyer_id":1,"listing_id":<listing_id>}`. Replace the placeholder with that number; copy the returned `id` as `nid`.
3. POST `/negotiations/{nid}/messages` with `{"content":"Would you accept $270?"}`. This stores the message and a mock reply; it does NOT call an LLM.
4. Sign in as **admin** for local tool simulation. POST `/internal/negotiations/{nid}/tools/make_offer` with `{"price_cents":27000}`. Copy returned `id` as `oid`. This simulates a future MCP request.
5. As **admin**, optionally set shipping (`POST /internal/offers/{oid}/tools/set_shipping_terms`, `{"shipping":"free"}`) and create a hold (`POST /internal/offers/{oid}/tools/create_price_hold`, no body). Trying `accept_deal` before confirmation as admin should return 409. Then sign in as **buyer**, inspect GET `/offers/{oid}` and GET `/offers/{oid}/holds`, and POST `/offers/{oid}/confirm` (no body).
6. Sign in as **admin**. POST `/internal/offers/{oid}/tools/accept_deal` (no body). Copy returned `id` as `did`.
7. Sign in as **buyer**. POST `/dev/deals/{did}/pay` (no body). Mock escrow succeeds and stock is decremented.
8. GET `/deals/{did}` and GET `/listings/{listing_id}`: the deal is `completed` and stock fell from 2 to 1. As **admin**, GET `/admin/events` to inspect basic development events (NOT a secure audit trail).

For finance, create two fresh same-seller listings and start a separate negotiation on one of them. Use `create_bundle` instead of `make_offer` with `{"price_cents":60000,"listing_ids":[<first_id>,<second_id>]}`. Replace the placeholders with actual IDs. After confirming and accepting, payment should return 409 until GET `/finance/approvals` and as **finance**, POST `/finance/approvals/{did}` with `{"approved":true}`. Finally use mock pay. To test rejection instead, send `{"approved":false}` and create a new offer. No database reset is needed. The threshold is per deal only, not the cumulative daily rule in M1.

## Architecture and integration boundaries

- `app/models.py`: business data tables, including private seller rules separate from public listings.
- `app/schemas.py`: typed HTTP input and response models for Swagger and future clients.
- `app/seed.py`: synthetic demo records, preserved across restarts.
- `frontend/`: React/Vite/TypeScript product collection, typed API client, development proxy and npm lockfile.
- `scripts/postgres.ps1`: setup, start, stop, status and migrations for the project database.
- `app/api/routes.py`: API assembly plus public/seller listing routes.
- `app/api/negotiations.py`: negotiation discovery, messages, cancellation and escalation.
- `app/api/offers.py`: offers, holds, confirmation and deal lookup.
- `app/api/operations.py`: finance, administration and synthetic development endpoints.
- `app/services/marketplace.py`: listing and private-rule business operations.
- `app/services/workflow.py`: negotiation, offer, finance and payment operations, persistence helpers and development events.
- `migrations/`: frozen Phase 1 baseline and additive schema upgrades.
- `app/api/auth.py`: password, MFA, session and password-change endpoints.
- `app/security/authentication.py`: password hashing, session/CSRF checks, encrypted TOTP and attempt limits.
- `app/security/authorization.py`: role and ownership dependencies shared by routes.
- `app/services/policy_engine.py`: future policy boundary; effective minimum helper is NOT called on writes.
- `app/security/`: documented future authentication, authorization, credential and tool permission modules.
- `app/integrations/ports.py`: replaceable agent, ingestion, payment and notification protocols and local mocks. No network calls.
- `tests/`: basic business flow tests, not security verification evidence.

MCP teammate should call internal REST routes, not PostgreSQL. Agent teammate replaces MockAgent through AgentPort. RAG teammate replaces MockIngestion and agrees on listing/version and retrieval contracts; no image upload or retrieval yet. Output sinks teammate replaces payment and notification mocks and defines shipping sandbox interface. Exact contracts are provisional. The submitted M1 says no agent read tools; this scaffold follows that design, with six action routes and no `update_listing` tool pending team agreement. Seller listing editing is separate. No agent-generated changes to seller rules are implemented.

## Deferred work (not implemented security controls)

Agent/MCP credentials; capability/workflow permissions; effective minimum and reserve secrecy, counter ladder, quotas; bundle seller scoping; shipping policy; hold blocking/expiry enforcement; cumulative daily finance rules; confirmation tokens; stock locking/idempotency and stale rule checks; append-only hash-chained audit of all calls; kill-switch enforcement; DB grants and public view; sanitized agent outputs; photo uploads/ingestion; real service integration; seller takeover and messaging; refunds, disputes and delivery/release; Docker and CI. Do not claim these as completed controls.

## Tests

Run `.\scripts\test.ps1` for isolated in-memory SQLite tests. Run `.\scripts\test.ps1 -Postgres` for the same suite against the configured PostgreSQL database: each test creates and drops its own randomly named schema, leaving application tables untouched. Tests cover browsing/editing, filters/pagination, invalid inputs, message history and mock-agent failure, offer replacement/rejection, shipping/holds, cancellation, escalation, finance approval/rejection and threshold boundaries, payment failure/retry, sequential duplicate payment, and migration preservation/round trips. Phase 2 workflow tests use explicit role-specific test sessions. Separate security tests use real password/MFA endpoints and verify role denial, ownership isolation, actor spoofing, session rotation/expiry/revocation, CSRF/origin rejection, attempt limits, OTP replay and password changes. These are backend control tests; they do not establish end-to-end agent or deployment security. A third-party Starlette/AnyIO deprecation warning is currently emitted.

For the frontend, run `npm.cmd run build` inside `frontend` for TypeScript checks and a production build. Use `npm.cmd ci` to restore the exact dependency versions in `package-lock.json`. Vite's proxy is for local development; production frontend hosting and API routing are not configured.
