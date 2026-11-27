# Dukaan AI

Voice-first bookkeeping for small shops. The React dashboard, FastAPI backend, and PostgreSQL database run together with Docker Compose. Groq powers natural-language entry when configured; it is optional for startup.

## Features

- Daily sales totals, transaction count, average sale, and recent sales dashboard.
- Natural-language sale entry in English, Telugu, or mixed Telugu-English.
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

The app and dashboard start without a Groq key. Sales voice entry, Khata conversation parsing, and natural-language shop-data questions need `GROQ_API_KEY`; without it, those actions return an explicit “GROQ_API_KEY is not set” message. Add a key to `.env` only if you want those AI features. The key is never required to build or open the main screen.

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

The root `docker-compose.yml` builds and starts the web app, API, and database; publish port `3000` to expose the main screen. Copy `.env.example` to `.env` and set a strong, unique `POSTGRES_PASSWORD` before deploying. Set `GROQ_API_KEY` only when using the AI features. Do not commit `.env` or credentials.

Make the GitHub repository public in its GitHub repository settings if the deployment evaluator needs to clone it. Deploy on a host that supports Docker Compose and persistent volumes; attach a durable volume for PostgreSQL data. This MVP is not production-hardened: add authentication/tenant isolation, database migrations, backups, rate limiting, audit trails, and shop timezone configuration before using it with real shop data.

### Railway

Railway maps Compose services to separate Railway services rather than running the Compose file directly. To deploy this project there:

1. Push the repository to GitHub and create an empty Railway project.
2. Add a Railway PostgreSQL database.
3. Add a backend service named `backend` from the GitHub repository. Set its root directory to `/backend`; Railway will use `backend/Dockerfile`. Add `DATABASE_URL` as `postgresql+psycopg://${{Postgres.PGUSER}}:${{Postgres.PGPASSWORD}}@${{Postgres.PGHOST}}:${{Postgres.PGPORT}}/${{Postgres.PGDATABASE}}`. Add `GROQ_API_KEY` only if you want AI features.
4. Add a frontend service from the same repository. Set its root directory to `/frontend`; Railway will use `frontend/Dockerfile`. Set `BACKEND_URL` to `http://backend.railway.internal:8000` and `NGINX_ENVSUBST_FILTER` to `^BACKEND_URL$`.
5. Generate a public domain for the frontend service and set its target port to `80`. Keep the backend private; it listens on port `8000`.
6. Connect the backend service to the PostgreSQL service using Railway's variable references and attach persistent storage to the database.

The GitHub repository is currently public. Railway deployment itself still requires connecting the repository and setting service variables in your Railway account.
