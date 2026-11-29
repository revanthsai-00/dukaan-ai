from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation

from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.credit import CreditConversation, CreditRepayment, CreditTransaction, CreditTransactionItem, Customer
from app.models.expense import Expense
from app.models.inventory import InventoryItem
from app.models.sale import Sale
from app.models.supplier import Supplier, SupplierPayment, SupplierPurchase, SupplierPurchaseItem
from app.schemas.sale import CreditParseResult
from app.services.groq_parser import GroqParser
from app.services.inventory import deduct_stock, normalize_product_name

CENT = Decimal("0.01")
BUSINESS_TIMEZONE = ZoneInfo("Asia/Kolkata")


def _decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _is_complete(pending: dict) -> bool:
    if pending.get("transaction_type") == "repayment":
        return all(pending.get(key) not in (None, "") for key in ("customer_name", "amount"))
    if pending.get("items"):
        return pending.get("customer_name") not in (None, "") and pending.get("amount") not in (None, "") and _items_total(pending["items"]) == _decimal(pending["amount"])
    return all(pending.get(key) not in (None, "") for key in ("customer_name", "amount", "product_name", "quantity", "unit_price"))


def _items_total(items: list[dict]) -> Decimal | None:
    total = Decimal("0")
    try:
        for item in items:
            product_name = str(item.get("product_name", "")).strip()
            quantity = _decimal(item.get("quantity"))
            unit_price = _decimal(item.get("unit_price"))
            if not product_name or quantity is None or unit_price is None or quantity <= 0 or unit_price < 0:
                return None
            line_amount = (quantity * unit_price).quantize(CENT)
            total += line_amount
        return total.quantize(CENT) if items else None
    except (AttributeError, InvalidOperation):
        return None


def _items_summary(items: list[dict]) -> str:
    return "; ".join(f"{item['quantity']} × {item['product_name']} at ₹{item['unit_price']}" for item in items)


def _details_request(pending: dict) -> str:
    if pending.get("transaction_type") == "repayment":
        missing = []
        if not pending.get("customer_name"):
            missing.append("the customer's name")
        if not pending.get("amount"):
            missing.append("the repayment amount")
        return f"I still need {', and '.join(missing)} before confirming this repayment."
    missing = []
    if pending.get("items") and _items_total(pending["items"]) != _decimal(pending.get("amount")):
        return "The item totals do not match the stated credit amount. Please correct the amount or item prices before confirming."
    if not pending.get("product_name"):
        missing.append("which product was given")
    if not pending.get("quantity"):
        missing.append("how many were given")
    if not pending.get("customer_name"):
        missing.append("the customer's name")
    if not pending.get("amount") and not pending.get("unit_price"):
        missing.append("the total amount or unit price")
    if pending.get("amount") and pending.get("quantity") and not pending.get("unit_price"):
        missing.append("a unit price that matches the total amount")
    who = pending.get("customer_name")
    amount = pending.get("amount")
    subject = f" for {who}'s ₹{amount} credit" if who and amount else " for this credit"
    return f"I still need {', and '.join(missing)}{subject}. Please provide those details before confirming."


def _explicit_action(text: str) -> str | None:
    normalized = " ".join(text.casefold().strip().split()).strip(" .!?,")
    if normalized in {"cancel", "cancel it", "cancel this", "stop", "never mind", "nevermind", "వద్దు", "రద్దు", "vaddu", "aapu"}:
        return "cancel"
    if normalized in {"confirm", "confirm it", "confirm credit", "confirm repayment", "yes", "yes confirm", "correct", "అవును", "సరే", "avunu", "sare"}:
        return "confirm"
    return None


def _clear_repayment_message(text: str) -> bool:
    """Handle unambiguous repayment language locally so an LLM label cannot reverse it."""
    normalized = " ".join(text.casefold().strip().split())
    repayment_phrases = (
        "repaid",
        "repayment",
        "paid back",
        "paid ₹",
        "paid rs",
        " paid ",
        "ichadu",
        "ichindi",
        "kattadu",
        "kattindi",
        "తిరిగి ఇచ్చ",
        "చెల్లించాడు",
        "చెల్లించింది",
    )
    return any(phrase in normalized for phrase in repayment_phrases)


def process_credit_message(db: Session, conversation_id: str, text: str, parser: GroqParser) -> dict:
    """Advance a persisted credit conversation; saving is possible only on a later confirm turn."""
    conversation = db.get(CreditConversation, conversation_id)
    if conversation is None:
        conversation = CreditConversation(id=conversation_id, pending=None)
        db.add(conversation)
        db.flush()

    old_pending = dict(conversation.pending) if conversation.pending else None
    explicit_action = _explicit_action(text)
    parsed: CreditParseResult | None = None
    if explicit_action is None:
        parsed = parser.parse_credit(text, old_pending)
    intent = explicit_action or (parsed.intent.strip().lower() if parsed else "other")
    if explicit_action is None and _clear_repayment_message(text):
        intent = "repayment"
    parsed_reply = parsed.reply if parsed else ""

    if intent == "cancel":
        conversation.pending = None
        db.commit()
        return {"conversation_id": conversation_id, "status": "cancelled", "reply": parsed_reply or "Cancelled. No credit was saved.", "pending": None, "credit": None}

    if intent == "confirm":
        if not old_pending or not _is_complete(old_pending):
            conversation.pending = old_pending
            db.commit()
            reply = parsed_reply or (_details_request(old_pending) if old_pending else "There is no pending credit to confirm.")
            return {"conversation_id": conversation_id, "status": "pending" if old_pending else "idle", "reply": reply, "pending": old_pending, "credit": None}
        pending = old_pending
        customer_key = pending["customer_name"].strip().casefold()
        customer = db.scalar(select(Customer).where(Customer.normalized_name == customer_key))
        if pending.get("transaction_type") == "repayment" and customer is None:
            conversation.pending = old_pending
            db.commit()
            return {"conversation_id": conversation_id, "status": "pending", "reply": f"I cannot find a Khata balance for {pending['customer_name']}. Please correct the customer name or cancel.", "pending": old_pending, "credit": None, "repayment": None}
        if customer is None:
            customer = Customer(name=pending["customer_name"].strip(), normalized_name=customer_key)
            db.add(customer)
            db.flush()
        amount = Decimal(pending["amount"]).quantize(CENT)
        if pending.get("transaction_type") == "repayment":
            outstanding = customer_outstanding(db, customer.id)
            if amount > outstanding:
                conversation.pending = old_pending
                db.commit()
                return {"conversation_id": conversation_id, "status": "pending", "reply": f"{pending['customer_name']} has ₹{outstanding} outstanding, so a ₹{amount} repayment cannot be saved. Correct it or cancel.", "pending": old_pending, "credit": None, "repayment": None}
            repayment = CreditRepayment(customer_id=customer.id, amount=amount, source_text=pending.get("source_text", text))
            db.add(repayment)
            db.flush()
            result = {"id": repayment.id, "customer_id": customer.id, "customer_name": customer.name, "amount": repayment.amount, "source_text": repayment.source_text, "created_at": repayment.created_at}
            conversation.pending = None
            db.commit()
            return {"conversation_id": conversation_id, "status": "confirmed", "reply": parsed_reply or f"Repayment of ₹{amount} recorded for {customer.name}.", "pending": None, "credit": None, "repayment": result}
        items = pending.get("items") or []
        if items:
            product_name = "Multiple items"
            quantity = Decimal("1")
            unit_price = amount
        else:
            product_name = pending["product_name"].strip()
            quantity = Decimal(pending["quantity"])
            unit_price = Decimal(pending["unit_price"]).quantize(CENT)
        if items:
            for item in items:
                deduct_stock(db, item["product_name"].strip(), Decimal(str(item["quantity"])))
        else:
            deduct_stock(db, product_name, quantity)
        credit = CreditTransaction(
            customer_id=customer.id,
            product_name=product_name,
            quantity=quantity,
            unit_price=unit_price,
            amount=amount,
            due_date=datetime.now(BUSINESS_TIMEZONE).date() + timedelta(days=30),
            source_text=pending.get("source_text", text),
        )
        db.add(credit)
        db.flush()
        if items:
            for item in items:
                item_quantity = Decimal(str(item["quantity"]))
                item_unit_price = Decimal(str(item["unit_price"])).quantize(CENT)
                db.add(CreditTransactionItem(
                    credit_transaction_id=credit.id,
                    product_name=item["product_name"].strip(),
                    quantity=item_quantity,
                    unit_price=item_unit_price,
                    amount=(item_quantity * item_unit_price).quantize(CENT),
                ))
        result = {
            "id": credit.id,
            "customer_id": customer.id,
            "customer_name": customer.name,
            "product_name": credit.product_name,
            "quantity": credit.quantity,
            "unit_price": credit.unit_price,
            "amount": credit.amount,
            "due_date": credit.due_date,
            "source_text": credit.source_text,
            "created_at": credit.created_at,
            "items": items or None,
        }
        conversation.pending = None
        db.commit()
        return {"conversation_id": conversation_id, "status": "confirmed", "reply": parsed_reply or f"Credit of ₹{amount} recorded for {customer.name}.", "pending": None, "credit": result, "repayment": None}

    if intent in {"credit", "repayment"} and old_pending:
        # Models sometimes label a short answer such as "5 rice bags" as a new
        # credit. Treat it as a continuation unless it includes a new customer and
        # total amount, which is a strong signal that it is a separate transaction.
        has_customer_and_amount = parsed and parsed.customer_name and parsed.amount is not None
        same_customer = has_customer_and_amount and (
            not old_pending.get("customer_name")
            or parsed.customer_name.strip().casefold() == str(old_pending["customer_name"]).strip().casefold()
        )
        same_amount = has_customer_and_amount and (
            old_pending.get("amount") is None or _decimal(parsed.amount) == _decimal(old_pending["amount"])
        )
        if has_customer_and_amount and not (same_customer and same_amount):
            conversation.pending = old_pending
            db.commit()
            reply = "There is already a pending credit. "
            reply += _details_request(old_pending) if not _is_complete(old_pending) else "Please confirm or cancel it before starting another credit."
            return {"conversation_id": conversation_id, "status": "awaiting_confirmation" if _is_complete(old_pending) else "pending", "reply": reply, "pending": old_pending, "credit": None}
        intent = "correction"

    if intent not in {"credit", "repayment", "correction", "other"}:
        intent = "other"
    pending = old_pending or {
        "transaction_type": "repayment" if intent == "repayment" else "credit",
        "customer_name": None,
        "amount": None,
        "product_name": None,
        "quantity": None,
        "unit_price": None,
        "items": None,
        "unit_price_explicit": False,
        "source_text": "",
    }
    if old_pending is None and intent == "other":
        pending["transaction_type"] = "credit"
    # New values overwrite old ones; nulls mean the latest message did not state that field.
    for key in ("customer_name", "product_name"):
        value = getattr(parsed, key) if parsed else None
        if value is not None and value.strip():
            pending[key] = value.strip()
    for key in ("amount", "quantity", "unit_price"):
        value = getattr(parsed, key) if parsed else None
        if value is not None:
            pending[key] = str(value)
            if key == "unit_price":
                pending["unit_price_explicit"] = True
    if parsed and parsed.items:
        pending["items"] = [
            {
                "product_name": item.product_name.strip(),
                "quantity": str(item.quantity),
                "unit_price": str(item.unit_price),
            }
            for item in parsed.items
        ]
        # Multi-item credits do not have one meaningful quantity or unit price.
        pending["product_name"] = None
        pending["quantity"] = None
        pending["unit_price"] = None
        pending["unit_price_explicit"] = False
    pending["source_text"] = " ".join(part for part in (pending.get("source_text", ""), text.strip()) if part).strip()

    amount = _decimal(pending.get("amount"))
    quantity = _decimal(pending.get("quantity"))
    unit_price = _decimal(pending.get("unit_price"))
    if amount is not None and amount <= 0 or quantity is not None and quantity <= 0 or unit_price is not None and unit_price < 0:
        conversation.pending = pending
        db.commit()
        return {"conversation_id": conversation_id, "status": "pending", "reply": "Amounts and quantities must be positive. Please correct the details or cancel.", "pending": pending, "credit": None}
    if (amount is not None and amount.quantize(CENT) != amount) or (unit_price is not None and unit_price.quantize(CENT) != unit_price) or (quantity is not None and quantity.quantize(Decimal("0.001")) != quantity):
        conversation.pending = pending
        db.commit()
        return {"conversation_id": conversation_id, "status": "pending", "reply": "Use amounts to two decimal places and quantities to three decimal places. Please correct the details or cancel.", "pending": pending, "credit": None}

    if pending.get("transaction_type") == "repayment":
        if _is_complete(pending):
            pending["amount"] = str(Decimal(pending["amount"]).quantize(CENT))
            conversation.pending = pending
            db.commit()
            summary = f"{pending['customer_name']} paid ₹{pending['amount']}. Reply confirm to save or cancel/correct it."
            return {"conversation_id": conversation_id, "status": "awaiting_confirmation", "reply": parsed_reply or summary, "pending": pending, "credit": None, "repayment": None}
        conversation.pending = pending if any(pending.get(k) for k in ("customer_name", "amount")) else None
        db.commit()
        return {"conversation_id": conversation_id, "status": "pending" if conversation.pending else "idle", "reply": parsed_reply or _details_request(pending), "pending": conversation.pending, "credit": None, "repayment": None}

    if pending.get("items"):
        items_total = _items_total(pending["items"])
        if items_total is None:
            conversation.pending = pending
            db.commit()
            return {"conversation_id": conversation_id, "status": "pending", "reply": "Each item needs a product, positive quantity, and unit price. Please correct the items or cancel.", "pending": pending, "credit": None, "repayment": None}
        if amount is None:
            pending["amount"] = str(items_total)
            amount = items_total
        if items_total != amount.quantize(CENT):
            conversation.pending = pending
            db.commit()
            return {"conversation_id": conversation_id, "status": "pending", "reply": "The item totals do not match the stated credit amount. Please correct the amount or item prices before confirming.", "pending": pending, "credit": None, "repayment": None}
        pending["amount"] = str(items_total)
        conversation.pending = pending
        db.commit()
        summary = f"{pending['customer_name']}: {_items_summary(pending['items'])} = ₹{items_total}. Reply confirm to save or cancel/correct it."
        return {"conversation_id": conversation_id, "status": "awaiting_confirmation", "reply": parsed_reply or summary, "pending": pending, "credit": None, "repayment": None}

    # Derive a missing value only when exact arithmetic at the stored currency precision permits it.
    if amount is not None and quantity is not None and (unit_price is None or not pending.get("unit_price_explicit", False)):
        candidate = amount / quantity
        if candidate.quantize(CENT) * quantity == amount:
            pending["unit_price"] = str(candidate.quantize(CENT))
            unit_price = candidate.quantize(CENT)
            pending["unit_price_explicit"] = False
        else:
            pending["unit_price"] = None
            pending["unit_price_explicit"] = False
    elif amount is None and quantity is not None and unit_price is not None:
        amount = (quantity * unit_price).quantize(CENT)
        pending["amount"] = str(amount)
    elif amount is not None and quantity is not None and unit_price is not None:
        if (quantity * unit_price).quantize(CENT) != amount.quantize(CENT):
            conversation.pending = pending
            db.commit()
            return {"conversation_id": conversation_id, "status": "pending", "reply": "The amount, quantity, and unit price do not match. Please correct one of them or cancel.", "pending": pending, "credit": None}

    if _is_complete(pending):
        pending["amount"] = str(Decimal(pending["amount"]).quantize(CENT))
        pending["unit_price"] = str(Decimal(pending["unit_price"]).quantize(CENT))
        conversation.pending = pending
        db.commit()
        summary = f"{pending['customer_name']}: {pending['quantity']} × {pending['product_name']} at ₹{pending['unit_price']} = ₹{pending['amount']}. Reply confirm to save or cancel/correct it."
        return {"conversation_id": conversation_id, "status": "awaiting_confirmation", "reply": parsed_reply or summary, "pending": pending, "credit": None, "repayment": None}

    missing = []
    if not pending.get("customer_name"):
        missing.append("customer name")
    if not pending.get("amount"):
        missing.append("total credit amount or unit price")
    if not pending.get("product_name"):
        missing.append("product")
    if not pending.get("quantity"):
        missing.append("quantity")
    if not pending.get("unit_price") and pending.get("amount") and pending.get("quantity"):
        missing.append("a unit price that exactly matches the total")
    fallback = "Please tell me " + ", ".join(missing) + "."
    conversation.pending = pending if any(pending.get(k) for k in ("customer_name", "amount", "product_name", "quantity", "unit_price")) else None
    db.commit()
    return {"conversation_id": conversation_id, "status": "pending" if conversation.pending else "idle", "reply": parsed_reply or fallback, "pending": conversation.pending, "credit": None, "repayment": None}


def customer_balances(db: Session) -> list[dict]:
    credit_totals = (
        select(CreditTransaction.customer_id.label("customer_id"), func.coalesce(func.sum(CreditTransaction.amount), 0).label("amount"), func.count(CreditTransaction.id).label("transactions"))
        .group_by(CreditTransaction.customer_id)
        .subquery()
    )
    repayment_totals = (
        select(CreditRepayment.customer_id.label("customer_id"), func.coalesce(func.sum(CreditRepayment.amount), 0).label("amount"))
        .group_by(CreditRepayment.customer_id)
        .subquery()
    )
    rows = db.execute(
        select(
            Customer.id,
            Customer.name,
            func.coalesce(credit_totals.c.amount, 0) - func.coalesce(repayment_totals.c.amount, 0),
            func.coalesce(credit_totals.c.transactions, 0),
        )
        .outerjoin(credit_totals, credit_totals.c.customer_id == Customer.id)
        .outerjoin(repayment_totals, repayment_totals.c.customer_id == Customer.id)
        .order_by(func.lower(Customer.name))
    ).all()
    return [
        {"customer_id": customer_id, "customer_name": name, "outstanding": amount, "transactions": count}
        for customer_id, name, amount, count in rows
    ]


def customer_due_reminders(db: Session, today: date | None = None) -> list[dict]:
    report_date = today or datetime.now(BUSINESS_TIMEZONE).date()
    horizon = report_date + timedelta(days=7)
    credits = db.scalars(
        select(CreditTransaction).order_by(CreditTransaction.created_at, CreditTransaction.id)
    ).all()
    repayments = db.scalars(
        select(CreditRepayment).order_by(CreditRepayment.created_at, CreditRepayment.id)
    ).all()
    events = [
        (credit.created_at, 0, credit.id, credit)
        for credit in credits
    ] + [
        (repayment.created_at, 1, repayment.id, repayment)
        for repayment in repayments
    ]
    events.sort(key=lambda event: (
        event[0].replace(tzinfo=timezone.utc)
        if event[0].tzinfo is None
        else event[0].astimezone(timezone.utc),
        event[1],
        event[2],
    ))
    outstanding_credits: list[dict] = []
    for _, _, _, event in events:
        if isinstance(event, CreditTransaction):
            outstanding_credits.append({
                "customer_id": event.customer_id,
                "amount": Decimal(event.amount),
                "remaining": Decimal(event.amount),
                "due_date": event.due_date,
            })
            continue
        repayment_left = Decimal(event.amount)
        for credit in outstanding_credits:
            if credit["customer_id"] != event.customer_id or credit["remaining"] <= 0:
                continue
            applied = min(credit["remaining"], repayment_left)
            credit["remaining"] -= applied
            repayment_left -= applied
            if repayment_left == 0:
                break

    customer_ids = {credit["customer_id"] for credit in outstanding_credits}
    if not customer_ids:
        return []
    customers = db.scalars(select(Customer).where(Customer.id.in_(customer_ids))).all()
    customers_by_id = {customer.id: customer for customer in customers}
    reminders: dict[int, dict] = {}
    balance_by_customer: dict[int, Decimal] = {}
    for credit in outstanding_credits:
        balance_by_customer[credit["customer_id"]] = (
            balance_by_customer.get(credit["customer_id"], Decimal("0")) + credit["remaining"]
        )
    for credit in outstanding_credits:
        due_date = credit["due_date"]
        remaining = credit["remaining"]
        if remaining <= 0 or due_date is None or due_date > horizon:
            continue
        customer_id = credit["customer_id"]
        customer = customers_by_id[customer_id]
        reminder = reminders.setdefault(customer_id, {
            "customer_id": customer.id,
            "customer_name": customer.name,
            "outstanding": Decimal("0"),
            "balance_outstanding": balance_by_customer[customer_id],
            "overdue_amount": Decimal("0"),
            "due_soon_amount": Decimal("0"),
            "next_due_date": due_date,
            "last_reminded_at": customer.last_reminded_at,
        })
        reminder["outstanding"] += remaining
        if due_date < report_date:
            reminder["overdue_amount"] += remaining
        else:
            reminder["due_soon_amount"] += remaining
        reminder["next_due_date"] = min(reminder["next_due_date"], due_date)
    return sorted(
        reminders.values(),
        key=lambda reminder: (
            0 if reminder["overdue_amount"] > 0 else 1,
            reminder["next_due_date"],
            reminder["customer_name"].casefold(),
        ),
    )


def customer_outstanding(db: Session, customer_id: int) -> Decimal:
    credits = db.scalar(select(func.coalesce(func.sum(CreditTransaction.amount), 0)).where(CreditTransaction.customer_id == customer_id))
    repayments = db.scalar(select(func.coalesce(func.sum(CreditRepayment.amount), 0)).where(CreditRepayment.customer_id == customer_id))
    return Decimal(credits) - Decimal(repayments)


def customer_history(db: Session, customer_id: int) -> dict | None:
    customer = db.get(Customer, customer_id)
    if customer is None:
        return None
    credits = db.scalars(
        select(CreditTransaction).where(CreditTransaction.customer_id == customer_id)
    ).all()
    credit_ids = [credit.id for credit in credits]
    items_by_credit: dict[int, list[dict]] = {credit_id: [] for credit_id in credit_ids}
    if credit_ids:
        for item in db.scalars(select(CreditTransactionItem).where(CreditTransactionItem.credit_transaction_id.in_(credit_ids))).all():
            items_by_credit[item.credit_transaction_id].append({"product_name": item.product_name, "quantity": item.quantity, "unit_price": item.unit_price})
    repayments = db.scalars(
        select(CreditRepayment).where(CreditRepayment.customer_id == customer_id)
    ).all()
    entries = [
        {
            "id": credit.id,
            "entry_type": "credit",
            "amount": Decimal(credit.amount),
            "product_name": credit.product_name,
            "quantity": Decimal(credit.quantity),
            "unit_price": Decimal(credit.unit_price),
            "items": items_by_credit[credit.id] or None,
            "due_date": credit.due_date,
            "source_text": credit.source_text,
            "created_at": credit.created_at,
        }
        for credit in credits
    ] + [
        {
            "id": repayment.id,
            "entry_type": "repayment",
            "amount": Decimal(repayment.amount),
            "product_name": None,
            "quantity": None,
            "unit_price": None,
            "source_text": repayment.source_text,
            "created_at": repayment.created_at,
        }
        for repayment in repayments
    ]
    entries.sort(key=lambda entry: (entry["created_at"], entry["entry_type"], entry["id"]))
    running_balance = Decimal("0")
    for entry in entries:
        running_balance += entry["amount"] if entry["entry_type"] == "credit" else -entry["amount"]
        entry["running_balance"] = running_balance.quantize(CENT)
    return {
        "customer_id": customer.id,
        "customer_name": customer.name,
        "outstanding": running_balance.quantize(CENT),
        "entries": entries,
    }


def get_credit_conversation(db: Session, conversation_id: str) -> dict:
    conversation = db.get(CreditConversation, conversation_id)
    pending = dict(conversation.pending) if conversation and conversation.pending else None
    return {
        "conversation_id": conversation_id,
        "status": "awaiting_confirmation" if pending and _is_complete(pending) else "pending" if pending else "idle",
        "reply": "Continue the pending credit details." if pending else "",
        "pending": pending,
        "credit": None,
    }


def answer_data_question(db: Session, question: str, parser: GroqParser) -> dict:
    inventory_products = db.scalars(
        select(InventoryItem.product_name).order_by(InventoryItem.normalized_name)
    ).all()
    suppliers = db.scalars(select(Supplier).order_by(Supplier.normalized_name)).all()
    parsed = parser.parse_data_query(
        question,
        inventory_products,
        [supplier.name for supplier in suppliers],
    )
    intent = parsed.intent.strip().lower()
    if intent in {"inventory_status", "low_stock_items", "product_inventory"}:
        inventory_query = select(InventoryItem).order_by(InventoryItem.normalized_name)
        if intent == "product_inventory":
            product_name = (parsed.product_name or "").strip()
            if not product_name:
                return {"answer": "Which product's stock would you like to check?", "rows": []}
            normalized_name = " ".join(product_name.casefold().split())
            item = db.scalar(
                select(InventoryItem).where(InventoryItem.normalized_name == normalized_name)
            )
            if item is None:
                return {"answer": f"{product_name} is not in the tracked inventory.", "rows": []}
            quantity = Decimal(item.quantity_on_hand)
            threshold = Decimal(item.low_stock_threshold)
            status = "Low stock" if quantity <= threshold else "In stock"
            return {
                "answer": f"{item.product_name}: {quantity} on hand; restock alert at {threshold}. {status}.",
                "rows": [{
                    "product_name": item.product_name,
                    "quantity_on_hand": quantity,
                    "low_stock_threshold": threshold,
                    "status": status,
                }],
            }

        items = db.scalars(inventory_query).all()
        rows = [
            {
                "product_name": item.product_name,
                "quantity_on_hand": Decimal(item.quantity_on_hand),
                "low_stock_threshold": Decimal(item.low_stock_threshold),
                "status": "Low stock" if item.quantity_on_hand <= item.low_stock_threshold else "In stock",
            }
            for item in items
        ]
        if intent == "low_stock_items":
            rows = [row for row in rows if row["status"] == "Low stock"]
            if not rows:
                return {"answer": "No products are at or below their restock thresholds.", "rows": []}
            return {"answer": f"{len(rows)} products are at or below their restock thresholds.", "rows": rows}
        if not rows:
            return {"answer": "No products are being tracked in inventory yet.", "rows": []}
        low_stock_count = sum(row["status"] == "Low stock" for row in rows)
        return {
            "answer": f"{len(rows)} products are tracked; {low_stock_count} are at or below their restock thresholds.",
            "rows": rows,
        }
    if intent in {"sales_today", "recent_sales", "daily_summary"}:
        report_date = datetime.now(BUSINESS_TIMEZONE).date()
        period_days = parsed.period_days or 1
        period_start_date = report_date - timedelta(days=period_days - 1)
        start_local = datetime.combine(period_start_date, time.min, tzinfo=BUSINESS_TIMEZONE)
        end_local = datetime.combine(report_date + timedelta(days=1), time.min, tzinfo=BUSINESS_TIMEZONE)
        start = start_local.astimezone(timezone.utc)
        end = end_local.astimezone(timezone.utc)
        sales_query = select(Sale).order_by(Sale.created_at.desc())
        if intent != "recent_sales" or parsed.period_days is not None:
            sales_query = sales_query.where(Sale.created_at >= start, Sale.created_at < end)
        if intent == "recent_sales":
            sales_query = sales_query.limit(10)
        sales = db.scalars(sales_query).all()
        if intent == "recent_sales":
            rows = [{
                "product_name": sale.product_name,
                "quantity": sale.quantity,
                "unit_price": sale.unit_price,
                "total_amount": sale.total_amount,
                "payment_method": sale.payment_method or "unclassified",
                "created_at": sale.created_at,
            } for sale in sales[:10]]
            return {
                "answer": (
                    f"Here are the latest sales from the last {period_days} days."
                    if rows and period_days > 1
                    else "Here are the latest recorded sales."
                    if rows
                    else f"No sales are recorded in the last {period_days} days."
                    if parsed.period_days is not None and period_days > 1
                    else "No sales are recorded yet."
                ),
                "rows": rows,
            }

        channel_totals = {"cash": Decimal("0"), "upi": Decimal("0"), "card": Decimal("0"), "other": Decimal("0"), "unclassified": Decimal("0")}
        for sale in sales:
            channel = sale.payment_method if sale.payment_method in channel_totals else "unclassified"
            channel_totals[channel] += Decimal(sale.total_amount)
        sales_total = sum(channel_totals.values(), Decimal("0"))
        credits = db.scalars(
            select(CreditTransaction).where(CreditTransaction.created_at >= start, CreditTransaction.created_at < end)
        ).all()
        credit_total = sum((Decimal(credit.amount) for credit in credits), Decimal("0"))
        repayment_total = db.scalar(
            select(func.coalesce(func.sum(CreditRepayment.amount), 0))
            .where(CreditRepayment.created_at >= start, CreditRepayment.created_at < end)
        )
        expense_total = db.scalar(
            select(func.coalesce(func.sum(Expense.amount), 0))
            .where(
                Expense.expense_date >= period_start_date,
                Expense.expense_date <= report_date,
            )
        )
        supplier_purchase_paid = db.scalar(
            select(func.coalesce(func.sum(SupplierPurchase.amount_paid), 0))
            .where(SupplierPurchase.created_at >= start, SupplierPurchase.created_at < end)
        )
        supplier_later_paid = db.scalar(
            select(func.coalesce(func.sum(SupplierPayment.amount), 0))
            .where(SupplierPayment.created_at >= start, SupplierPayment.created_at < end)
        )
        supplier_paid = Decimal(supplier_purchase_paid or 0) + Decimal(supplier_later_paid or 0)
        cost_rows = db.execute(
            select(
                SupplierPurchaseItem.product_name,
                func.sum(SupplierPurchaseItem.line_total),
                func.sum(SupplierPurchaseItem.quantity),
            ).group_by(SupplierPurchaseItem.product_name)
        ).all()
        weighted_costs = {
            normalize_product_name(name): (Decimal(cost or 0), Decimal(quantity or 0))
            for name, cost, quantity in cost_rows if quantity
        }
        cost_of_goods = Decimal("0")
        unpriced_revenue = Decimal("0")

        def include_cost(product_name: str, quantity: Decimal, revenue: Decimal) -> None:
            nonlocal cost_of_goods, unpriced_revenue
            average_cost = weighted_costs.get(normalize_product_name(product_name))
            if average_cost is None:
                unpriced_revenue += revenue
                return
            cost, count = average_cost
            cost_of_goods += (quantity * cost / count).quantize(CENT)

        for sale in sales:
            include_cost(sale.product_name, Decimal(sale.quantity), Decimal(sale.total_amount))
        credit_ids = [credit.id for credit in credits]
        if credit_ids:
            credit_items = db.scalars(
                select(CreditTransactionItem).where(CreditTransactionItem.credit_transaction_id.in_(credit_ids))
            ).all()
            items_by_credit: dict[int, list[CreditTransactionItem]] = {credit_id: [] for credit_id in credit_ids}
            for item in credit_items:
                items_by_credit[item.credit_transaction_id].append(item)
            for credit in credits:
                items = items_by_credit[credit.id]
                if items:
                    for item in items:
                        include_cost(item.product_name, Decimal(item.quantity), Decimal(item.amount))
                else:
                    include_cost(credit.product_name, Decimal(credit.quantity), Decimal(credit.amount))
        profit_known = unpriced_revenue == 0
        gross_profit = sales_total + credit_total - cost_of_goods if profit_known else None
        expenses_value = Decimal(expense_total or 0)
        summary_row = {
            "business_date": report_date,
            "period_start": period_start_date,
            "period_end": report_date,
            "period_days": period_days,
            "sales_total": sales_total,
            "transactions": len(sales),
            "cash_sales": channel_totals["cash"],
            "upi_sales": channel_totals["upi"],
            "card_sales": channel_totals["card"],
            "other_sales": channel_totals["other"],
            "unclassified_sales": channel_totals["unclassified"],
            "credits_given": credit_total,
            "repayments_received": Decimal(repayment_total or 0),
            "expenses_total": expenses_value,
            "supplier_payments": supplier_paid,
            "cost_of_goods_sold": cost_of_goods.quantize(CENT),
            "estimated_gross_profit": gross_profit,
            "estimated_net_profit": gross_profit - expenses_value if gross_profit is not None else None,
            "cost_data_complete": profit_known,
            "unpriced_revenue": unpriced_revenue.quantize(CENT),
            "net_after_recorded_outflows": sales_total + Decimal(repayment_total or 0) - expenses_value - supplier_paid,
        }
        if intent == "sales_today":
            period_description = "today" if period_days == 1 else f"the last {period_days} days"
            return {
                "answer": f"Recorded sales for {period_description} are ₹{sales_total} across {len(sales)} transactions.",
                "rows": [{
                    "period_start": period_start_date,
                    "period_end": report_date,
                    "period_days": period_days,
                    "sales_total": sales_total,
                    "transactions": len(sales),
                }],
            }
        period_description = (
            f"today ({report_date})"
            if period_days == 1
            else f"the last {period_days} days ({period_start_date} to {report_date})"
        )
        answer = (
            f"For {period_description}, sales are ₹{sales_total}; expenses ₹{expenses_value}; supplier payments ₹{supplier_paid}. "
            f"Estimated net profit is ₹{summary_row['estimated_net_profit']}."
            if summary_row["estimated_net_profit"] is not None
            else f"For {period_description}, sales are ₹{sales_total}; expenses ₹{expenses_value}; supplier payments ₹{supplier_paid}. "
            f"Profit is unavailable because ₹{summary_row['unpriced_revenue']} of this period's sales or credit has no recorded supplier cost."
        )
        return {"answer": answer, "rows": [summary_row]}
    if intent in {"expenses_today", "recent_expenses"}:
        report_date = datetime.now(BUSINESS_TIMEZONE).date()
        period_days = parsed.period_days or 1
        period_start_date = report_date - timedelta(days=period_days - 1)
        expense_query = select(Expense)
        if intent == "expenses_today" or parsed.period_days is not None:
            expense_query = expense_query.where(
                Expense.expense_date >= period_start_date,
                Expense.expense_date <= report_date,
            )
        expense_query = expense_query.order_by(Expense.created_at.desc())
        if intent == "recent_expenses" and parsed.period_days is None:
            expense_query = expense_query.limit(10)
        expenses = db.scalars(expense_query).all()
        rows = [{
            "description": expense.description,
            "category": expense.category,
            "amount": expense.amount,
            "expense_date": expense.expense_date,
            "created_at": expense.created_at,
        } for expense in expenses]
        total = sum((Decimal(expense.amount) for expense in expenses), Decimal("0"))
        if not rows:
            answer = "No expenses found for that period."
        elif parsed.period_days is not None and period_days > 1:
            answer = f"Recorded expenses for the last {period_days} days total ₹{total}."
        elif intent == "expenses_today":
            answer = (
                f"Today's recorded expenses total ₹{total}."
            )
        else:
            answer = f"The latest {len(rows)} recorded expenses total ₹{total}."
        return {"answer": answer, "rows": rows}
    if intent in {"supplier_balances", "supplier_balance", "supplier_history"}:
        supplier_name = (parsed.supplier_name or "").strip()
        if intent in {"supplier_balance", "supplier_history"} and not supplier_name:
            return {"answer": "Which supplier would you like to check?", "rows": []}
        if supplier_name:
            supplier = db.scalar(
                select(Supplier).where(
                    Supplier.normalized_name == " ".join(supplier_name.casefold().split())
                )
            )
            if supplier is None:
                return {"answer": f"I could not find a supplier named {supplier_name}.", "rows": []}
            purchases = db.scalars(
                select(SupplierPurchase).where(SupplierPurchase.supplier_id == supplier.id)
            ).all()
            payments = db.scalars(
                select(SupplierPayment).where(SupplierPayment.supplier_id == supplier.id)
            ).all()
            purchased = sum((Decimal(purchase.total_amount) for purchase in purchases), Decimal("0"))
            paid_on_purchase = sum((Decimal(purchase.amount_paid) for purchase in purchases), Decimal("0"))
            later_paid = sum((Decimal(payment.amount) for payment in payments), Decimal("0"))
            balance = purchased - paid_on_purchase - later_paid
            if intent == "supplier_balance":
                return {
                    "answer": f"You owe {supplier.name} ₹{balance} on recorded purchases.",
                    "rows": [{
                        "supplier_name": supplier.name,
                        "total_purchased": purchased,
                        "paid": paid_on_purchase + later_paid,
                        "outstanding": balance,
                    }],
                }
            purchase_ids = [purchase.id for purchase in purchases]
            items_by_purchase: dict[int, list[str]] = {purchase_id: [] for purchase_id in purchase_ids}
            if purchase_ids:
                for item in db.scalars(
                    select(SupplierPurchaseItem).where(SupplierPurchaseItem.purchase_id.in_(purchase_ids))
                ).all():
                    items_by_purchase[item.purchase_id].append(item.product_name)
            events = [
                (purchase.created_at, 0, purchase.id, "purchase", purchase)
                for purchase in purchases
            ] + [
                (payment.created_at, 1, payment.id, "payment", payment)
                for payment in payments
            ]
            events.sort(key=lambda event: (
                event[0].replace(tzinfo=timezone.utc)
                if event[0].tzinfo is None
                else event[0].astimezone(timezone.utc),
                event[1],
                event[2],
            ))
            outstanding = Decimal("0")
            rows = []
            for event_index, (_, _, event_id, kind, event) in enumerate(events):
                if kind == "purchase":
                    outstanding += Decimal(event.total_amount) - Decimal(event.amount_paid)
                    amount, description = event.total_amount, ", ".join(items_by_purchase[event_id])
                else:
                    outstanding -= Decimal(event.amount)
                    amount, description = event.amount, event.source_text
                if event_index >= len(events) - 20:
                    rows.append({
                        "entry_type": kind,
                        "amount": amount,
                        "description": description,
                        "outstanding": outstanding,
                        "created_at": event.created_at,
                    })
            return {"answer": f"Here is {supplier.name}'s recent supplier ledger.", "rows": rows}

        rows = []
        for supplier in suppliers:
            purchases = db.scalars(
                select(SupplierPurchase).where(SupplierPurchase.supplier_id == supplier.id)
            ).all()
            payments = db.scalars(
                select(SupplierPayment).where(SupplierPayment.supplier_id == supplier.id)
            ).all()
            total = sum((Decimal(purchase.total_amount) for purchase in purchases), Decimal("0"))
            paid = sum((Decimal(purchase.amount_paid) for purchase in purchases), Decimal("0"))
            paid += sum((Decimal(payment.amount) for payment in payments), Decimal("0"))
            rows.append({
                "supplier_name": supplier.name,
                "total_purchased": total,
                "paid": paid,
                "outstanding": total - paid,
            })
        return {
            "answer": f"Recorded supplier balances for {len(rows)} suppliers." if rows else "No supplier purchases are recorded yet.",
            "rows": rows,
        }
    balances = customer_balances(db)
    if intent in {"customer_balance", "customer_history"}:
        if not parsed.customer_name:
            return {"answer": "Please tell me the customer name.", "rows": []}
        normalized_name = parsed.customer_name.strip().casefold()
        customer = db.scalar(select(Customer).where(Customer.normalized_name == normalized_name))
        if customer is None:
            return {"answer": f"I could not find a customer named {parsed.customer_name}.", "rows": []}
        history = customer_history(db, customer.id)
        if intent == "customer_history":
            return {
                "answer": f"{customer.name} has ₹{history['outstanding']} outstanding across {len(history['entries'])} ledger entries.",
                "rows": history["entries"],
            }
        return {"answer": f"{customer.name} currently owes ₹{history['outstanding']}.", "rows": [{"customer_name": customer.name, "outstanding": history["outstanding"]}]}
    if intent == "total_outstanding":
        total = sum((Decimal(row["outstanding"]) for row in balances), Decimal("0")).quantize(CENT)
        return {"answer": f"Total outstanding customer credit is ₹{total}.", "rows": balances}
    if intent == "top_debtors":
        rows = sorted(balances, key=lambda row: Decimal(row["outstanding"]), reverse=True)[:10]
        return {"answer": "Customers with the highest outstanding balances are shown below.", "rows": rows}
    if intent == "recent_credits":
        rows = db.execute(
            select(CreditTransaction, Customer.name).join(Customer).order_by(CreditTransaction.created_at.desc()).limit(10)
        ).all()
        result = [{"customer_name": name, "amount": credit.amount, "product_name": credit.product_name, "created_at": credit.created_at} for credit, name in rows]
        return {"answer": "Here are the latest confirmed credit entries.", "rows": result}
    if intent == "recent_repayments":
        rows = db.execute(
            select(CreditRepayment, Customer.name).join(Customer).order_by(CreditRepayment.created_at.desc()).limit(10)
        ).all()
        result = [{"customer_name": name, "amount": repayment.amount, "created_at": repayment.created_at} for repayment, name in rows]
        return {"answer": "Here are the latest confirmed repayments.", "rows": result}
    return {
        "answer": "I can look up inventory and alerts, sales and daily totals, expenses, supplier balances and history, customer balances and history, repayments, and recent credits.",
        "rows": [],
    }
