from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.inventory import InventoryItem
from app.models.expense import Expense
from app.models.sale import Sale
from app.models.credit import CreditRepayment, CreditTransaction, CreditTransactionItem, Customer
from app.models.supplier import Supplier, SupplierPayment, SupplierPurchase, SupplierPurchaseItem
from app.schemas.assistant import AssistantCommandInput, AssistantCommandOut, AssistantStockReceiptInput
from app.schemas.sale import CreditConversationInput, CreditConversationOut, CreditOut, CustomerBalanceOut, CustomerDueReminderOut, CustomerKhataOut, CustomerReminderMarkedOut, DailySummaryOut, DataQueryInput, DataQueryOut, ExpenseInput, ExpenseOut, InventoryItemOut, InventoryReceiptInput, InventoryReceiptOut, InventoryThresholdUpdate, RepaymentOut, SaleCreate, SaleOut, SupplierLedgerEntryOut, SupplierOut, SupplierPaymentInput, SupplierPaymentOut, SupplierPurchaseInput, SupplierPurchaseOut, VoiceSaleInput
from app.services.groq_parser import GroqParser
from app.services.credit_conversation import answer_data_question, customer_balances, customer_due_reminders, customer_history, get_credit_conversation, process_credit_message
from app.services.inventory import InventoryError, deduct_stock, normalize_product_name, receive_stock_batch

router = APIRouter(prefix="/api")
parser = GroqParser()
BUSINESS_TIMEZONE = ZoneInfo("Asia/Kolkata")


def _business_day_bounds(report_date: date) -> tuple[datetime, datetime]:
    start_local = datetime.combine(report_date, time.min, tzinfo=BUSINESS_TIMEZONE)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


@router.get("/health")
def health():
    return {"status": "ok", "service": "dukaan-ai-api"}


@router.post("/assistant/command", response_model=AssistantCommandOut)
def parse_assistant_command(payload: AssistantCommandInput, db: Session = Depends(get_db)):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Enter a shop command.")
    try:
        inventory_products = db.scalars(
            select(InventoryItem.product_name).order_by(InventoryItem.normalized_name)
        ).all()
        supplier_names = db.scalars(select(Supplier.name).order_by(Supplier.normalized_name)).all()
        return parser.parse_assistant_command(text, inventory_products, supplier_names)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/sales", response_model=list[SaleOut])
def list_sales(limit: int = 50, db: Session = Depends(get_db)):
    return db.scalars(select(Sale).order_by(Sale.created_at.desc()).limit(min(limit, 100))).all()

@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    report_date = datetime.now(BUSINESS_TIMEZONE).date()
    start, end = _business_day_bounds(report_date)
    amount, count = db.execute(
        select(func.coalesce(func.sum(Sale.total_amount), 0), func.count(Sale.id))
        .where(Sale.created_at >= start, Sale.created_at < end)
    ).one()
    return {"today_sales": str(amount), "transactions": count, "currency": "INR"}


@router.get("/daily-summary", response_model=DailySummaryOut)
def daily_summary(
    business_date: date | None = None,
    period_days: int = Query(default=1, ge=1, le=3650),
    db: Session = Depends(get_db),
):
    report_date = business_date or datetime.now(BUSINESS_TIMEZONE).date()
    period_start = report_date - timedelta(days=period_days - 1)
    start, _ = _business_day_bounds(period_start)
    _, end = _business_day_bounds(report_date)
    rows = db.execute(
        select(Sale.payment_method, func.sum(Sale.total_amount), func.count(Sale.id))
        .where(Sale.created_at >= start, Sale.created_at < end)
        .group_by(Sale.payment_method)
    ).all()
    totals = {"cash": Decimal("0"), "upi": Decimal("0"), "card": Decimal("0"), "other": Decimal("0"), "unclassified": Decimal("0")}
    transactions = 0
    for payment_method, amount, count in rows:
        key = payment_method if payment_method in totals else "unclassified"
        totals[key] += Decimal(amount or 0)
        transactions += count
    credits_given = db.scalar(
        select(func.coalesce(func.sum(CreditTransaction.amount), 0))
        .where(CreditTransaction.created_at >= start, CreditTransaction.created_at < end)
    )
    repayments_received = db.scalar(
        select(func.coalesce(func.sum(CreditRepayment.amount), 0))
        .where(CreditRepayment.created_at >= start, CreditRepayment.created_at < end)
    )
    expenses_total = db.scalar(
        select(func.coalesce(func.sum(Expense.amount), 0))
        .where(Expense.expense_date >= period_start, Expense.expense_date <= report_date)
    )
    purchase_payments = db.scalar(
        select(func.coalesce(func.sum(SupplierPurchase.amount_paid), 0))
        .where(SupplierPurchase.created_at >= start, SupplierPurchase.created_at < end)
    )
    later_supplier_payments = db.scalar(
        select(func.coalesce(func.sum(SupplierPayment.amount), 0))
        .where(SupplierPayment.created_at >= start, SupplierPayment.created_at < end)
    )
    supplier_payments = Decimal(purchase_payments or 0) + Decimal(later_supplier_payments or 0)
    cost_rows = db.execute(
        select(
            SupplierPurchaseItem.product_name,
            func.sum(SupplierPurchaseItem.line_total),
            func.sum(SupplierPurchaseItem.quantity),
        ).group_by(SupplierPurchaseItem.product_name)
    ).all()
    weighted_costs = {
        normalize_product_name(product_name): (Decimal(cost or 0), Decimal(quantity or 0))
        for product_name, cost, quantity in cost_rows
        if quantity
    }
    sales_lines = db.execute(
        select(Sale.product_name, Sale.quantity, Sale.total_amount)
        .where(Sale.created_at >= start, Sale.created_at < end)
    ).all()
    cost_of_goods_sold = Decimal("0")
    unpriced_revenue = Decimal("0")

    def add_cost(product_name: str, quantity: Decimal, revenue: Decimal):
        nonlocal cost_of_goods_sold, unpriced_revenue
        cost_data = weighted_costs.get(normalize_product_name(product_name))
        if cost_data is None:
            unpriced_revenue += revenue
            return
        total_cost, total_quantity = cost_data
        average_cost = total_cost / total_quantity
        cost_of_goods_sold += (quantity * average_cost).quantize(Decimal("0.01"))

    for product_name, quantity, revenue in sales_lines:
        add_cost(product_name, Decimal(quantity), Decimal(revenue))
    credit_rows = db.scalars(
        select(CreditTransaction)
        .where(CreditTransaction.created_at >= start, CreditTransaction.created_at < end)
    ).all()
    credit_ids = [credit.id for credit in credit_rows]
    items_by_credit: dict[int, list[CreditTransactionItem]] = {credit_id: [] for credit_id in credit_ids}
    if credit_ids:
        for item in db.scalars(
            select(CreditTransactionItem)
            .where(CreditTransactionItem.credit_transaction_id.in_(credit_ids))
        ).all():
            items_by_credit[item.credit_transaction_id].append(item)
    for credit in credit_rows:
        items = items_by_credit[credit.id]
        if items:
            for item in items:
                add_cost(item.product_name, Decimal(item.quantity), Decimal(item.amount))
        else:
            add_cost(credit.product_name, Decimal(credit.quantity), Decimal(credit.amount))
    total_sales = sum(totals.values())
    credit_amount = Decimal(credits_given or 0)
    expenses_amount = Decimal(expenses_total or 0)
    cost_data_complete = unpriced_revenue == 0
    estimated_gross_profit = total_sales + credit_amount - cost_of_goods_sold if cost_data_complete else None
    estimated_net_profit = estimated_gross_profit - expenses_amount if estimated_gross_profit is not None else None
    return {
        "business_date": report_date,
        "period_start": period_start,
        "period_end": report_date,
        "period_days": period_days,
        "sales_total": total_sales,
        "transactions": transactions,
        "cash_sales": totals["cash"],
        "upi_sales": totals["upi"],
        "card_sales": totals["card"],
        "other_sales": totals["other"],
        "unclassified_sales": totals["unclassified"],
        "credits_given": credit_amount,
        "repayments_received": Decimal(repayments_received or 0),
        "expenses_total": expenses_amount,
        "supplier_payments": supplier_payments,
        "cost_of_goods_sold": cost_of_goods_sold.quantize(Decimal("0.01")),
        "estimated_gross_profit": estimated_gross_profit,
        "estimated_net_profit": estimated_net_profit,
        "cost_data_complete": cost_data_complete,
        "unpriced_revenue": unpriced_revenue.quantize(Decimal("0.01")),
        "net_after_recorded_outflows": total_sales + Decimal(repayments_received or 0) - expenses_amount - supplier_payments,
    }


@router.get("/expenses", response_model=list[ExpenseOut])
def list_expenses(business_date: date | None = None, db: Session = Depends(get_db)):
    report_date = business_date or datetime.now(BUSINESS_TIMEZONE).date()
    return db.scalars(
        select(Expense)
        .where(Expense.expense_date == report_date)
        .order_by(Expense.created_at.desc())
    ).all()


@router.post("/expenses", response_model=ExpenseOut)
def create_expense(payload: ExpenseInput, db: Session = Depends(get_db)):
    description = payload.description.strip()
    if not description:
        raise HTTPException(status_code=422, detail="Describe the expense.")
    expense = Expense(
        amount=payload.amount.quantize(Decimal("0.01")),
        category=payload.category,
        description=description,
        expense_date=payload.expense_date or datetime.now(BUSINESS_TIMEZONE).date(),
    )
    db.add(expense)
    db.commit()
    db.refresh(expense)
    return expense

@router.get("/inventory", response_model=list[InventoryItemOut])
def list_inventory(db: Session = Depends(get_db)):
    return db.scalars(
        select(InventoryItem).order_by(InventoryItem.normalized_name)
    ).all()


@router.patch("/inventory/{item_id}/threshold", response_model=InventoryItemOut)
def update_inventory_threshold(
    item_id: int,
    payload: InventoryThresholdUpdate,
    db: Session = Depends(get_db),
):
    item = db.get(InventoryItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Inventory item not found.")
    item.low_stock_threshold = payload.low_stock_threshold
    db.commit()
    db.refresh(item)
    return item


@router.post("/inventory/receive", response_model=InventoryReceiptOut)
def receive_inventory(payload: InventoryReceiptInput, db: Session = Depends(get_db)):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Describe the received product and quantity.")
    try:
        parsed = parser.parse_inventory_receipt(text)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if parsed.intent != "stock_received":
        raise HTTPException(status_code=422, detail=parsed.reply or "Describe goods received into the shop.")
    entries = (
        [(item.product_name, item.quantity) for item in parsed.items]
        if parsed.items
        else [(parsed.product_name, parsed.quantity)]
        if parsed.product_name and parsed.quantity is not None
        else []
    )
    if not entries:
        raise HTTPException(status_code=422, detail=parsed.reply or "Include each received product and its quantity.")
    if len(entries) > 100:
        raise HTTPException(status_code=422, detail="A single stock receipt can contain at most 100 products.")
    if any(not name.strip() or quantity <= 0 or quantity > Decimal("999999999") for name, quantity in entries):
        raise HTTPException(status_code=422, detail="Each product needs a name and a positive quantity within the supported range.")
    try:
        return {"items": receive_stock_batch(db, entries)}
    except InventoryError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/inventory/receive/reviewed", response_model=InventoryReceiptOut)
def receive_reviewed_inventory(payload: AssistantStockReceiptInput, db: Session = Depends(get_db)):
    entries = [(item.product_name.strip(), item.quantity) for item in payload.items]
    if any(not name for name, _ in entries):
        raise HTTPException(status_code=422, detail="Each received product needs a name.")
    try:
        return {"items": receive_stock_batch(db, entries)}
    except InventoryError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/suppliers/purchases", response_model=SupplierPurchaseOut)
def create_supplier_purchase(payload: SupplierPurchaseInput, db: Session = Depends(get_db)):
    supplier_name = " ".join(payload.supplier_name.split())
    normalized_name = normalize_product_name(supplier_name)
    entries = [(item.product_name.strip(), item.quantity) for item in payload.items]
    if any(not name for name, _ in entries):
        raise HTTPException(status_code=422, detail="Each purchased product needs a name.")
    total_amount = sum(
        (item.quantity * item.unit_cost).quantize(Decimal("0.01"))
        for item in payload.items
    ).quantize(Decimal("0.01"))
    if total_amount <= 0:
        raise HTTPException(status_code=422, detail="A supplier purchase must have a positive total cost.")
    if payload.amount_paid > total_amount:
        raise HTTPException(status_code=422, detail="Amount paid cannot exceed the purchase total.")

    supplier = db.scalar(
        select(Supplier)
        .where(Supplier.normalized_name == normalized_name)
        .with_for_update()
    )
    if supplier is None:
        supplier = Supplier(name=supplier_name, normalized_name=normalized_name)
        db.add(supplier)
        db.flush()
    try:
        receive_stock_batch(db, entries, commit=False)
        purchase = SupplierPurchase(
            supplier_id=supplier.id,
            total_amount=total_amount,
            amount_paid=payload.amount_paid.quantize(Decimal("0.01")),
            source_text=f"Purchase from {supplier.name}",
        )
        db.add(purchase)
        db.flush()
        db.add_all([
            SupplierPurchaseItem(
                purchase_id=purchase.id,
                product_name=item.product_name.strip(),
                quantity=item.quantity,
                unit_cost=item.unit_cost.quantize(Decimal("0.01")),
                line_total=(item.quantity * item.unit_cost).quantize(Decimal("0.01")),
            )
            for item in payload.items
        ])
        db.commit()
        db.refresh(purchase)
        return {
            "id": purchase.id,
            "supplier_id": supplier.id,
            "total_amount": purchase.total_amount,
            "amount_paid": purchase.amount_paid,
            "outstanding": purchase.total_amount - purchase.amount_paid,
            "created_at": purchase.created_at,
        }
    except InventoryError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/suppliers", response_model=list[SupplierOut])
def list_suppliers(db: Session = Depends(get_db)):
    suppliers = db.scalars(select(Supplier).order_by(Supplier.normalized_name)).all()
    results = []
    for supplier in suppliers:
        total_purchased, paid_at_purchase, purchase_count = db.execute(
            select(
                func.coalesce(func.sum(SupplierPurchase.total_amount), 0),
                func.coalesce(func.sum(SupplierPurchase.amount_paid), 0),
                func.count(SupplierPurchase.id),
            ).where(SupplierPurchase.supplier_id == supplier.id)
        ).one()
        later_payments = db.scalar(
            select(func.coalesce(func.sum(SupplierPayment.amount), 0))
            .where(SupplierPayment.supplier_id == supplier.id)
        )
        results.append({
            "id": supplier.id,
            "name": supplier.name,
            "total_purchased": total_purchased,
            "outstanding": Decimal(total_purchased) - Decimal(paid_at_purchase) - Decimal(later_payments or 0),
            "purchases": purchase_count,
        })
    return results


@router.post("/suppliers/{supplier_id}/payments", response_model=SupplierPaymentOut)
def record_supplier_payment(
    supplier_id: int,
    payload: SupplierPaymentInput,
    db: Session = Depends(get_db),
):
    supplier = db.scalar(select(Supplier).where(Supplier.id == supplier_id).with_for_update())
    if supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    total_purchased, paid_at_purchase = db.execute(
        select(
            func.coalesce(func.sum(SupplierPurchase.total_amount), 0),
            func.coalesce(func.sum(SupplierPurchase.amount_paid), 0),
        ).where(SupplierPurchase.supplier_id == supplier_id)
    ).one()
    later_payments = db.scalar(
        select(func.coalesce(func.sum(SupplierPayment.amount), 0))
        .where(SupplierPayment.supplier_id == supplier_id)
    )
    outstanding = Decimal(total_purchased) - Decimal(paid_at_purchase) - Decimal(later_payments or 0)
    if payload.amount > outstanding:
        raise HTTPException(status_code=409, detail=f"Payment exceeds the outstanding supplier balance of ₹{outstanding}.")
    payment = SupplierPayment(
        supplier_id=supplier_id,
        amount=payload.amount.quantize(Decimal("0.01")),
        source_text=payload.source_text.strip(),
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


@router.get("/suppliers/{supplier_id}/ledger", response_model=list[SupplierLedgerEntryOut])
def supplier_ledger(supplier_id: int, db: Session = Depends(get_db)):
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    purchases = db.scalars(
        select(SupplierPurchase)
        .where(SupplierPurchase.supplier_id == supplier_id)
        .order_by(SupplierPurchase.created_at.asc(), SupplierPurchase.id.asc())
    ).all()
    payments = db.scalars(
        select(SupplierPayment)
        .where(SupplierPayment.supplier_id == supplier_id)
        .order_by(SupplierPayment.created_at.asc(), SupplierPayment.id.asc())
    ).all()
    events = [
        (purchase.created_at, 0, purchase.id, "purchase", purchase)
        for purchase in purchases
    ] + [
        (payment.created_at, 1, payment.id, "payment", payment)
        for payment in payments
    ]
    events.sort(key=lambda event: (event[0], event[1], event[2]))
    purchase_ids = [purchase.id for purchase in purchases]
    items_by_purchase: dict[int, list[str]] = {purchase_id: [] for purchase_id in purchase_ids}
    if purchase_ids:
        for item in db.scalars(
            select(SupplierPurchaseItem)
            .where(SupplierPurchaseItem.purchase_id.in_(purchase_ids))
            .order_by(SupplierPurchaseItem.id)
        ).all():
            items_by_purchase[item.purchase_id].append(
                f"{item.quantity} × {item.product_name}"
            )
    running_balance = Decimal("0")
    ledger = []
    for _, _, event_id, entry_type, event in events:
        if entry_type == "purchase":
            amount = event.total_amount
            amount_paid = event.amount_paid
            running_balance += amount - amount_paid
            description = "Purchase · " + ", ".join(items_by_purchase[event_id])
        else:
            amount = event.amount
            amount_paid = amount
            running_balance -= amount
            description = event.source_text
        ledger.append({
            "id": event_id,
            "entry_type": entry_type,
            "amount": amount,
            "amount_paid": amount_paid,
            "outstanding": running_balance,
            "description": description,
            "created_at": event.created_at,
        })
    return ledger


@router.post("/sales/voice", response_model=SaleOut)
def create_sale_from_text(payload: VoiceSaleInput, db: Session = Depends(get_db)):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Enter a transaction under 2,000 characters.")
    try:
        inventory_products = db.scalars(
            select(InventoryItem.product_name).order_by(InventoryItem.normalized_name)
        ).all()
        parsed = parser.parse(text, inventory_products=inventory_products)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if parsed.intent != "sale":
        raise HTTPException(status_code=422, detail=parsed.reply or "Please describe a sale.")
    if not parsed.product_name or parsed.quantity is None or parsed.unit_price is None:
        raise HTTPException(status_code=422, detail=parsed.reply or "Please include product, quantity and unit price.")
    if parsed.quantity <= 0 or parsed.unit_price < 0:
        raise HTTPException(status_code=422, detail="Quantity must be positive and price cannot be negative.")
    total = (parsed.quantity * parsed.unit_price).quantize(Decimal("0.01"))
    try:
        deduct_stock(db, parsed.product_name.strip(), parsed.quantity)
        sale = Sale(
            product_name=parsed.product_name.strip(), quantity=parsed.quantity,
            unit_price=parsed.unit_price, total_amount=total,
            payment_method=payload.payment_method, source_text=text,
        )
        db.add(sale)
        db.commit()
        db.refresh(sale)
        return sale
    except InventoryError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc

@router.post("/sales/manual", response_model=SaleOut)
def create_sale(payload: SaleCreate, db: Session = Depends(get_db)):
    total = (payload.quantity * payload.unit_price).quantize(Decimal("0.01"))
    try:
        deduct_stock(db, payload.product_name, payload.quantity)
        sale = Sale(**payload.model_dump(), total_amount=total)
        db.add(sale)
        db.commit()
        db.refresh(sale)
        return sale
    except InventoryError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/khata/conversation", response_model=CreditConversationOut)
def credit_conversation(payload: CreditConversationInput, db: Session = Depends(get_db)):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Enter a message for the credit conversation.")
    try:
        return process_credit_message(db, payload.conversation_id, text, parser)
    except InventoryError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/khata/conversation/{conversation_id}", response_model=CreditConversationOut)
def read_credit_conversation(conversation_id: str, db: Session = Depends(get_db)):
    return get_credit_conversation(db, conversation_id)


@router.get("/khata/customers", response_model=list[CustomerBalanceOut])
def list_customer_balances(db: Session = Depends(get_db)):
    return customer_balances(db)


@router.get("/khata/due", response_model=list[CustomerDueReminderOut])
def list_customer_due_reminders(db: Session = Depends(get_db)):
    return customer_due_reminders(db)


@router.post("/khata/customers/{customer_id}/reminded", response_model=CustomerReminderMarkedOut)
def mark_customer_reminded(customer_id: int, db: Session = Depends(get_db)):
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    customer.last_reminded_at = datetime.now(timezone.utc)
    db.commit()
    return {"customer_id": customer.id, "last_reminded_at": customer.last_reminded_at}


@router.get("/khata/customers/{customer_id}", response_model=CustomerKhataOut)
def get_customer_history(customer_id: int, db: Session = Depends(get_db)):
    history = customer_history(db, customer_id)
    if history is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return history


@router.post("/khata/query", response_model=DataQueryOut)
def query_shop_data(payload: DataQueryInput, db: Session = Depends(get_db)):
    try:
        return answer_data_question(db, payload.question.strip(), parser)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/khata/credits", response_model=list[CreditOut])
def list_credit_transactions(limit: int = 50, db: Session = Depends(get_db)):
    rows = db.execute(
        select(CreditTransaction, Customer.name)
        .join(Customer, Customer.id == CreditTransaction.customer_id)
        .order_by(CreditTransaction.created_at.desc())
        .limit(max(1, min(limit, 100)))
    ).all()
    credit_ids = [credit.id for credit, _ in rows]
    items_by_credit: dict[int, list[dict]] = {credit_id: [] for credit_id in credit_ids}
    if credit_ids:
        for item in db.scalars(select(CreditTransactionItem).where(CreditTransactionItem.credit_transaction_id.in_(credit_ids))).all():
            items_by_credit[item.credit_transaction_id].append({"product_name": item.product_name, "quantity": item.quantity, "unit_price": item.unit_price})
    return [
        {
            "id": credit.id,
            "customer_id": credit.customer_id,
            "customer_name": customer_name,
            "product_name": credit.product_name,
            "quantity": credit.quantity,
            "unit_price": credit.unit_price,
            "amount": credit.amount,
            "due_date": credit.due_date,
            "source_text": credit.source_text,
            "created_at": credit.created_at,
            "items": items_by_credit[credit.id] or None,
        }
        for credit, customer_name in rows
    ]


@router.get("/khata/repayments", response_model=list[RepaymentOut])
def list_repayments(limit: int = 50, db: Session = Depends(get_db)):
    rows = db.execute(
        select(CreditRepayment, Customer.name)
        .join(Customer, Customer.id == CreditRepayment.customer_id)
        .order_by(CreditRepayment.created_at.desc())
        .limit(max(1, min(limit, 100)))
    ).all()
    return [
        {
            "id": repayment.id,
            "customer_id": repayment.customer_id,
            "customer_name": customer_name,
            "amount": repayment.amount,
            "source_text": repayment.source_text,
            "created_at": repayment.created_at,
        }
        for repayment, customer_name in rows
    ]
