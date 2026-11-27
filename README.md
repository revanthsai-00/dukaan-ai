# Dukaan AI

Voice-first bookkeeping for small shops. The React dashboard, FastAPI backend, and PostgreSQL database run together with Docker Compose. Groq powers natural-language entry when configured; it is optional for startup.

## Features

- Daily sales totals, transaction count, average sale, and recent sales dashboard.
- Natural-language sale entry in English, Telugu, or mixed Telugu-English.
- Inventory balances with single- or multi-product natural-language stock-receipt entry (for example, “Received 100 rice bags and 50 oil tins”); sales and confirmed Khata credits deduct stock automatically.
- New products are created when stock is first received. Sales use the tracked inventory catalog to match clear Telugu/English product-name variants to the stored name; untracked products or quantities above available stock are rejected.
- Customer Khata/credit conversations that ask for missing details and require confirmation before saving.
- Customer balances, credit and repayment history, and read-only questions about shop data.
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

The app and dashboard start without a Groq key. Sales voice entry, Khata conversation parsing, and natural-language shop-data questions need `GROQ_API_KEY`; without it, those actions return an explicit “GROQ_API_KEY is not set” message. Add a key to `.env` only if you want those AI features. The key is never required to build or open the main screen. `DATABASE_URL` is required; the backend fails with a configuration error rather than silently trying `localhost` if it is missing.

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
uvicorn app.main:app --reload --port 8000
```

Run the frontend in a third terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` requests to the local FastAPI server.

## API endpoints

- `GET /api/health`, `GET /api/summary`, `GET /api/sales`
- `GET /api/inventory` — current product quantities
- `POST /api/inventory/receive` body: `{"text":"Received 100 rice bags and 50 oil tins"}` — add one or more received products
- `POST /api/sales/voice` — parse and record a sale from text
- `POST /api/sales/manual` — record a sale with explicit fields
- `POST /api/khata/conversation` and `GET /api/khata/conversation/{conversation_id}`
- `GET /api/khata/customers` and `GET /api/khata/customers/{customer_id}`
- `POST /api/khata/query` — answer supported read-only shop-data questions
- `GET /api/khata/credits` and `GET /api/khata/repayments`

## Tests

```bash
cd backend && .venv/bin/python -m unittest discover -s tests -v
cd ../frontend && npm test
```

## Deployment notes

The root `docker-compose.yml` builds and starts the web app, API, and database; publish port `3000` to expose the main screen. Copy `.env.example` to `.env` and set a strong, unique `POSTGRES_PASSWORD` before deploying. Set `GROQ_API_KEY` for voice sale, stock-receipt, and Khata parsing. Do not commit `.env` or credentials.

Make the GitHub repository public in its GitHub repository settings if the deployment evaluator needs to clone it. Deploy on a host that supports Docker Compose and persistent volumes; attach a durable volume for PostgreSQL data. This MVP is not production-hardened: add authentication/tenant isolation, database migrations, backups, rate limiting, audit trails, and shop timezone configuration before using it with real shop data.

### Railway

Railway can build this repository using the root `Dockerfile`, which builds the frontend and serves it from the FastAPI application. To deploy this single-service app:

1. Push the repository to GitHub and create an empty Railway project.
2. Add a Railway PostgreSQL database.
3. Add one service from this GitHub repository. Leave the root directory as `/` so Railway detects the root `Dockerfile` and uses Docker to build the complete app instead of analyzing the repository with Railpack.
4. On the app service, add `DATABASE_URL` using Railway's reference picker to select the PostgreSQL service's `DATABASE_URL`. If entering it manually, use `${{Postgres.DATABASE_URL}}`, replacing `Postgres` with the exact database service name. Make sure the database has this variable, both services are in the same Railway environment, and deploy/apply the staged variable change. The app automatically adapts Railway's standard PostgreSQL URL for its psycopg driver. Add `GROQ_API_KEY` only if you want AI features.
5. In the service's networking settings, generate a public domain and set the service's target port to `8000`. The container uses Railway's `PORT` variable when provided.
6. Attach persistent storage to PostgreSQL.

The GitHub repository is currently public. Railway deployment itself still requires connecting the repository and setting service variables in your Railway account.
