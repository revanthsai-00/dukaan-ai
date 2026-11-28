from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class AssistantCommandInput(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class AssistantCommandItem(BaseModel):
    product_name: str = Field(min_length=1, max_length=160)
    quantity: Decimal = Field(gt=0, le=999999999)
    unit_cost: Decimal | None = Field(default=None, ge=0, le=999999999)


class AssistantStockReceiptInput(BaseModel):
    items: list[AssistantCommandItem] = Field(min_length=1, max_length=100)


class AssistantCommandOut(BaseModel):
    intent: Literal[
        "sale",
        "stock_receipt",
        "inventory_threshold",
        "khata",
        "supplier_purchase",
        "supplier_payment",
        "expense",
        "data_question",
        "unknown",
    ]
    reply: str = ""
    product_name: str | None = None
    quantity: Decimal | None = Field(default=None, gt=0, le=999999999)
    unit_price: Decimal | None = Field(default=None, ge=0, le=999999999)
    payment_method: Literal["cash", "upi", "card", "other"] | None = None
    low_stock_threshold: Decimal | None = Field(default=None, ge=0, le=999999999)
    items: list[AssistantCommandItem] | None = Field(default=None, max_length=100)
    supplier_name: str | None = Field(default=None, max_length=160)
    amount: Decimal | None = Field(default=None, gt=0, le=999999999)
    amount_paid: Decimal | None = Field(default=None, ge=0, le=999999999)
    category: Literal["rent", "utilities", "wages", "transport", "other"] | None = None
    description: str | None = Field(default=None, max_length=500)
