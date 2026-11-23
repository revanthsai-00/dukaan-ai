# Dukaan AI — MVP 0.2

Voice-first bookkeeping starter for small shops. Stack: React + TypeScript + Vite, FastAPI, PostgreSQL, Groq. Wispr Flow is used as desktop dictation into the transaction text box; no Wispr API is assumed.

## Prerequisites
- Python 3.11+
- Node.js 20+
- Docker Desktop (for PostgreSQL)
- A Groq API key from https://console.groq.com/keys
- Wispr Flow desktop app (optional, for dictation)

## 1. Start PostgreSQL
From the project root:

```bash
docker compose up -d postgres
```

## 2. Configure and start the API

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and set `GROQ_API_KEY`. The model is configurable with `GROQ_MODEL`; check the current model availability in your Groq console if the default is unavailable.

```bash
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

## 3. Start the React app
In a second terminal, from the project root:

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open http://localhost:5173.

## 4. Try it
Enter or dictate:

`I sold 10 milk packets at 30 rupees each`

Expected: product `milk packets`, quantity `10`, unit price `30`, total `₹300`. Review the text before clicking Record sale. The API validates the extracted fields and persists the transaction.

Telugu / mixed-language example to test with your Groq model:

`ఈరోజు 10 పాల ప్యాకెట్లు ఒక్కొక్కటి 30 రూపాయలకు అమ్మాను`

## API endpoints
- `GET /api/health`
- `GET /api/summary`
- `GET /api/sales`
- `POST /api/sales/voice` body: `{"text":"Sold 10 milk packets at 30 rupees each"}`
- `POST /api/sales/manual`
- `POST /api/khata/conversation` body: `{"conversation_id":"...","text":"Ramesh ki 500 rupees credit ichanu"}`
- `GET /api/khata/conversation/{conversation_id}`
- `GET /api/khata/customers` — customer-wise outstanding credit
- `GET /api/khata/customers/{customer_id}` — complete customer Khata history and running balance
- `POST /api/khata/query` body: `{"question":"How much does Jahnavi owe?"}` — safe read-only data questions
- `GET /api/khata/credits` — recent confirmed credit entries
- `GET /api/khata/repayments` — recent confirmed customer repayments

## Credit conversation
Khata conversations keep their pending fields in PostgreSQL using a browser-persisted conversation ID. Dukaan asks for the customer, amount, product, and quantity as needed. It derives a unit price only when it matches the stated total to paise precision, then requires a separate `confirm` before creating a credit entry. `cancel` clears the pending details without saving. Customer repayments such as `Ramesh paid 200 rupees` also require confirmation and reduce the outstanding balance without changing the original credit entries.

## Run tests
From the project root:

```bash
cd backend && .venv/bin/python -m unittest discover -s tests -v
cd ../frontend && npm test
```

## Wispr Flow setup
Install Wispr Flow on your Mac, grant microphone and Accessibility permissions, select Telugu and English if available in your language settings, then use its dictation shortcut while the Dukaan AI textarea is focused. Flow inserts dictated text into the focused field; review it before saving. This MVP does not call a Wispr API or upload audio to Wispr from our backend.

## Current MVP boundaries
- One local shop workspace; no authentication or multi-tenant isolation yet.
- Sales ledger and a customer-wise Khata credit ledger. Inventory, purchases, and expenses remain future milestones.
- Dashboard day boundary is UTC in this MVP; configure the shop timezone before production.
- SQLAlchemy `create_all` is for local prototyping. Add Alembic migrations, authentication, audit trails, backups, rate limiting, and tenant isolation before production.
- LLM extraction is not trusted as an accounting authority. Confirm the dictated text and extracted values; add explicit review/approval UX before production.
