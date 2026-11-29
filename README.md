# Dukaan AI

Voice-first bookkeeping for small shops. The React dashboard, FastAPI backend, and PostgreSQL database run together with Docker Compose. Groq powers natural-language entry when configured; it is optional for startup.

## Features

- One AI-routed command box for sales, stock receipts, Khata, supplier purchases/payments, expenses, inventory alert changes, and questions about saved shop data; extracted changes are reviewed before saving.
- Daily sales totals, transaction count, average sale, and recent sales dashboard.
- Natural-language sale entry in English, Telugu, or mixed Telugu-English.
- Inventory balances with single- or multi-product natural-language stock-receipt entry (for example, “Received 100 rice bags and 50 oil tins”); sales and confirmed Khata credits deduct stock automatically.
- New products are created when stock is first received. Sales use the tracked inventory catalog to match clear Telugu/English product-name variants to the stored name; untracked products or quantities above available stock are rejected.
- Customer Khata/credit conversations that ask for missing details and require confirmation before saving.
- Customer balances, credit and repayment history, and read-only questions about shop data.
- In-app Khata follow-up reminders for unpaid credit due within seven days; new credit defaults to a 30-day due date, and reminders never contact customers automatically.
- Optional single-owner API access token, with production startup requiring a configured token; no multi-user accounts or shop tenancy are implemented.
- In-process API rate limits, with stricter limits on AI-backed request routes.
- Persistent sales, credit, repayments, and in-progress Khata conversations in PostgreSQL.
- Optional Wispr Flow desktop dictation; the app receives typed text and does not connect to a Wispr API.
- OpenAPI documentation and health endpoint for operating the backend.

## Run the complete application

Requires Docker Desktop or another Docker Compose-compatible runtime.

```bash
cp .env.example .env
docker compose up --build
```

Open the app at http://localhost:3000. The backend API is at http://localhost:8000 and its interactive docs are at http://localhost:8000/docs.

The app and dashboard start without a Groq key. The unified command router, Khata conversation parsing, and natural-language shop-data questions need `GROQ_API_KEY`; without it, those actions return an explicit “GROQ_API_KEY is not set” message. Add a key to `.env` only if you want those AI features. The key is never required to build or open the main screen. `DATABASE_URL` is required; the backend fails with a configuration error rather than silently trying `localhost` if it is missing.

PostgreSQL data is kept in the `dukaan_pgdata` Docker volume. To stop the app while preserving data, run `docker compose down`. To start it again, run `docker compose up -d`. The database port and backend port are also published for local development.

## Local development

Start the database from the project root:

```bash
docker compose up -d postgres
```

Run the backend in another terminal:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
APP_ENVIRONMENT=development uvicorn app.main:app --reload --port 8000
```

Run the frontend in a third terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` requests to the local FastAPI server.
Local development uses `APP_ENVIRONMENT=development` and does not require the shop access token. In production, set `APP_ENVIRONMENT=production` and configure a unique `API_ACCESS_TOKEN` with at least 32 characters; the dashboard prompts the owner for this token and keeps it in session storage.

## API endpoints

- `GET /api/health`, `GET /api/summary`, `GET /api/daily-summary?period_days=7`, `GET /api/expenses`, `GET /api/sales`; daily summary accepts trailing `period_days` from 1 to 3650 and defaults to today
- `POST /api/assistant/command` — classify a shop command and extract a reviewable draft without saving it
- `GET /api/inventory` — current product quantities and per-product low-stock thresholds
- `PATCH /api/inventory/{item_id}/threshold` body: `{"low_stock_threshold":25}` — update a product's alert level
- `POST /api/inventory/receive` body: `{"text":"Received 100 rice bags and 50 oil tins"}` — parse a stock-receipt draft without changing inventory
- `POST /api/inventory/receive/reviewed` — save structured stock receipt items only after owner review and confirmation
- `GET /api/suppliers`, `GET /api/suppliers/{supplier_id}/ledger` — supplier balances and purchase/payment history
- `POST /api/suppliers/purchases` — record supplier, item quantities/unit costs, and amount paid; inventory updates in the same transaction
- `POST /api/suppliers/{supplier_id}/payments` — record a later payment against the supplier balance
- `POST /api/expenses` — record a dated shop expense by category
- `POST /api/sales/voice` body includes `text` and `payment_method` (`cash`, `upi`, `card`, or `other`) — parse a sale draft only; it does not change stock or save a sale
- `POST /api/sales/voice/confirm` — save the reviewed voice-sale details explicitly
- `POST /api/sales/manual` — record a manually reviewed sale with explicit fields
- `POST /api/khata/conversation` and `GET /api/khata/conversation/{conversation_id}`
- `GET /api/khata/customers` and `GET /api/khata/customers/{customer_id}`
- `GET /api/khata/due` — outstanding credit due within seven days, with repayments allocated oldest-credit-first
- `POST /api/khata/customers/{customer_id}/reminded` — record that the shop owner followed up
- `POST /api/khata/query` — answer read-only questions about inventory and low-stock alerts, sales and daily totals, expenses, supplier balances/history, and customer Khata. Sales/expense summaries support trailing weekly (7-day), monthly (30-day), yearly (365-day), and custom day windows, including today.
- `GET /api/khata/credits` and `GET /api/khata/repayments`

The daily summary uses the `Asia/Kolkata` business day. Historical sales without a recorded payment method remain unclassified; they are not assumed to be cash. Profit is estimated using weighted-average recorded supplier costs; it is withheld when a product sold that day has no recorded purchase cost.

When `API_ACCESS_TOKEN` is configured, API routes require `Authorization: Bearer <token>` except `/api/health` and `/api/auth/status`. Production startup refuses an absent or shorter-than-32-character token. The in-memory limiter allows up to 120 API requests per minute and 12 requests per minute on AI-backed routes, per server process and remote peer; it is not shared across replicas and resets on restart. This is a single-owner access gate, not user accounts or tenant isolation. Keep production behind HTTPS and do not expose or log the token.

AI guardrails include typed response schemas, domain validation, inventory checks, and explicit confirmation for Khata, voice sales, and voice stock receipts. Credit and stock-receipt prompts treat supplied text as untrusted data and serialize it separately from system instructions. An opt-in live-model evaluation checks benign credit/receipt extraction and prompt-injection attempts; it is not a complete prompt-injection defense, and live results depend on the configured model.

Khata due reminders are owner-facing dashboard prompts only. Marking a customer as followed up records the time in the ledger but does not send an SMS, email, or other message.

## Tests

```bash
cd backend && .venv/bin/python -m unittest discover -s tests -v
cd ../frontend && npm test
```

The default test suite uses mocked parser responses and makes no external model calls. To run the four live-model evaluations (requires `GROQ_API_KEY`; API usage may incur cost), run from the repository root:

```bash
cd backend && RUN_LLM_EVALS=1 .venv/bin/python -m unittest discover -s tests -p 'test_prompt_injection_eval.py' -v
```

## Deployment notes

The root `docker-compose.yml` builds and starts the web app, API, and database; publish port `3000` to expose the main screen. Copy `.env.example` to `.env` and set a strong, unique `POSTGRES_PASSWORD`, `APP_ENVIRONMENT=production`, and a random `API_ACCESS_TOKEN` of at least 32 characters before deploying (for example, generate one with `openssl rand -hex 32`). Set `GROQ_API_KEY` for voice sale, stock-receipt, and Khata parsing. Do not commit `.env` or credentials.

Make the GitHub repository public in its GitHub repository settings if the deployment evaluator needs to clone it. Deploy on a host that supports Docker Compose and persistent volumes; attach a durable volume for PostgreSQL data. This MVP is not production-hardened: it has only a shared single-owner token (not account-level authentication or tenant isolation), a process-local rate limiter (not shared across replicas), no database migrations, backup/restore drills, or audit trail, and a fixed shop timezone. Complete those controls before using it with multiple shops or sensitive real-world data.

### Railway

Railway can build this repository using the root `Dockerfile`, which builds the frontend and serves it from the FastAPI application. To deploy this single-service app:

1. Push the repository to GitHub and create an empty Railway project.
2. Add a Railway PostgreSQL database.
3. Add one service from this GitHub repository. Leave the root directory as `/` so Railway detects the root `Dockerfile` and uses Docker to build the complete app instead of analyzing the repository with Railpack.
4. On the app service, add `DATABASE_URL` using Railway's reference picker to select the PostgreSQL service's `DATABASE_URL`. If entering it manually, use `${{Postgres.DATABASE_URL}}`, replacing `Postgres` with the exact database service name. Make sure the database has this variable, both services are in the same Railway environment, and deploy/apply the staged variable change. The app automatically adapts Railway's standard PostgreSQL URL for its psycopg driver. Add `GROQ_API_KEY` only if you want AI features.
5. In the service's networking settings, generate a public domain and set the service's target port to `8000`. The container uses Railway's `PORT` variable when provided.
6. Attach persistent storage to PostgreSQL.

The GitHub repository is currently public. Railway deployment itself still requires connecting the repository and setting service variables in your Railway account.
