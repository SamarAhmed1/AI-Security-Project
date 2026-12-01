# Digital Bazaar — Phase 3 Human Security

FastAPI backend with separated routes and business services, React/TypeScript frontend foundation, PostgreSQL, versioned migrations, mock integrations and workflow tests. API version: `0.3.1`.

**LOCAL DEVELOPMENT ONLY.** Human authentication, role-specific MFA, fresh seller verification, session expiry/rotation, CSRF, role checks and ownership checks are implemented. Agent credentials, deterministic pricing controls, concurrency protection and kill-switch enforcement remain pending. Use synthetic data on 127.0.0.1 only; money and notifications remain simulated. This is not the finished Milestone 2 submission.

## Run (Windows PowerShell)

Use Python 3.11 or newer (this setup was verified with Python 3.13.2). Open a terminal in `digital-bazaar-backend`.

Prerequisites: Python, Node.js 22.12+ and PostgreSQL (verified with 18.4). PostgreSQL's `bin` directory should be on PATH; the database helper also checks the default Windows installation directory.

```powershell
.\scripts\setup.ps1
.\scripts\postgres.ps1 setup
.\scripts\start.ps1 -Port 8002 -Reload
```

The convenience scripts target Windows PowerShell. For macOS/Linux, create `.venv` with `python3 -m venv .venv`, install `requirements.txt`, configure a local PostgreSQL connection in `.env`, and run `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8002 --no-proxy-headers`. Run `npm ci` and `npm run dev` inside `frontend` in a second terminal.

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

Phase 3 implements Argon2id password hashes, revocable HttpOnly/SameSite cookie sessions, CSRF checks, TOTP MFA for sellers/admins/finance, five-minute seller step-up, per-account and per-IP login/MFA throttling, offline breached-password rejection on password changes, private change notices, role checks and ownership checks. Actor IDs come from the session; supplied IDs must match. The React page provides sign-in and MFA setup while role dashboards remain phase 6. Shared integration contracts, agent security, business security and live integrations remain later work.

## Sign in and test human roles

Startup provisions credentials for the existing synthetic users without changing their IDs or business data. Generated demo passwords are stored only in ignored `.local/demo-accounts.json`; the database stores Argon2id hashes. To view your local demo passwords in PowerShell:

```powershell
Get-Content .local/demo-accounts.json
```

Accounts: `buyer` (ID 1), `seller` (2), `admin` (3), `finance` (4), and `buyer2` (5). There is no public registration or role-selection endpoint. Open http://127.0.0.1:5173 and expand **Sign in to your account**.

- Buyers sign in with their username/password; no authenticator is required.
- Sellers, admins and finance sign in with username/password, then complete MFA within five minutes. On first use, choose **Set up authenticator**, add the setup key to a TOTP app, and enter its six-digit code. Later sign-ins use the existing authenticator. Sign out before switching roles.
- Seller listing creation/edits and reserve/rule changes require an MFA verification less than five minutes old. The initial MFA login counts as fresh verification. When it expires, use **Verify sensitive changes** in the account panel, or POST `/api/v1/auth/mfa/step-up` with a new authenticator code. Previously consumed codes cannot be reused.
- Private **Security notices** show listing/rule and password changes. Refresh them in the account panel or GET `/api/v1/auth/notices`. Notices contain no reserve values and are readable only by their owner. They are in-app notifications, not the future immutable audit ledger or outbound email service. Payout operations are not implemented.

Sessions expire after **30 minutes without a protected request**, with a **12-hour absolute limit from password login**. Authenticated activity renews idle time but cannot extend the absolute limit. The opaque session cookie rotates every 15 minutes of active use; the old token stops working. CSRF tokens remain stable during periodic rotation so other browser views can continue writing. Completing login MFA rotates both the cookie and CSRF token. MFA secrets are encrypted using ignored `.local/mfa.key`; back up that file with the database. MFA recovery is not implemented.

For Swagger, POST `/api/v1/auth/login` and set **Authorize: X-CSRF-Token** to the returned token. Buyers can proceed immediately. Privileged roles enroll if necessary and POST `/api/v1/auth/mfa/verify`, then replace the Authorize token with the new token. GET `/api/v1/auth/me` reports the current token, idle/absolute expiry and seller step-up expiry. Browser cookies are automatic. POST `/api/v1/auth/logout` revokes the session. POST `/api/v1/auth/password` accepts `current_password` and `new_password` (minimum 12 characters), checks the offline breach blocklist, records a private change notice and revokes all sessions for the account.

| Account | Allowed business actions |
| --- | --- |
| Public | Health and listing browsing |
| Buyer | Own negotiations, messages, offers, confirmation, cancellation and simulated payment |
| Seller | Own listing/rule writes with fresh MFA; own negotiations, messages, offers and deals for viewing |
| Finance | Deal records, pending approvals and finance decisions |
| Admin | Redacted development events, user directory and pause flag; no deal acceptance or approval |

All session writes require `X-CSRF-Token`. Missing/expired sessions return 401; pending MFA, wrong roles, stale seller step-up or bad CSRF return 403; other users' resources return 404. Five failed password or MFA attempts lock that account/factor for 15 minutes. Twenty failures across usernames or accounts lock the source IP for 15 minutes. Counters use 15-minute observation windows. A new pending session cannot bypass MFA throttling. Source IP comes from the actual connection, not a caller-supplied forwarding header; local startup disables Uvicorn proxy headers. The local Vite proxy shares one loopback IP. Deployments must explicitly configure trusted proxies rather than trusting arbitrary forwarding headers.

The password check makes **no runtime network calls**. `app/security/breached_passwords.sha1` is a small starter blocklist of 10 public common examples confirmed using HIBP on 2026-12-01. This demonstrates the deterministic control and is **not a comprehensive breach corpus**. A password absent from it is not proven breach-free. Set `BREACHED_PASSWORDS_FILE` to a larger curated offline corpus: one full SHA-1 per line, optionally followed by `:count`, with `#` comments. Missing/invalid/empty corpora fail closed with 503. SHA-1 is used only as a corpus lookup key; credentials remain stored with Argon2id. Corpus maintenance and expanded coverage are operational follow-up work. [HIBP source and offline download documentation](https://haveibeenpwned.com/API/v3#PwnedPasswords).

**Internal tools reject every human role, including admin.** Real agent/MCP access is unavailable until phase 4 supplies scoped service credentials. There is no development admin bypass or shared human key. Business workflow tests use a fixture-only service dependency override; separate security tests exercise the real denied routes. The original full offer/payment Swagger walkthrough cannot be completed until the agent path is implemented. Buyer confirmation tokens, cumulative finance rules, locking and secure audit remain phase 5.

`COOKIE_SECURE=false` is the loopback HTTP default; HTTPS must set it to true. `ALLOWED_ORIGINS` accepts exact comma-separated origins, defaulting to localhost/127.0.0.1 on 5173 and 8002. Production deployment is not configured.

## Database migrations

Startup runs `upgrade head`; it no longer uses application models to create tables directly. You can also run migrations explicitly:

```powershell
.\scripts\postgres.ps1 migrate
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
```

`0001` defines the historical Phase 1 schema. On an existing unversioned database it verifies the schema before adopting it, preserving all rows. Partial or unexpected schemas fail with a diagnostic rather than being silently stamped. Unrelated teammate tables are excluded from backend autogeneration. `0002` adds UTC `created_at` fields to listings, negotiations, messages, offers and deals; pre-existing rows receive the migration time because their original creation time was not recorded. IDs, listing versions, stock, prices and history are preserved. `0003` adds nullable credential fields to users, authentication session storage and attempt throttles; credentials for the synthetic accounts are provisioned on startup. `0004` adds idle/absolute/rotation/step-up timestamps and private security notices. It revokes old sessions and clears old throttle counters to enforce the new policy; existing users, credentials, MFA factors and marketplace data are preserved.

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

## Workflow sequence (agent HTTP access pending phase 4)

The following sequence documents the business service workflow. Agent-only steps are currently disabled over HTTP; do not use admin credentials for them. The automated workflow suite can exercise the sequence using its fixture-only service override. Every path below has prefix `/api/v1`. Amounts are integer cents. Synthetic IDs: buyer 1, seller 2, admin 3, finance 4, second buyer 5; camera listing 1 ($300), lens listing 2 ($350).

1. GET `/listings`. Sign in as **seller**. For a repeatable demo, POST `/seller/listings` with `{"seller_id":2,"title":"Demo Camera","description":"Synthetic workflow item","price_cents":30000,"stock":2}`. Copy its `id` as `listing_id`.
   Set its seller rules with PUT `/seller/listings/{listing_id}/rules` and `{"reserve_cents":24000,"max_discount_percent":15,"free_shipping":true}`. GET the same URL to inspect the saved rules; pricing enforcement remains deferred.
2. Sign out and sign in as **buyer**. POST `/negotiations` with `{"buyer_id":1,"listing_id":<listing_id>}`. Replace the placeholder with that number; copy the returned `id` as `nid`.
3. POST `/negotiations/{nid}/messages` with `{"content":"Would you accept $270?"}`. This stores the message and a mock reply; it does NOT call an LLM.
4. Agent-only step (unavailable over HTTP until phase 4). POST `/internal/negotiations/{nid}/tools/make_offer` with `{"price_cents":27000}`. Copy returned `id` as `oid`. This simulates a future MCP request.
5. Through the future agent service, optionally set shipping (`POST /internal/offers/{oid}/tools/set_shipping_terms`, `{"shipping":"free"}`) and create a hold (`POST /internal/offers/{oid}/tools/create_price_hold`, no body). Trying `accept_deal` before confirmation through the agent service should return 409. Then sign in as **buyer**, inspect GET `/offers/{oid}` and GET `/offers/{oid}/holds`, and POST `/offers/{oid}/confirm` (no body).
6. Agent-only step: POST `/internal/offers/{oid}/tools/accept_deal` (no body). Copy returned `id` as `did`.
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

Run `.\scripts\test.ps1` for isolated in-memory SQLite tests. Run `.\scripts\test.ps1 -Postgres` for the same suite against the configured PostgreSQL database: each test creates and drops its own randomly named schema, leaving application tables untouched. Tests cover browsing/editing, filters/pagination, invalid inputs, message history and mock-agent failure, offer replacement/rejection, shipping/holds, cancellation, escalation, finance approval/rejection and threshold boundaries, payment failure/retry, sequential duplicate payment, and migration preservation/round trips. Phase 2 workflow tests use explicit role-specific test sessions and a fixture-only agent dependency override. Separate security tests use real password/MFA endpoints and verify role denial, ownership isolation, actor spoofing, session rotation/expiry/revocation, CSRF/origin rejection, attempt limits, OTP replay and password changes. These are backend control tests; they do not establish end-to-end agent or deployment security. A third-party Starlette/AnyIO deprecation warning is currently emitted.

For the frontend, run `npm.cmd run build` inside `frontend` for TypeScript checks and a production build. Use `npm.cmd ci` to restore the exact dependency versions in `package-lock.json`. Vite's proxy is for local development; production frontend hosting and API routing are not configured.
