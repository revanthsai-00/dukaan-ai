from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.db.session import Base, engine
from app.models import CreditConversation, CreditRepayment, CreditTransaction, CreditTransactionItem, Customer, Sale  # noqa: F401 - register model metadata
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
