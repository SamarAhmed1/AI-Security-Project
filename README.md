# Digital Bazaar

Digital Bazaar is a synthetic marketplace with a GPT negotiation agent. Buyers bargain over prices, bundles and permitted free shipping; sellers set private price floors and permissions. The backend authorizes every action. Payments, shipments and notifications are simulated; no real money, parcels or emails are sent.

## Prerequisites

- Docker Desktop (running, with Docker Compose).
- Python 3.13 for the setup script (`python3` if your system has no `python` command).
- An OpenAI project API key with credits. Set a small project budget and billing alerts.

## Run from the repository root

```sh
python scripts/openai_setup.py configure
# Enter your API key at the hidden prompt. Existing secrets and data are preserved.
docker compose up --build -d --wait
docker compose exec backend python -m app.rag.demo_seed
docker compose exec ingestion python -m app.rag.reindex
```

On **Linux Docker Engine**, before the first `up`, grant the backend's container user access to its private runtime directory:

```sh
sudo chown -R 10001:10001 .local/compose
```

Windows alternative for configuration: `.\scripts\openai.ps1 configure`.
Open **http://127.0.0.1:8080/**. Seeding makes paid extraction calls; it uses synthetic listings only. If extraction fails, check `docker compose logs backend harness` and rerun `docker compose exec ingestion python -m app.rag.reindex` after fixing API access.

Sign in as `buyer`, choose an available product and send **"Would you take $260?"**. Pricing starts negotiation automatically. Click **Confirm this offer** to approve the stored terms; check **Orders & refunds** for the simulated receipt. The five-offer-attempt budget is shared across conversations for the same buyer/product; use `buyer2` or another synthetic listing for a fresh scenario.

## Demo accounts

Docker generates passwords in **`.local/compose/demo-accounts.json`** (native development uses `.local/demo-accounts.json`). Keep these ignored files private. Seller, finance and admin enroll an authenticator at first login; buyers do not need MFA. Use separate browser sessions to compare roles.

| Login | Try |
|---|---|
| `buyer`, `buyer2` | Negotiate, confirm offers, inspect receipts, request refunds |
| `seller` | Listings & rules > Add product; upload a photo, set starting/floor prices, opt into bundles or free shipping |
| `finance` | Approve deals when the buyer's daily total with one seller exceeds $500; review refunds |
| `admin` | Verify audit integrity, inspect redacted events, pause a test negotiation, revoke holds |

## Tests

Optional local test prerequisites: Python 3.13 virtual environment, Node.js 22, then `python -m pip install -r requirements.txt -r mcp_server/requirements.txt -r digital_bazaar_harness/requirements.in` and `npm ci --prefix frontend`. Activate the virtual environment as described in [RUNNING.md](RUNNING.md).

```sh
python -m pytest tests mcp_server/tests -q
(cd digital_bazaar_harness && python -m unittest discover -s tests)
npm test --prefix frontend
npm run build --prefix frontend
```

Tests use fakes and need no API key. PostgreSQL and deployment checks: [RUNNING.md](RUNNING.md).

## Security and limits

Backend price limits, scoped expiring capabilities, buyer confirmation, finance approval, MFA, CSRF, idempotency, append-only audit and network isolation bound the agent. Seller text/photos pass separate tool-less extraction and screening; the agent sees screened facts, not images. Dependencies use hashed lockfiles, images use digests and CI includes frontend tests and security gates. See [validation and remaining release checks](docs/release-readiness.md), [vision/network evidence](docs/gpt-vision-network-validation.md) and [dependency policy](docs/dependencies.md).

Buyer messages, relevant conversation history, seller text and seller photos are sent to OpenAI with `store: false`; this is not a promise of zero provider retention. Private price floors and service/confirmation secrets stay in the backend. The harness is unreachable from the frontend, but outbound traffic is not restricted to OpenAI's hostname. The low-cost `gpt-6-luna` has no published dated snapshot; the owner-approved, expiring `HOSTED-001` exception records that residual reproducibility risk. GPT is the Docker default; native Ollama remains an explicit optional mode.
