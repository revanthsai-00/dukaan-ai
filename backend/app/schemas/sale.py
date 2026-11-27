from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field

class SaleCreate(BaseModel):
    product_name: str = Field(min_length=1, max_length=160)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    source_text: str = Field(min_length=1, max_length=2000)

class SaleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_name: str
    quantity: Decimal
    unit_price: Decimal
    total_amount: Decimal
    source_text: str
    created_at: datetime

class ParseResult(BaseModel):
    intent: str
    product_name: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    reply: str


class InventoryReceiptParseResult(BaseModel):
    intent: str
    product_name: str | None = None
    quantity: Decimal | None = None
    items: list["InventoryReceiptItem"] | None = None
    reply: str = ""


class InventoryReceiptItem(BaseModel):
    product_name: str = Field(min_length=1, max_length=160)
    quantity: Decimal = Field(gt=0)


class InventoryReceiptInput(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class InventoryItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_name: str
    quantity_on_hand: Decimal
    updated_at: datetime


class InventoryReceiptOut(BaseModel):
    items: list[InventoryItemOut]


class CreditParseResult(BaseModel):
    intent: str
    customer_name: str | None = None
    amount: Decimal | None = None
    product_name: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    items: list["CreditItem"] | None = None
    reply: str = ""


class CreditItem(BaseModel):
    product_name: str = Field(min_length=1, max_length=160)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)


class CreditConversationInput(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=36)
    text: str = Field(min_length=1, max_length=2000)


class CreditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    customer_name: str
    product_name: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    source_text: str
    created_at: datetime
    items: list[CreditItem] | None = None


class RepaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    customer_name: str
    amount: Decimal
    source_text: str
    created_at: datetime


class CreditConversationOut(BaseModel):
    conversation_id: str
    status: str
    reply: str
    pending: dict | None = None
    credit: CreditOut | None = None
    repayment: RepaymentOut | None = None


class CustomerBalanceOut(BaseModel):
    customer_id: int
    customer_name: str
    outstanding: Decimal
    transactions: int


class KhataHistoryEntryOut(BaseModel):
    id: int
    entry_type: str
    amount: Decimal
    running_balance: Decimal
    product_name: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    items: list[CreditItem] | None = None
    source_text: str
    created_at: datetime


class CustomerKhataOut(BaseModel):
    customer_id: int
    customer_name: str
    outstanding: Decimal
    entries: list[KhataHistoryEntryOut]


class DataQueryInput(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class DataQueryParseResult(BaseModel):
    intent: str
    customer_name: str | None = None


class DataQueryOut(BaseModel):
    answer: str
    rows: list[dict] = []
