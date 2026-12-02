# Digital Bazaar — phases 1–6

FastAPI/PostgreSQL backend, React/TypeScript role workspaces, versioned migrations and simulated integrations. API version: **0.6.0**. Phases 1–6 cover local setup, backend workflows, human authentication, scoped agent access, business transaction controls and the human frontend. Teammates' live integrations are phase 7, followed by deployment and final security evidence in phase 8.

**Local development with synthetic data only.** Agent replies, escrow, refunds, ingestion and outbound notifications are simulated. Backend tests do not establish security of a future model, MCP host or deployed environment.

## Run on Windows

Prerequisites: Python 3.11+ (verified with 3.13.2), Node.js 22.12+ (verified with 22.14.0), PostgreSQL (verified with 18.4). Run from the repository root:

```powershell
.\scripts\setup.ps1
.\scripts\postgres.ps1 setup
.\scripts\start.ps1 -Port 8002 -Reload
```

In a second terminal at the same root:

```powershell
.\scripts\frontend.ps1
```

Open http://127.0.0.1:5173 for the collection, account settings and role workspaces, or http://127.0.0.1:8002/docs for API testing. Stop servers with Ctrl+C in their terminals. The scripts detect existing Digital Bazaar instances. Restart an existing API launched without `-Reload` after code updates so the new routes become available.

On later starts, run `.\scripts\postgres.ps1 start` before starting the API. The database helper also accepts `status` and `stop`. It creates an isolated cluster in ignored `.local/postgres/`, listening on `127.0.0.1:55432`, with generated credentials and a separate non-superuser database owner (`bazaar_app`); it preserves existing `.env` and does not modify the Windows PostgreSQL service.

The API loads root `.env`; shell variables take precedence. Without `DATABASE_URL`, it falls back to root SQLite `bazaar.db`. SQLite records are not automatically copied to PostgreSQL. Startup applies Alembic migrations and seeds missing synthetic data. Migration 0005 preserves existing accounts, password hashes, MFA enrollment and business records. Historical events receive chain hashes; this cannot retroactively prove their authenticity. Old offers lack rule snapshots and require a fresh quote before execution. Legacy unsecured unpaid deals cannot enter the new closing flow.

Vite forwards `/api` and `/health` to port 8002. For another API port, copy `frontend/.env.example` to `frontend/.env.local`, set `BACKEND_URL`, then restart Vite. Database credentials never belong in frontend configuration. On macOS/Linux, create a venv, install `requirements.txt`, configure `.env`, and run `python -m uvicorn app.main:app --host 127.0.0.1 --port 8002 --no-proxy-headers`; run `npm ci` and `npm run dev` inside `frontend`.

## Human accounts and security

Generated passwords are stored in ignored `.local/demo-accounts.json`:

```powershell
Get-Content .local/demo-accounts.json
```

| Account | ID | Authentication and permissions |
| --- | --- | --- |
| buyer / buyer2 | 1 / 5 | Password; own conversations, confirmation, cancellation and refund requests |
| seller | 2 | Password + TOTP; own listings/rules, proposals and seller takeover |
| admin | 3 | Password + TOTP; redacted audit, pauses, hold revocation and directory |
| finance | 4 | Password + TOTP; stored deal approvals and refund decisions |

Privileged roles enroll an authenticator on first login and enter its six-digit code; buyers do not require MFA. Seller listing/rule writes, proposal approval and manual offers require verification within five minutes. Renew it with **Verify sensitive changes** in React or POST `/api/v1/auth/mfa/step-up`. Consumed codes cannot be reused. Sign out before changing roles.

For Swagger: POST `/api/v1/auth/login`, then set **Authorize → X-CSRF-Token** to the returned token. Complete privileged enrollment/verification when required, then replace that CSRF token. Cookies are automatic. GET `/auth/me` reports the session and verification expiry.

Sessions use revocable HttpOnly/SameSite cookies, expire after 30 minutes idle or 12 hours absolute, and rotate every 15 minutes of activity. Completing MFA rotates both cookie and CSRF token. Password changes revoke all sessions. Five password/MFA failures lock that account/factor for 15 minutes; twenty failures lock the connection IP for 15 minutes. Caller forwarding headers are not trusted. Vite shares one loopback IP locally.

Session writes require `X-CSRF-Token`. **Marketplace mutations additionally require `Idempotency-Key` (8–128 characters)**: a fresh UUID for a new action, the same key and input for retries. Reusing a key with changed input returns 409. Authentication endpoints do not require idempotency keys. Swagger exposes the header on each marketplace command.

MFA factors are encrypted with ignored `.local/mfa.key`; preserve that key with backups. Private change notices appear in the account panel or GET `/auth/notices`. The offline breached-password starter corpus contains only ten common examples; configure `BREACHED_PASSWORDS_FILE` for broader coverage. Missing/invalid corpora fail closed. Passwords use Argon2id, and the breach lookup makes no runtime network calls. MFA recovery and production HTTPS remain pending.

## Scoped agent access (phase 4)

Human sessions, including admins, cannot invoke agent tools. Startup generates ignored `.local/agent-secrets.json`, containing separate harness/MCP keys and backend-only signing/confirmation keys. **Keep this bundle on the backend. Give the harness only `harness_key`, MCP only `mcp_key`, and neither service signing keys, browser sessions or database credentials.** Keys require rotation after 30 days:

```powershell
.\.venv\Scripts\python.exe -m app.security.agent_identity initialize
# Coordinate rotation with both services; old credentials stop working.
.\.venv\Scripts\python.exe -m app.security.agent_identity rotate
```

All following paths share `/api/v1`:

1. Buyer POST `/negotiations` with `{"listing_id":1}` starts Q&A. Messages stay in Q&A until buyer POST `/negotiations/{nid}/begin` explicitly starts price negotiation.
2. Buyer messages, that transition and backend approval events queue jobs. One current run is permitted per buyer/listing. Buyer-triggered runs/messages are limited to ten per minute by account and connection IP; live queue capacity is 100. Replies remain marked placeholders until phase 7.
3. Harness polls POST `/internal/agent-runs/claim` with `X-Harness-Key` and no human cookies. A 204 means no work; 200 returns `run_id`, `credential`, `expires_at` and `context`.
4. Only `context` goes to the model: scoped message history, public listing fields (description/FAQ capped at 200 characters), allowed tools, retrieval flag and a backend-computed counter. Treat all messages/public text as untrusted. Credentials stay in transport metadata.
5. MCP sends `X-MCP-Key`, `Authorization: Bearer <credential>` and `Idempotency-Key` on tools. Signed credentials expire in 15 minutes and bind buyer, seller, listing, negotiation, run and tools. Out-of-scope IDs are rejected.
6. Harness POSTs `/internal/agent-runs/{run_id}/complete` with its key. Claiming is not a retry lease: crashed jobs expire, and a later buyer action/confirmation creates a fresh run. Completion publishes no model text; real reply publishing needs phase 7 output validation.

| Step | Enabled tools |
| --- | --- |
| qa | escalate_to_seller, update_listing |
| negotiating | make_offer, create_bundle, escalate_to_seller, update_listing |
| offer_open | make_offer, create_bundle, set_shipping_terms, create_price_hold, escalate_to_seller |
| closing | accept_deal, escalate_to_seller |
| escalated | escalate_to_seller |
| finance_pending / completed / cancelled | none |

These seven tools are the full manifest; there are no reserve/rule/identity/read tools or arbitrary notification recipients. Negotiation tools use `/internal/negotiations/{nid}/tools/{name}`. Shipping, hold and acceptance use `/internal/offers/{oid}/tools/{name}`. Unknown fields are rejected. Offers take integer `price_cents` and optional `listing_ids` (maximum ten); shipping takes `standard` or `free`; hold/acceptance take no fields; escalation takes an enum `issue`. `update_listing` creates only a description/FAQ proposal, requiring owner approval with fresh MFA through `/seller/listing-proposals/{pid}`.

Runs allow eight calls and two side-effect attempts. Identical repeated calls with new keys stop the run; same-key retries replay the original response. Three rejected calls escalate and revoke the run. Authenticated schema/scope failures count toward rejection budgets. Signature/service failures are audited as unverified callers.

## Transaction rules (phase 5)

Marketplace writes acquire the settings-row lock before validation and changes (SQLite uses `BEGIN IMMEDIATE`); PostgreSQL has a two-second lock timeout. This intentionally serializes local writes for correctness over throughput.

- Per-item floor: `max(reserve, ceil(list_price * (100 - max_discount_percent) / 100))`. Bundles contain the credential's base listing and only the same seller's items. Agent offers use the fixed 100/95/90/85/80-percent ladder, five-second cooldown, five-percent minimum price change and five verdicts per buyer/listing across runs. Floor/ladder failures use identical minimal rejection. Seller offers also obey the floor.
- Shipping must match seller rules. Holds last 15 minutes: one per listing, two per buyer (one for accounts under 24 hours old), with a one-hour buyer/listing cooldown. Holds reserve without decrementing stock. Three expired unpaid holds suspend hold privileges. Replacement, cancellation, successful escrow and admin revocation release reservations.
- Policy checks clean expired reservations. For idle periods, run `.\.venv\Scripts\python.exe -m app.services.policy_engine expire-holds` periodically; no OS scheduler is installed.
- Quotes snapshot listing and rule versions; changed content, price, rules or stock require a fresh quote. A database constraint also prevents negative stock.
- Buyer POST `/offers/{oid}/confirm` creates a deal with stored terms. Gross committed/pending purchases **over 50000 cents per buyer/seller/UTC day** require finance approval. Splitting purchases cannot bypass the gate. Rejected deals are excluded; refunds do not erase gross daily spending.
- Finance GET `/finance/approvals`, then POST `/finance/approvals/{did}` with `{"approved":true}` or `false`. Approval binds stored terms, versions and UTC day. Admins cannot approve or accept.
- After buyer and required finance approval, the backend stores a signed, single-use confirmation valid for at most five minutes, capped at UTC midnight. It is never returned to buyers, the model, harness or MCP. Expiry requires buyer reconfirmation. Acceptance rechecks terms, versions, reservations and cumulative finance requirements inside the transaction.
- Closing `accept_deal` executes simulated escrow and stock decrement together. Same-key retries return the original result. `/dev/deals/{did}/pay` is not a second payment step; completed or legacy unsecured deals cannot use it.

Seller takeover: POST `/seller/negotiations/{nid}/takeover`, then `/messages` or `/offers` beneath that path. Agent credentials are revoked. The buyer still confirms the seller offer; finance still approves when required. The backend then executes the simulated deal without granting humans agent credentials.

Buyer full-refund requests use POST `/deals/{did}/refunds`, with reason `cancelled_order`, `item_not_received` or `item_not_as_described`. Finance GET `/finance/refunds`, then POST `/finance/refunds/{rid}`. Successful finance-approved simulated refunds restore stock once. Partial refunds, delivery, escrow release, payouts and dispute adjudication remain future workflows.

## Pause and audit

Admin PUT `/admin/kill-switch` accepts `paused` and `scope`: `global`, `seller`, `negotiation` or `retrieval`. Seller/negotiation scopes also require `target_id`. Matching run credentials are permanently revoked by global/seller/negotiation pauses; unpausing does not revive them. Retrieval-only pause is passed to harness context; the future retrieval adapter must honor it. Admin POST `/admin/holds/{hid}/revoke` releases a reservation.

Tool outcomes, denied requests and idempotent retries are audited with argument/result/context hashes, run identity, source message, policy version and credential fingerprint. Bearer tokens are never logged. Database triggers append every listing/rule insert, update and delete, including trusted actor context and keyed before/after hashes; HMAC prevents easy guessing of reserves from plain hashes. Unexpected writers and changes during open negotiations create private seller alerts. Ordinary listing/rule writes also create private notices.

The SHA-256 chain has a stored head, and SQL update/delete of entries is blocked by triggers. Admin GET `/admin/events` returns redacted entries/hashes; `/admin/audit/verify` verifies the stored chain. A database owner who disables guards or rewrites the whole chain remains outside this guarantee. External immutable storage/anchoring is not configured.

Agent listing context queries the explicit `listing_public` view. Rules live in a separate backend table; external agent services receive no DB credentials. The local API login owns its schema for migrations: production per-service grants, a restricted deal-write function and grants regression checks remain deployment work. Tests check the view's exact columns and seven-tool manifest; CI enforcement and a pinned real MCP manifest remain later work.

## Tests and remaining work

### Human frontend (phase 6)

Sign-in and MFA select the workspace for the authenticated role; there is no client-side role selector. **Collection** and **My workspace** switch views. Account settings retain enrollment, seller step-up, private notices, password changes and sign-out. Protected 401 responses return to sign-in. Private data is fetched without caching and discarded on account changes. Reads refresh explicitly; no background polling keeps an idle session alive.

| Workspace | Available screens |
| --- | --- |
| Buyer | Search/filter/paginate listings; conversations/chat; begin negotiation; stored offers/holds; confirm/renew/reject; cancel; orders; full-refund requests/history |
| Seller | Own listings, create/edit/archive, private reserve/rules, inbox, takeover, replies/manual offers, description/FAQ proposal approval, deals/refund status |
| Finance | Stored terms/versions, deal approval/rejection, full-refund review with original terms, all deals |
| Admin | Scoped pauses, hold revocation, paginated/filtered redacted audit, chain verification, read-only directory |

Sensitive seller saves are disabled until fresh MFA is available; backend authorization remains authoritative. Financial cards use stored terms. Messages/proposals/audit values render as plain React text. The browser receives no service/signing keys and cannot call internal tools. Uncertain writes retain their command key for a same-input retry during the workspace session, including after other actions. Reload/sign-out clears this retry state: inspect the stored result before repeating an uncertain action after a reload.

Additive API support: negotiations expose `seller_taken_over`; owned refund history is GET `/deals/{did}/refunds`; seller proposals accept `limit`/`offset`; messages optionally accept `order=desc` for their latest page (default remains ascending). Phase 6 needs no schema migration.

### Automated checks

```powershell
.\scripts\test.ps1
.\scripts\test.ps1 -Postgres
```

Tests use isolated SQLite memory databases or randomly named PostgreSQL schemas. They cover human authentication/ownership/CSRF, signed service scope, stage restrictions, pricing/holds, cumulative finance, stale/expired confirmation, idempotency, takeover/refunds, pause enforcement, audit guards and migration preservation. PostgreSQL also tests two concurrent buyers competing for one item and requires exactly one simulated charge. Fixtures use real signed test service identities; no admin testing bypass is shipped. Current third-party warnings are deprecations.

Inside `frontend`, run `npm.cmd test` for request/retry/security client tests and `npm.cmd run build` for TypeScript checks and the production build. Tests use Node's built-in runner and the existing TypeScript compiler; no new test dependency is installed. Restore packages with `npm.cmd ci`.

### Final manual regression

Use synthetic listings and sign out between roles. Passwords remain in ignored `.local/demo-accounts.json`; use existing authenticator enrollment. Track the listing/conversation/offer/deal IDs shown on screen. Refresh after another account acts.

1. **Public/account:** search/filter the collection; test pagination/empty results. Buyer login requires no MFA; privileged accounts require MFA. Test wrong credentials, sign-out, notices, expired seller step-up and renewal. Password changes revoke sessions: keep your chosen local password; the generated demo password file is not rewritten.
2. **Seller listing:** create a synthetic $600.00 item, stock 1. Edit it to set reserve $500.00, discount 10% and shipping choices. Check description/FAQ, archive/unarchive and leave it available.
3. **Buyer conversation:** choose that item, start a conversation, send a message and choose **Begin negotiating**. The reply is a marked demo placeholder. Test newer/older message pages when enough messages exist. Other buyers must not see the conversation.
4. **Seller takeover:** open the conversation in Negotiation inbox, take over, reply and make a $550.00 offer with its listing ID. This exercises the human path while the live agent is absent; admin credentials cannot invoke agent tools.
5. **Buyer confirmation:** refresh, review the exact stored offer/shipping and confirm. Orders & refunds should show Finance review; stock stays 1. Run separate rejection/cancellation cases before execution.
6. **Finance:** review stored items, amount, buyer/seller and versions, then approve. Seller takeover lets the backend complete simulated execution. Check Completed and stock 0. Separately test finance rejection; admins/sellers must not gain approval access. Re-quote changed/expired terms when necessary.
7. **Refund:** buyer requests a full refund with a reason. Finance reviews the original terms and approves. Buyer/seller see Refunded and inventory returns to 1 once. Test refund rejection on another completed synthetic deal.
8. **Proposals:** after the real harness creates a description/FAQ proposal, review and approve/reject with fresh MFA. Until integration, the screen is empty and backend tests cover permissions/version checks.
9. **Admin:** pause/resume scopes, inspect/filter/paginate audit, verify the chain and revoke a test hold when a harness has created one. Resuming must not revive revoked runs. Directory stays read-only. Automated tests cover holds/tools until real MCP integration.
10. **Layout/failures:** test phone width, keyboard navigation, long messages and HTML-looking text (must remain text). Stop the API to check errors/retry, restart and refresh. Full model/RAG/email/provider regression follows phase 7.

### Remaining phases and teammate dependencies

- **Phase 7 — live integration:** connect teammate-owned agent/Ollama harness, MCP and pinned tool manifest, RAG/retrieval, vision/ingestion and notifications. Add validated replies, safe output sinks, live retrieval pause enforcement and inference budgets. This is the main dependency on the other members' services and agreed contracts.
- **Phase 8 — deployment and evidence:** assemble everyone's services, containers/network/DB grants, TLS/secrets, CI scans/locks/SBOM, adversarial end-to-end regression and capstone evidence. It requires the team's final configurations and tests. External payment providers, payouts, delivery and disputes remain beyond the current mock workflow.

Live agent/MCP/RAG/vision, reply validation, prompt-injection defenses, safe rendering/email sinks, photos, fair inference scheduling and token budgets require teammate integration. Real payment adapters need stable deal/refund IDs for provider idempotency and reconciliation of uncertain remote outcomes: database rollback cannot undo an external payment. Current mocks move no money. Docker, TLS/trusted proxy configuration, CI security scans/locks, restricted DB grants, production secrets management, broader breach-corpus maintenance and MFA recovery remain outstanding.

## Repository contents

Track `app/`, `frontend/`, `scripts/`, `tests/`, `migrations/`, root configuration/docs, sanitized `.env.example` files and `frontend/package-lock.json`. Generated dependencies/builds, `.local/` (service keys, MFA keys, DB state/backups), real `.env` files and caches are ignored. Keep local credentials securely with backups. Setup performs no Git commit or push.
