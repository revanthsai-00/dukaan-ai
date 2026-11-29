from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import text
from app.core.config import settings
from app.core.security import ApiProtectionMiddleware
from app.db.session import Base, engine
from app.models import CreditConversation, CreditRepayment, CreditTransaction, CreditTransactionItem, Customer, Expense, Sale, Supplier, SupplierPayment, SupplierPurchase, SupplierPurchaseItem  # noqa: F401 - register model metadata
from app.models.inventory import InventoryItem  # noqa: F401 - register model metadata
from app.api.routes import router

if settings.app_environment.casefold() == "production" and (
    len(settings.api_access_token) < 32
    or settings.api_access_token.strip() != settings.api_access_token
):
    raise RuntimeError(
        "API_ACCESS_TOKEN must contain at least 32 characters in production. "
        "Set a unique secret before starting the API."
    )

Base.metadata.create_all(bind=engine)  # MVP only; replace with Alembic migrations before production.
if engine.dialect.name == "postgresql":
    with engine.begin() as connection:
        connection.execute(text(
            "ALTER TABLE inventory_items "
            "ADD COLUMN IF NOT EXISTS low_stock_threshold NUMERIC(12, 3) NOT NULL DEFAULT 50"
        ))
        connection.execute(text(
            "ALTER TABLE sales ADD COLUMN IF NOT EXISTS payment_method VARCHAR(16)"
        ))
        connection.execute(text(
            "ALTER TABLE credit_transactions ADD COLUMN IF NOT EXISTS due_date DATE"
        ))
        connection.execute(text(
            "ALTER TABLE customers ADD COLUMN IF NOT EXISTS last_reminded_at TIMESTAMPTZ"
        ))
        connection.execute(text(
            "UPDATE credit_transactions "
            "SET due_date = (created_at AT TIME ZONE 'Asia/Kolkata')::date + 30 "
            "WHERE due_date IS NULL"
        ))
app = FastAPI(title="Dukaan AI API", version="0.2.0")
app.add_middleware(
    ApiProtectionMiddleware,
    access_token=settings.api_access_token,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)

static_dir = Path(__file__).parent / "static"
index_file = static_dir / "index.html"
assets_dir = static_dir / "assets"

if assets_dir.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")


@app.get("/", include_in_schema=False)
def dashboard():
    if index_file.is_file():
        return FileResponse(index_file)
    return {"service": "dukaan-ai-api", "docs": "/docs"}
