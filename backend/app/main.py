from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from app.core.config import settings
from app.db.session import Base, engine
from app.models import CreditConversation, CreditRepayment, CreditTransaction, CreditTransactionItem, Customer, Sale  # noqa: F401 - register model metadata
from app.models.inventory import InventoryItem  # noqa: F401 - register model metadata
from app.api.routes import router

Base.metadata.create_all(bind=engine)  # MVP only; replace with Alembic migrations before production.
app = FastAPI(title="Dukaan AI API", version="0.2.0")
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
