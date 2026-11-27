from datetime import datetime, time, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.inventory import InventoryItem
from app.models.sale import Sale
from app.models.credit import CreditRepayment, CreditTransaction, CreditTransactionItem, Customer
from app.schemas.sale import CreditConversationInput, CreditConversationOut, CreditOut, CustomerBalanceOut, CustomerKhataOut, DataQueryInput, DataQueryOut, InventoryItemOut, InventoryReceiptInput, InventoryReceiptOut, RepaymentOut, SaleCreate, SaleOut
from app.services.groq_parser import GroqParser
from app.services.credit_conversation import answer_data_question, customer_balances, customer_history, get_credit_conversation, process_credit_message
from app.services.inventory import InventoryError, deduct_stock, receive_stock_batch

router = APIRouter(prefix="/api")
parser = GroqParser()

@router.get("/health")
def health():
    return {"status": "ok", "service": "dukaan-ai-api"}

@router.get("/sales", response_model=list[SaleOut])
def list_sales(limit: int = 50, db: Session = Depends(get_db)):
    return db.scalars(select(Sale).order_by(Sale.created_at.desc()).limit(min(limit, 100))).all()

@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    start = datetime.combine(now.date(), time.min, tzinfo=timezone.utc)
    amount, count = db.execute(
        select(func.coalesce(func.sum(Sale.total_amount), 0), func.count(Sale.id))
        .where(Sale.created_at >= start)
    ).one()
    return {"today_sales": str(amount), "transactions": count, "currency": "INR"}

@router.get("/inventory", response_model=list[InventoryItemOut])
def list_inventory(db: Session = Depends(get_db)):
    return db.scalars(
        select(InventoryItem).order_by(InventoryItem.normalized_name)
    ).all()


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

@router.post("/sales/voice", response_model=SaleOut)
def create_sale_from_text(payload: dict, db: Session = Depends(get_db)):
    text = str(payload.get("text", "")).strip()
    if not text or len(text) > 2000:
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
            unit_price=parsed.unit_price, total_amount=total, source_text=text,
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
