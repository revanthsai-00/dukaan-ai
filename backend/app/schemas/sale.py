from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

class SaleCreate(BaseModel):
    product_name: str = Field(min_length=1, max_length=160)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    payment_method: Literal["cash", "upi", "card", "other"]
    source_text: str = Field(min_length=1, max_length=2000)

class VoiceSaleInput(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    payment_method: Literal["cash", "upi", "card", "other"]

class VoiceSaleReviewOut(BaseModel):
    intent: str
    product_name: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    payment_method: Literal["cash", "upi", "card", "other"]
    source_text: str
    reply: str = ""

class SaleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_name: str
    quantity: Decimal
    unit_price: Decimal
    total_amount: Decimal
    payment_method: str | None
    source_text: str
    created_at: datetime

class DailySummaryOut(BaseModel):
    business_date: date
    period_start: date
    period_end: date
    period_days: int
    sales_total: Decimal
    transactions: int
    cash_sales: Decimal
    upi_sales: Decimal
    card_sales: Decimal
    other_sales: Decimal
    unclassified_sales: Decimal
    credits_given: Decimal
    repayments_received: Decimal
    expenses_total: Decimal
    supplier_payments: Decimal
    cost_of_goods_sold: Decimal
    estimated_gross_profit: Decimal | None
    estimated_net_profit: Decimal | None
    cost_data_complete: bool
    unpriced_revenue: Decimal
    net_after_recorded_outflows: Decimal


class ExpenseInput(BaseModel):
    amount: Decimal = Field(gt=0, le=999999999)
    category: Literal["rent", "utilities", "wages", "transport", "other"]
    description: str = Field(min_length=1, max_length=500)
    expense_date: date | None = None


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    amount: Decimal
    category: str
    description: str
    expense_date: date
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
    quantity: Decimal = Field(gt=0, le=999999999)


class InventoryReceiptInput(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class InventoryItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_name: str
    quantity_on_hand: Decimal
    low_stock_threshold: Decimal
    updated_at: datetime


class InventoryThresholdUpdate(BaseModel):
    low_stock_threshold: Decimal = Field(ge=0, le=999999999)


class InventoryReceiptOut(BaseModel):
    items: list[InventoryItemOut]


class InventoryReceiptReviewOut(BaseModel):
    items: list[InventoryReceiptItem]
    reply: str = ""


class SupplierPurchaseItemInput(BaseModel):
    product_name: str = Field(min_length=1, max_length=160)
    quantity: Decimal = Field(gt=0, le=999999999)
    unit_cost: Decimal = Field(ge=0, le=999999999)


class SupplierPurchaseInput(BaseModel):
    supplier_name: str = Field(min_length=1, max_length=160)
    items: list[SupplierPurchaseItemInput] = Field(min_length=1, max_length=100)
    amount_paid: Decimal = Field(ge=0, le=999999999, default=Decimal("0"))


class SupplierPurchaseOut(BaseModel):
    id: int
    supplier_id: int
    total_amount: Decimal
    amount_paid: Decimal
    outstanding: Decimal
    created_at: datetime


class SupplierPaymentInput(BaseModel):
    amount: Decimal = Field(gt=0, le=999999999)
    source_text: str = Field(min_length=1, max_length=2000, default="Supplier payment")


class SupplierPaymentOut(BaseModel):
    id: int
    supplier_id: int
    amount: Decimal
    source_text: str
    created_at: datetime


class SupplierOut(BaseModel):
    id: int
    name: str
    total_purchased: Decimal
    outstanding: Decimal
    purchases: int


class SupplierLedgerEntryOut(BaseModel):
    id: int
    entry_type: Literal["purchase", "payment"]
    amount: Decimal
    amount_paid: Decimal
    outstanding: Decimal
    description: str
    created_at: datetime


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
    due_date: date | None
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


class CustomerDueReminderOut(BaseModel):
    customer_id: int
    customer_name: str
    balance_outstanding: Decimal
    outstanding: Decimal
    overdue_amount: Decimal
    due_soon_amount: Decimal
    next_due_date: date
    last_reminded_at: datetime | None


class CustomerReminderMarkedOut(BaseModel):
    customer_id: int
    last_reminded_at: datetime


class KhataHistoryEntryOut(BaseModel):
    id: int
    entry_type: str
    amount: Decimal
    running_balance: Decimal
    product_name: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    items: list[CreditItem] | None = None
    due_date: date | None = None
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
    product_name: str | None = None
    supplier_name: str | None = None
    period_days: int | None = Field(default=None, ge=1, le=3650)


class DataQueryOut(BaseModel):
    answer: str
    rows: list[dict] = []
